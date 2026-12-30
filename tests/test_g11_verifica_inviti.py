"""Controllo indipendente: risposte contemporanee agli inviti e ritorno all'invito dopo la registrazione."""
import itertools
import random
import re
import threading
import time
import types
from collections import Counter
from urllib.parse import parse_qs, urlsplit

import g12_inviti_di_prima
import psycopg
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from test_g4_accesso_vino_nuovo import mondo  # noqa: F401 - fixture condivisa
from test_g7_permessi_creazione import (  # noqa: F401 - altra e' una fixture condivisa
    Richiesta,
    altra,
)
from test_g8_cantine import FISCALE, codice

from qrfacile_app import invitations_ui, studio_register_routes, winery_register_routes
from qrfacile_app.csrf_core import CSRF_FIELD, csrf_token_for_request
from qrfacile_app.legal_core import REQUIRED_LEGAL_DOCUMENTS
from qrfacile_app.services import collaboration_management as servizio
from qrfacile_app.services import invitations

pytestmark = pytest.mark.integration


# ================================================================ 1. risposte contemporanee


class Lato:
    """Una cantina con uno studio, due vini e quattro etichette. Le azioni si indicano per posizione, così si ripetono altrove."""

    def __init__(self, mondo, studio=None):  # noqa: F811
        self.mondo, self.inviti = mondo, []
        self.cantina = mondo.cantina("Cantina di confronto")
        self.titolare, self.studio = self.cantina["titolare"], studio or mondo.persona("studio")
        self.vini = [mondo.vino(self.cantina) for _ in range(2)]
        self.etichette = [mondo.etichetta(vino) for vino in self.vini for _ in range(2)]

    def legame(self):
        riga = self.mondo.db.execute("SELECT id FROM studio_clients WHERE studio_user_id=%s AND winery_id=%s",
                                     (self.studio["id"], self.cantina["id"])).fetchone()
        return riga["id"] if riga else 0

    def invita(self, tipo, n, modifica):
        self.inviti.append(invitations.create_invitation(
            invite_type=tipo, inviter=self.titolare, recipient_email=self.studio["email"], winery_id=self.cantina["id"],
            label_id=self.etichette[n] if tipo == "label" else None, wine_id=self.vini[n // 2]["id"] if tipo == "wine" else None,
            permissions={"can_view": True, "can_edit": modifica})["id"])

    def accetta(self, k):
        invitations.decide_invitation_by_id(invite_id=self.inviti[k], user=self.studio, decision="accept")

    def revoca(self, k):
        invitations.revoke_invitation_access(invite_id=self.inviti[k], actor=self.titolare)

    def profilo(self, quale):
        servizio.update_studio_connection_profile(actor=self.titolare, studio_client_id=self.legame(), profile=quale)

    def scollega(self):
        servizio.revoke_studio_connection(actor=self.titolare, studio_client_id=self.legame())

    def collega(self, modifica, crea):
        info = self.mondo.db.info  # un'altra connessione: questa azione può restare in attesa
        with psycopg.connect(info.dsn, password=info.password) as conn:
            fatto = conn.execute("""INSERT INTO studio_clients (studio_user_id,winery_id,can_view,can_edit,can_create,created_at)
                                    VALUES (%s,%s,TRUE,%s,%s,extract(epoch from now())::bigint) ON CONFLICT DO NOTHING RETURNING id""",
                                 (self.studio["id"], self.cantina["id"], modifica, crea)).fetchone()
        if not fatto:
            raise HTTPException(409, "già collegato")

    def affida(self, n, profilo):
        servizio.assign_studio_to_label(actor=self.titolare, label_id=self.etichette[n], studio_user_id=self.studio["id"], profile=profilo)

    def ritira(self, n):
        servizio.clear_label_collaboration(actor=self.titolare, label_id=self.etichette[n])

    def prova(self, azione):
        """Vero se riuscita, falso se rifiutata con una spiegazione. Ogni altro errore ferma la prova."""
        nome, *valori = azione
        try:
            getattr(self, nome)(*valori)
        except HTTPException:
            return False
        return True

    def stato(self):
        def righe(query, valori):
            return [tuple(r.values()) for r in self.mondo.db.execute(query, valori).fetchall()]
        dove = {numero: n for n, numero in enumerate(self.etichette)}
        quale = {numero: k for k, numero in enumerate(self.inviti)}
        chi = (self.studio["id"], self.cantina["id"])
        return (
            tuple(righe("SELECT can_view,can_edit,can_create FROM studio_clients WHERE studio_user_id=%s AND winery_id=%s", chi)),
            tuple(sorted((dove[r[0]], *r[1:]) for r in righe(
                """SELECT lc.wine_label_id,lc.can_view,lc.can_edit,lc.can_media,lc.can_export,lc.can_publish FROM label_collaborators lc
                   JOIN wine_labels wl ON wl.id=lc.wine_label_id
                   WHERE lc.active AND lc.collaborator_user_id=%s AND wl.winery_id=%s""", chi))),
            tuple(sorted((quale[r[0]], r[1]) for r in righe(
                "SELECT invitation_id,scope_type FROM invitation_grants WHERE active AND invitation_id=ANY(%s)", (self.inviti,)))),
            tuple(r[0] for r in righe("SELECT status FROM invites WHERE id=ANY(%s) ORDER BY id", (self.inviti,))),
        )

    def fino_in_fondo(self):
        """Lo stato di adesso, poi quello dopo aver revocato ogni invito: anche ciò che resta nascosto deve coincidere."""
        passi = [self.stato()]
        for k in range(len(self.inviti)):
            self.prova(("revoca", k))
            passi.append(self.stato())
        return tuple(passi)


def verifica_email(mondo):  # noqa: F811
    mondo.db.execute("UPDATE users SET email_verified=1")


def passa_il_tempo(mondo):  # noqa: F811
    """Due ore dopo. Senza le regole del database: non deve cambiare alcun permesso."""
    mondo.db.execute("SET session_replication_role=replica")
    mondo.db.execute("UPDATE invites SET created_at=created_at-interval '2 hours',accepted_at=accepted_at-interval '2 hours'")
    mondo.db.execute("UPDATE invitation_grants SET created_at=created_at-interval '2 hours'")
    mondo.db.execute("UPDATE label_collaborators SET created_at=created_at-interval '2 hours'")
    mondo.db.execute("UPDATE studio_clients SET created_at=created_at-7200")
    mondo.db.execute("SET session_replication_role=DEFAULT")


def storia_casuale(caso):
    """Inviti (tipo, posto, modifica), azioni passate e azioni da fare mentre l'ultima risposta è in corso."""
    posti = caso.sample([("label", 0), ("label", 1), ("label", 2), ("label", 3), ("wine", 0), ("wine", 2)], 5)
    inviti = [(tipo, n, caso.random() < .5) for tipo, n in posti]
    if caso.random() < .5:  # il caso che era sbagliato: prima la sola lettura, poi la modifica
        inviti[3], inviti[4] = (*inviti[3][:2], False), (*inviti[4][:2], True)
    prima = []
    if caso.random() < .7:
        for k in range(caso.randrange(1, 4)):
            prima.append(("accetta", k))
        for _ in range(caso.randrange(4)):
            prima.append(caso.choice([("revoca", caso.randrange(3)), ("profilo", caso.choice(["view", "graphic", "full"])),
                                      ("affida", caso.randrange(4), caso.choice(["view", "graphic"])), ("ritira", caso.randrange(4))]))
        prima.append(("scollega",)) if caso.random() < .85 else None
    elif caso.random() < .3:
        prima = [("collega", caso.random() < .5, False), ("scollega",)]

    def altra_azione():
        return caso.choice([("profilo", "view"), ("profilo", "graphic"), ("profilo", "full"), ("revoca", 3), ("scollega",),
                            ("ritira", inviti[3][1]), ("affida", inviti[3][1], "graphic"), ("accetta", 2)])
    arrivo = [("accetta", 3)] if caso.random() < .8 else [("collega", caso.random() < .5, caso.random() < .3), ("accetta", 3)]
    mezzo = arrivo + [altra_azione() for _ in range(caso.choice([0, 0, 1, 1, 2]))]
    dopo = [altra_azione()] if caso.random() < .4 else []
    return inviti, prima, mezzo, dopo


def prepara(mondo, inviti, prima):  # noqa: F811
    lato = Lato(mondo)
    verifica_email(mondo)
    for invito in inviti[:3]:
        lato.invita(*invito)
    for azione in prima:
        lato.prova(azione)
    passa_il_tempo(mondo)
    for invito in inviti[3:]:  # dopo: scollegare lo studio annulla gli inviti in attesa
        lato.invita(*invito)
    return lato


class Passo:
    """Il cursore vero, con qualcosa che succede prima e dopo il tentativo di creare il collegamento."""

    def __init__(self, cur, prima, dopo):
        self.cur, self.prima, self.dopo = cur, prima, dopo

    def __getattr__(self, nome):
        return getattr(self.cur, nome)

    def execute(self, query, *valori):
        crea = "INSERT INTO studio_clients" in query
        if crea:
            self.prima()
        esito = self.cur.execute(query, *valori)
        if crea:
            self.dopo()
        return esito


def insieme(mondo, monkeypatch, lato, mezzo, dopo, funzione):  # noqa: F811
    """L'ultima risposta si ferma sul collegamento mancante; intanto arrivano le altre. Dà esiti, precedenze certe e incontro."""
    io, lanciate, precede, incontri = threading.get_ident(), [], set(), []

    def lancia(azioni):
        incontri.append(1)
        for azione in azioni:
            finite = [n for n, r in enumerate(lanciate) if not r.is_alive()]
            precede.update((n, len(lanciate)) for n in finite)
            lanciate.append(Richiesta(lambda azione=azione: lato.prova(azione)))
            limite = time.monotonic() + 20
            while True:
                ferme = mondo.uno("SELECT count(*) FROM pg_stat_activity WHERE cardinality(pg_blocking_pids(pid))>0")
                if sum(r.is_alive() for r in lanciate) <= ferme or not lanciate[-1].is_alive():
                    break
                assert time.monotonic() < limite, "azione né finita né in attesa"
                time.sleep(.005)

    def con_incontro(cur, **valori):
        if threading.get_ident() == io and not incontri:
            cur = Passo(cur, lambda: lancia(mezzo), lambda: lancia(dopo))
        return funzione(cur, **valori)

    with monkeypatch.context() as cambio:
        cambio.setattr(invitations, "_link_for_labels", con_incontro)
        ultima = lato.prova(("accetta", 4))
        esiti = [r.fine() for r in lanciate]
    return esiti, ultima, precede, bool(incontri)


GRUPPI = [("ora", g) for g in range(4)] + [("prima", 0)]


@pytest.mark.parametrize("quando, gruppo", GRUPPI, ids=[f"{q}-{g}" for q, g in GRUPPI])
def test_every_meeting_ends_like_some_order_in_line(mondo, monkeypatch, capsys, quando, gruppo):  # noqa: F811
    """Collegamento, etichette, concessioni e revoche successive coincidono con almeno un ordine delle stesse azioni in fila."""
    funzione = invitations._link_for_labels if quando == "ora" else g12_inviti_di_prima._link_for_labels
    conta, diverse = Counter(), []
    for seme in range(gruppo * 100, gruppo * 100 + (24 if quando == "ora" else 30)):
        inviti, prima, mezzo, dopo = storia_casuale(random.Random(seme))
        lato = prepara(mondo, inviti, prima)
        fuori = Lato(mondo, lato.studio)  # lo stesso studio lavora anche per un'altra cantina
        fuori.invita("label", 0, True)
        fuori.accetta(0)
        altrove = fuori.stato()
        esiti, ultima, precede, incontrato = insieme(mondo, monkeypatch, lato, mezzo, dopo, funzione)
        azioni = [*(mezzo + dopo)[:len(esiti)], ("accetta", 4)]
        riuscite = [n for n, esito in enumerate([*esiti, ultima]) if esito]
        ottenuto = lato.fino_in_fondo()
        assert fuori.stato() == altrove, seme
        ammessi = []
        for ordine in itertools.permutations(riuscite):
            if any(ordine.index(b) < ordine.index(a) for a, b in precede if a in ordine and b in ordine):
                continue
            fila = prepara(mondo, inviti, prima)
            riesce = [fila.prova(azioni[n]) for n in ordine]
            if all(riesce):
                ammessi.append(fila.fino_in_fondo())
                if ammessi[-1] == ottenuto:
                    break
        conta["incontri" if incontrato else "senza incontro"] += 1
        conta["ultima rifiutata"] += not ultima
        conta["azioni rifiutate"] += len(esiti) - sum(esiti)
        if ottenuto not in ammessi:
            diverse.append((seme, inviti, prima, azioni, riuscite, ottenuto[0], [a[0] for a in ammessi]))
    with capsys.disabled():
        print(f"\nINCONTRI {quando} {gruppo}: {dict(conta)} diverse={len(diverse)}")
        for una in diverse[:6]:
            print("DIVERSA", una)
    assert conta["incontri"] >= 15
    if quando == "ora":
        assert diverse == []
    else:
        assert diverse, "il confronto non riconosce il comportamento di prima"


def senza_diritto(mondo):  # noqa: F811
    return mondo.db.execute(
        """SELECT lc.id FROM label_collaborators lc JOIN wine_labels wl ON wl.id=lc.wine_label_id
           LEFT JOIN studio_clients sc ON sc.studio_user_id=lc.collaborator_user_id AND sc.winery_id=wl.winery_id
           WHERE lc.active AND (sc.id IS NULL OR NOT sc.can_view OR (lc.can_edit AND NOT sc.can_edit) OR lc.can_publish)""").fetchall()


def verifica_revoca_in_attesa(lato, k, vino):
    """La revoca del vino può annullare gli inviti ancora in attesa sulle sue etichette."""
    numero = lato.inviti[k]
    registro = lato.mondo.db.execute(
        """SELECT meta FROM audit_log WHERE entity_type='invite' AND entity_id=%s
           AND user_id=%s AND action='invitation_access_revoked'""",
        (lato.inviti[vino], lato.titolare["id"]),
    ).fetchall()
    assert len(registro) == 1 and numero in registro[0]["meta"]["pending_invite_ids"]
    assert lato.stato()[3][k] == "revoked"
    assert not lato.mondo.uno("SELECT count(*) FROM invitation_grants WHERE invitation_id=%s", (numero,))
    assert not any(etichetta[0] == k for etichetta in lato.stato()[1])


def test_revoking_wine_before_label_answer_closes_only_its_pending_invite(mondo):  # noqa: F811
    lato = Lato(mondo)
    verifica_email(mondo)
    lato.invita("label", 0, False)
    lato.invita("label", 2, False)  # altro vino, stesso studio
    lato.invita("wine", 0, True)
    lato.accetta(2)
    lato.revoca(2)
    assert lato.stato()[3] == ("revoked", "pending", "accepted")
    for _ in range(2):
        with pytest.raises(HTTPException) as errore:
            lato.accetta(0)
        assert errore.value.status_code == 409
        verifica_revoca_in_attesa(lato, 0, 2)
    lato.accetta(1)
    assert {r[0] for r in lato.stato()[1]} == {2}
    assert senza_diritto(mondo) == []


@pytest.mark.parametrize("finale", ["nasce", "non-nasce"])
@pytest.mark.parametrize("seme", range(8))
def test_a_queue_behind_a_link_being_born_finishes(mondo, altra, seme, finale):  # noqa: F811
    """Tutte le risposte aspettano lo stesso collegamento; intanto la cantina agisce. Nessuno resta fermo."""
    caso, lato = random.Random(seme), Lato(mondo)
    verifica_email(mondo)
    for tipo, n, modifica in [("label", 0, False), ("label", 1, True), ("label", 2, False), ("label", 3, True), ("wine", 0, True), ("wine", 2, False)]:
        lato.invita(tipo, n, modifica)
    altra.execute("""INSERT INTO studio_clients (studio_user_id,winery_id,can_view,can_edit,can_create,created_at)
                     VALUES (%s,%s,TRUE,FALSE,FALSE,1)""", (lato.studio["id"], lato.cantina["id"]))
    azioni = [("accetta", k) for k in range(6)] + [("ritira", 0), ("ritira", 3), ("revoca", 1), ("revoca", 4)]
    caso.shuffle(azioni)
    richieste = []
    for azione in azioni:
        richieste.append(Richiesta(lambda azione=azione: lato.prova(azione)))
        richieste[-1].join(caso.choice([0, .05]))
    limite = time.monotonic() + 20
    while not mondo.uno("SELECT count(*) FROM pg_stat_activity WHERE %s=ANY(pg_blocking_pids(pid))", (altra.info.backend_pid,)):
        assert time.monotonic() < limite
        time.sleep(.02)
    altra.commit() if finale == "nasce" else altra.rollback()
    esiti = dict(zip(azioni, [r.fine() for r in richieste]))
    for k in range(6):
        if esiti["accetta", k]:
            continue
        # Un conflitto transitorio si risolve al secondo tentativo. Una revoca resta invece definitiva.
        try:
            lato.accetta(k)
        except HTTPException as errore:
            assert errore.status_code == 409 and k in (0, 1) and esiti["revoca", 4], esiti
            verifica_revoca_in_attesa(lato, k, 4)
    assert senza_diritto(mondo) == []
    (_, modifica, crea), = lato.stato()[0]
    assert not crea and (finale == "non-nasce" or modifica is False)  # un collegamento della cantina non cambia


def test_a_free_crowd_on_one_new_studio(mondo, capsys):  # noqa: F811
    """Quattro persone insieme, senza pause pilotate: nessuno stallo, nessun errore inatteso, nessun accesso oltre il collegamento."""
    conta = Counter()
    for giro in range(12):
        lato = Lato(mondo)
        verifica_email(mondo)
        for n, tipo in [(0, "label"), (1, "label"), (2, "label"), (3, "label"), (0, "wine"), (2, "wine")]:
            lato.invita(tipo, n, random.Random(giro * 10 + n).random() < .5)
        partenza, errori = threading.Barrier(4), []

        def persona(seme, lato=lato, partenza=partenza, errori=errori):
            caso = random.Random(seme)
            azioni = [("accetta", k) for k in range(6)] + [("revoca", k) for k in range(6)] + [
                ("profilo", "view"), ("profilo", "graphic"), ("scollega",), ("affida", caso.randrange(4), "graphic"), ("ritira", caso.randrange(4))]
            caso.shuffle(azioni)
            partenza.wait(20)
            for azione in azioni:
                try:
                    conta[azione[0], lato.prova(azione)] += 1
                except Exception as errore:  # noqa: BLE001 - riportato sotto
                    errori.append((azione, type(errore).__name__, str(errore)[:300]))

        tutti = [threading.Thread(target=persona, args=(giro * 10 + n,), daemon=True) for n in range(4)]
        for uno in tutti:
            uno.start()
        for uno in tutti:
            uno.join(60)
        assert not any(uno.is_alive() for uno in tutti) and errori == []
        assert senza_diritto(mondo) == []
        for k in range(6):  # tolto tutto, non resta alcun accesso nato dagli inviti
            lato.prova(("revoca", k))
        if lato.legame():
            lato.scollega()
        assert lato.stato()[:3] == ((), (), ())
    with capsys.disabled():
        print("\nFOLLA", dict(conta))
    assert conta["accetta", True] >= 50 and conta["revoca", True] >= 20


# ================================================================ 2. dalla registrazione all'invito


RIPRENDI = "/app/invite/resume"
DESTINATARIO = "nuova@example.invalid"
COOKIE = invitations_ui.RESUME_COOKIE


class Persona:
    """Un browser senza account e la cantina, o lo studio, che manda gli inviti."""

    def __init__(self, mondo, sito="http://testserver"):  # noqa: F811
        self.mondo, self.sito, self.parola = mondo, sito, codice()[:24]
        self.client = self.browser()

    def browser(self):
        return TestClient(self.mondo.client.app, base_url=self.sito, follow_redirects=False, client=("127.0.0.1", 50000))

    def invito(self, tipo="studio", email=DESTINATARIO):
        vino = self.mondo.vino(self.mondo.mia)
        etichetta = self.mondo.etichetta(vino)
        da_studio = tipo == "winery"
        fatto = invitations.create_invitation(
            invite_type=tipo, inviter=self.mondo.persona("studio") if da_studio else self.mondo.mia["titolare"], recipient_email=email,
            winery_id=None if da_studio else self.mondo.mia["id"], permissions={"can_view": True},
            label_id=etichetta if tipo == "label" else None, wine_id=vino["id"] if tipo == "wine" else None)
        return fatto["id"], f"/app/invite/{tipo}/accept/{fatto['raw_token']}"

    def registra(self, chiesta, ruolo="studio", email=DESTINATARIO, client=None, origine=None, **altro):
        campi = {"email": email, "password": self.parola, "password_confirm": self.parola, "next": chiesta,
                 "terms_accepted": REQUIRED_LEGAL_DOCUMENTS["terms"], "privacy_acknowledged": REQUIRED_LEGAL_DOCUMENTS["privacy"]}
        campi |= {"name": FISCALE["name"]} if ruolo == "winery" else {
            "company_name": "Studio Prova", "vat": FISCALE["vat"], "sdi": FISCALE["sdi"], "contact_name": "Ada", "contact_phone": "000"}
        return (client or self.client).post(f"/register-{ruolo}", data=campi | altro, headers={"origin": origine or self.sito})

    def entra(self, chiesta, email=DESTINATARIO, client=None):
        return (client or self.client).post("/login", data={"email": email, "password": self.parola, "next": chiesta}, headers={"origin": self.sito})

    def accetta(self):
        """Con il codice del modulo giusto anche quando la pagina non mostra il pulsante: decide solo il server."""
        gettone = csrf_token_for_request(types.SimpleNamespace(cookies=dict(self.client.cookies)))
        return self.client.post("/app/invite/decide", data={"decision": "accept", CSRF_FIELD: gettone}, headers={"origin": self.sito})

    def stato(self, numero):
        return self.mondo.uno("SELECT status FROM invites WHERE id=%s", (numero,))

    def conferma_email(self):
        self.mondo.db.execute("UPDATE users SET email_verified=1")


@pytest.fixture
def persona(mondo, monkeypatch):  # noqa: F811
    for modulo in (studio_register_routes, winery_register_routes):
        monkeypatch.setattr(modulo, "create_verification", lambda **_k: None)
    return Persona(mondo)


def biscotti(risposta):
    return [r for r in risposta.headers.get_list("set-cookie") if r.startswith(COOKIE + "=")]


def ricordato(client):
    valore = client.cookies.get(COOKIE)
    return int(valore.split(".")[0]) if valore else None


def destinazione(risposta):
    """Dove porta l'accesso dopo la registrazione; sempre e solo una pagina di questo sito."""
    assert risposta.status_code == 303
    parti = urlsplit(risposta.headers["location"])
    assert (parti.scheme, parti.netloc, parti.path) == ("", "", "/login")
    valori = parse_qs(parti.query, keep_blank_values=True)
    assert valori.pop("created") == ["1"] and set(valori) <= {"next"}
    return valori.get("next", [""])[0]


@pytest.mark.parametrize("sito", ["http://testserver", "https://testserver"])
@pytest.mark.parametrize("ruolo, tipo", [("studio", "studio"), ("studio", "wine"), ("winery", "winery")])
def test_the_reference_is_identical_to_the_one_left_by_the_link(persona, sito, ruolo, tipo):
    persona.sito = sito
    persona.client = persona.browser()
    numero, link = persona.invito(tipo)
    uno, = biscotti(persona.registra(link, ruolo))
    altro, = biscotti(persona.browser().get(link))
    assert uno == altro  # anche il valore: firmato, legato al solo numero dell'invito
    assert ricordato(persona.client) == numero
    pezzi = {p.strip().lower() for p in uno.split(";")[1:]}
    assert {"httponly", "path=/", "samesite=lax", "max-age=1800"} <= pezzi and ("secure" in pezzi) is sito.startswith("https")
    assert not any(p.startswith("domain") for p in pezzi)


def test_a_form_from_elsewhere_gives_no_more_than_opening_the_link(persona):
    numero, link = persona.invito()
    risposta = persona.registra(link, origine="https://altrove.example.test")
    aperto = persona.browser()
    assert biscotti(aperto.get(link, headers={"referer": "https://altrove.example.test/"})) == biscotti(risposta)
    # Il riferimento da solo non risponde a nulla: servono un accesso e il codice del modulo.
    for client in (persona.client, aperto):
        fuori = client.post("/app/invite/decide", data={"decision": "accept"}, headers={"origin": "https://altrove.example.test"})
        assert fuori.status_code in (303, 403) and persona.stato(numero) == "pending"
    # Un codice inventato non lascia nulla.
    inventato = persona.registra(f"/app/invite/studio/accept/{'x' * 43}", email="terza@example.invalid", client=persona.browser())
    assert biscotti(inventato) == []


@pytest.mark.parametrize("ruolo, tipo, email", [
    ("studio", "studio", "diversa@example.invalid"), ("studio", "label", "diversa@example.invalid"),
    ("winery", "winery", "diversa@example.invalid"), ("winery", "studio", DESTINATARIO), ("studio", "winery", DESTINATARIO)])
def test_another_email_or_role_never_gets_the_invitation(persona, ruolo, tipo, email):
    numero, link = persona.invito(tipo)
    chiesta = destinazione(persona.registra(link, ruolo, email=email))
    persona.conferma_email()
    assert persona.entra(chiesta, email).headers["location"] == RIPRENDI
    pagina = persona.client.get(RIPRENDI)
    assert pagina.status_code == 200
    if email != DESTINATARIO:
        assert "destinato a un altro indirizzo" in pagina.text and DESTINATARIO not in pagina.text
        assert "/app/invite/decide" not in pagina.text
    assert persona.accetta().status_code == 403
    assert persona.stato(numero) == "pending"
    assert persona.mondo.uno("SELECT count(*) FROM invitation_grants") == 0 and persona.mondo.uno("SELECT count(*) FROM studio_clients") == 0


@pytest.mark.parametrize("ruolo", ["studio", "winery"])
def test_a_taken_email_answers_the_same_for_every_code(persona, ruolo):
    """Con un'email già registrata la risposta non dice se il codice esiste, e non lascia riferimenti."""
    persona.mondo.db.execute("INSERT INTO users (email,pass_hash,role,created_at,email_verified) VALUES (%s,'-','studio',1,1)", (DESTINATARIO,))
    viste = set()
    for caso in ("attesa", "annullato", "scaduto", "inventato"):
        numero, link = persona.invito(ruolo)
        if caso == "annullato":
            persona.mondo.db.execute("UPDATE invites SET status='revoked',revoked_at=now() WHERE id=%s", (numero,))
        elif caso == "scaduto":
            persona.mondo.db.execute("UPDATE invites SET created_at=now()-interval '2 days',expires_at=now()-interval '1 day' WHERE id=%s", (numero,))
        elif caso == "inventato":
            link = f"/app/invite/{ruolo}/accept/{'y' * 43}"
        client = persona.browser()
        risposta = persona.registra(link, ruolo, client=client)
        assert biscotti(risposta) == [] and ricordato(client) is None
        viste.add((risposta.status_code, risposta.headers["location"].replace(link.rsplit("/", 1)[1], "CODICE")))
    assert len(viste) == 1


def test_the_page_after_the_login_is_always_ours(persona):
    numero, link = persona.invito()
    gettone = link.rsplit("/", 1)[1]
    fuori = "altrove.example.test"
    chieste = [
        f"https://{fuori}{link}", f"//{fuori}{link}", f"/\\{fuori}{link}", f"\\\\{fuori}{link}", f"http:{link}", f"javascript:{link}",
        f" //{fuori}{link}", f"/%2f{fuori}{link}", f"/%5c{fuori}{link}", f"{link}\r\nSet-Cookie: x=1", f"\t//{fuori}", f"/app/invite/studio/accept/{gettone}/../../../..//{fuori}",
        f"/login?next=//{fuori}", f"{link}%0d%0aLocation:%20//{fuori}", f"/.//{fuori}", f"{link}@{fuori}", f"{link};{fuori}",
        f"/app/invite/altro/accept/{gettone}", f"/x{link}", f"/app/invite/studio/accept/{'z' * 20000}", "/app/invite/studio/accept/",
        f"{link}?next=//{fuori}", f"{link}#//{fuori}", f"{link}/?a=https://{fuori}/"]
    for n, chiesta in enumerate(chieste):
        client = persona.browser()
        risposta = persona.registra(chiesta, email=f"giro{n}@example.invalid", client=client)
        arrivo = destinazione(risposta)
        assert arrivo == "" or (arrivo[0] == "/" and arrivo[1:2] not in ("/", "\\")), chiesta
        assert "x" not in client.cookies and not set(arrivo) & set("\r\n")
        ricorda = n >= len(chieste) - 3  # solo il link vero, con una coda qualsiasi: la coda sparisce
        assert (arrivo == RIPRENDI) is ricorda and (ricordato(client) == numero) is ricorda, chiesta
        if arrivo:
            persona.conferma_email()
            dentro = persona.entra(arrivo, f"giro{n}@example.invalid", client).headers["location"]
            assert dentro.startswith("/") and dentro[1:2] not in ("/", "\\")


def test_two_tabs_with_two_invitations(persona):
    """Vale l'invito chiesto dalla scheda in cui ci si registra; un invito chiuso non cancella quello già ricordato."""
    (uno, link_uno), (due, link_due) = persona.invito("studio"), persona.invito("collaborator")
    persona.client.get(link_uno)
    persona.client.get(link_due)
    assert ricordato(persona.client) == due
    assert destinazione(persona.registra(link_uno)) == RIPRENDI and ricordato(persona.client) == uno
    persona.conferma_email()
    persona.entra(RIPRENDI)
    risposta = persona.accetta()
    assert risposta.status_code == 303 and (persona.stato(uno), persona.stato(due)) == ("accepted", "pending")
    # L'altro invito si apre ancora dal suo link.
    pagina = persona.client.get(link_due)
    assert pagina.status_code == 200 and persona.accetta().status_code == 303 and persona.stato(due) == "accepted"


@pytest.mark.parametrize("caso", ["annullato", "scaduto", "inventato", "riferimento"])
def test_the_other_remembered_invitation_survives(persona, caso):
    numero, link = persona.invito("studio")
    altro, link_altro = persona.invito("collaborator")
    if caso == "annullato":
        persona.mondo.db.execute("UPDATE invites SET status='revoked',revoked_at=now() WHERE id=%s", (numero,))
    elif caso == "scaduto":
        persona.mondo.db.execute("UPDATE invites SET created_at=now()-interval '2 days',expires_at=now()-interval '1 day' WHERE id=%s", (numero,))
    elif caso == "inventato":
        link = f"/app/invite/studio/accept/{'y' * 43}"
    else:
        link = RIPRENDI
    persona.client.get(link_altro)
    risposta = persona.registra(link)
    assert destinazione(risposta) == link and ricordato(persona.client) == altro
    # Si rinnova solo il riferimento all'invito a cui si torna davvero.
    assert len(biscotti(risposta)) == (caso == "riferimento")
    persona.conferma_email()
    assert persona.entra(link).headers["location"] == link
    pagina = persona.client.get(link)
    assert pagina.status_code == {"annullato": 410, "scaduto": 410, "inventato": 404, "riferimento": 200}[caso]
    # Solo la pagina dell'invito ricordato offre di rispondere, e la risposta riguarda quello.
    assert ("/app/invite/decide" in pagina.text) is (caso == "riferimento")
    assert (persona.stato(altro), ricordato(persona.client)) == ("pending", altro)
    assert persona.accetta().status_code == 303
    assert persona.stato(altro) == "accepted" and persona.stato(numero) != "accepted"


@pytest.mark.parametrize("valore", ["", "1", "1.falso", "999999.0", "x.y", "\u0661.a"])
def test_a_reference_not_signed_by_the_site_is_ignored(persona, valore):
    numero, link = persona.invito()
    richiesta = {"cookie": f"{COOKIE}={valore}".encode()}
    vuoto = persona.browser().get(RIPRENDI, headers=richiesta)
    assert vuoto.status_code == 404 and "Riapri il link" in vuoto.text
    persona.client.cookies.set(COOKIE, valore.encode("ascii", "ignore").decode())
    risposta = persona.registra(link)
    assert destinazione(risposta) == RIPRENDI and re.match(rf'{COOKIE}="?{numero}\.', biscotti(risposta)[0])


@pytest.mark.parametrize("ruolo", ["studio", "winery"])
def test_a_late_login_explains_and_loses_nothing(persona, ruolo, capsys):
    """Oltre i 30 minuti: che cosa si legge, e che il link ricevuto funziona ancora."""
    numero, link = persona.invito(ruolo)
    aperta = persona.client.get(link)  # l'invito è già aperto: i 30 minuti ripartono dalla registrazione
    risposta = persona.registra(link, ruolo)
    assert destinazione(risposta) == RIPRENDI and biscotti(risposta) == biscotti(aperta) and len(biscotti(aperta)) == 1
    persona.client.cookies.delete(COOKIE)  # come fa il browser alla scadenza
    prima_di_verificare = persona.entra(RIPRENDI).headers["location"]
    assert prima_di_verificare == f"/verify-email-required?next={RIPRENDI}"
    assert persona.client.get(prima_di_verificare).status_code == 200
    persona.conferma_email()
    assert persona.client.get(prima_di_verificare).headers["location"] == RIPRENDI
    pagina = persona.client.get(RIPRENDI)
    testo = " ".join(re.sub(r"<[^>]+>", " ", pagina.text.split("<main", 1)[-1].split("</main", 1)[0]).split())
    with capsys.disabled():
        print(f"\nTARDI {ruolo}: {pagina.status_code} {testo[-700:]}")
    assert pagina.status_code == 404 and "Riapri il link dell’invito" in testo and "Cerca il messaggio con l’invito" in testo
    assert "href='/app/invitations'" in pagina.text
    centro = persona.client.get("/app/invitations")
    assert centro.status_code == 200 and "Per accettarlo apri il link che hai ricevuto" in centro.text
    assert persona.stato(numero) == "pending"
    aperto = persona.client.get(link)
    assert aperto.status_code == 200 and persona.accetta().status_code == 303 and persona.stato(numero) == "accepted"


def test_an_error_in_the_form_keeps_the_invitation_asked_for(persona):
    numero, link = persona.invito()
    errore = persona.registra(link, password_confirm="diversa")
    assert errore.headers["location"].startswith("/register-studio?") and biscotti(errore) == []
    chiesta = parse_qs(urlsplit(errore.headers["location"]).query)["next"][0]
    assert chiesta == link
    assert destinazione(persona.registra(chiesta)) == RIPRENDI and ricordato(persona.client) == numero


def test_an_invitation_cancelled_after_the_sign_up_is_explained(persona):
    numero, link = persona.invito()
    assert destinazione(persona.registra(link)) == RIPRENDI
    persona.mondo.db.execute("UPDATE invites SET status='revoked',revoked_at=now() WHERE id=%s", (numero,))
    persona.conferma_email()
    assert persona.entra(RIPRENDI).headers["location"] == RIPRENDI
    pagina = persona.client.get(RIPRENDI)
    assert pagina.status_code == 410 and "Questo invito è stato revocato" in pagina.text
