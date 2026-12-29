"""Controllo indipendente del giro 12: riferimento all'invito dopo la registrazione ed email di un invito che ne sostituisce un altro."""
import re
import time
from collections import Counter

import psycopg
import pytest
from starlette.requests import Request
from test_g4_accesso_vino_nuovo import mondo  # noqa: F401 - fixture condivisa
from test_g11_verifica_inviti import (  # noqa: F401 - persona e' una fixture condivisa
    COOKIE,
    DESTINATARIO,
    RIPRENDI,
    biscotti,
    destinazione,
    persona,
    ricordato,
)

from qrfacile_app import db as collegamento
from qrfacile_app import invitations_ui
from qrfacile_app.csrf_core import csrf_token_for_request
from qrfacile_app.services import invitations, transactional_email

pytestmark = pytest.mark.integration
SOSTITUITO = "Usa questo link: sostituisce quello che ti avevamo mandato prima."
FORSE = "Se ti è già arrivato un altro link per questo invito, usa questo: il precedente non vale più."


# ================================================================ 1. riferimento all'invito


def nessun_permesso(mondo):  # noqa: F811
    return [mondo.uno(f"SELECT count(*) FROM {t}") for t in ("invitation_grants", "studio_clients", "label_collaborators")] == [0, 0, 0]


def chiudi(mondo, numero, caso):  # noqa: F811
    cambia = {"annullato": "status='revoked',revoked_at=now()", "rifiutato": "status='rejected',rejected_at=now()",
              "accettato": "status='accepted',accepted_at=now(),accepted_by_user_id=inviter_user_id", "segnato-scaduto": "status='expired'",
              "scaduto": "created_at=now()-interval '2 days',expires_at=now()-interval '1 second'"}[caso]
    mondo.db.execute(f"UPDATE invites SET {cambia} WHERE id=%s", (numero,))


@pytest.mark.parametrize("ruolo", ["studio", "winery"])
@pytest.mark.parametrize("caso", ["annullato", "rifiutato", "accettato", "segnato-scaduto", "scaduto", "cancellato"])
def test_un_invito_chiuso_non_si_rinnova(persona, ruolo, caso):  # noqa: F811
    numero, link = persona.invito(ruolo)
    persona.client.get(link)
    if caso == "cancellato":
        persona.mondo.db.execute("DELETE FROM invites WHERE id=%s", (numero,))
    else:
        chiudi(persona.mondo, numero, caso)
    risposta = persona.registra(RIPRENDI, ruolo)
    assert destinazione(risposta) == RIPRENDI and biscotti(risposta) == []
    persona.conferma_email()
    persona.entra(RIPRENDI)
    assert persona.accetta().status_code in (404, 409, 410) and nessun_permesso(persona.mondo)


@pytest.mark.parametrize("caso", ["altro-numero", "firma-cambiata", "firma-corta", "coda", "maiuscole", "zero-davanti", "senza-firma", "inesistente"])
def test_un_riferimento_non_autentico_non_si_rinnova(persona, caso):  # noqa: F811
    """Anche quando il numero indicato è quello di un invito vero, in attesa e destinato a chi si registra."""
    (mio, link), (altro, _) = persona.invito("studio"), persona.invito("collaborator")
    persona.client.get(link)
    numero, firma = persona.client.cookies.get(COOKIE).split(".")
    assert int(numero) == mio
    valore = {"altro-numero": f"{altro}.{firma}", "firma-cambiata": f"{mio}.{'0' if firma[0] != '0' else '1'}{firma[1:]}",
              "firma-corta": f"{mio}.{firma[:-1]}", "coda": f"{mio}.{firma}0", "maiuscole": f"{mio}.{re.sub('[a-f]', 'A', firma)}",
              "zero-davanti": f"0{mio}.{firma}", "senza-firma": f"{mio}.",
              "inesistente": invitations_ui._resume_value(987654321)}[caso]
    client = persona.browser()
    client.cookies.set(COOKIE, valore)
    risposta = persona.registra(RIPRENDI, client=client)
    assert destinazione(risposta) == RIPRENDI and biscotti(risposta) == []
    persona.conferma_email()
    persona.entra(RIPRENDI, client=client)
    persona.client = client
    assert persona.accetta().status_code in (303, 404) and nessun_permesso(persona.mondo)
    assert (persona.stato(mio), persona.stato(altro)) == ("pending", "pending")


@pytest.mark.parametrize("ruolo, tipo, email", [
    ("studio", "studio", "diversa@example.invalid"), ("studio", "wine", "diversa@example.invalid"),
    ("winery", "winery", "diversa@example.invalid"), ("winery", "studio", DESTINATARIO), ("studio", "winery", DESTINATARIO)])
def test_rinnovare_non_apre_nulla_a_chi_non_e_il_destinatario(persona, ruolo, tipo, email):  # noqa: F811
    """Il riferimento rinnovato è lo stesso che il browser aveva: la risposta resta riservata al destinatario."""
    numero, link = persona.invito(tipo)
    aperto, = biscotti(persona.client.get(link))
    risposta = persona.registra(RIPRENDI, ruolo, email=email)
    assert set(biscotti(risposta)) <= {aperto}
    persona.conferma_email()
    persona.entra(RIPRENDI, email)
    pagina = persona.client.get(RIPRENDI)
    assert email == DESTINATARIO or (DESTINATARIO not in pagina.text and "/app/invite/decide" not in pagina.text)
    assert persona.accetta().status_code == 403
    assert persona.stato(numero) == "pending" and nessun_permesso(persona.mondo)


def test_un_riferimento_rinnovato_non_sopravvive_all_annullamento(persona):  # noqa: F811
    numero, link = persona.invito()
    persona.client.get(link)
    assert len(biscotti(persona.registra(RIPRENDI))) == 1 and ricordato(persona.client) == numero
    chiudi(persona.mondo, numero, "annullato")
    persona.conferma_email()
    persona.entra(RIPRENDI)
    assert persona.accetta().status_code == 409 and nessun_permesso(persona.mondo)
    assert biscotti(persona.registra(RIPRENDI, email="seconda@example.invalid")) == []


@pytest.mark.parametrize("ruolo", ["studio", "winery"])
def test_un_email_gia_registrata_risponde_uguale_con_ogni_riferimento(persona, ruolo):  # noqa: F811
    persona.mondo.db.execute("INSERT INTO users (email,pass_hash,role,created_at,email_verified) VALUES (%s,'-','studio',1,1)", (DESTINATARIO,))
    viste = set()
    for caso in ("attesa", "annullato", "scaduto", "falso", "nessuno"):
        numero, link = persona.invito(ruolo)
        client = persona.browser()
        if caso == "falso":
            client.cookies.set(COOKIE, f"{numero}.{'0' * 64}")
        elif caso != "nessuno":
            client.get(link)
            if caso != "attesa":
                chiudi(persona.mondo, numero, caso)
        risposta = persona.registra(RIPRENDI, ruolo, client=client)
        assert biscotti(risposta) == []
        viste.add((risposta.status_code, risposta.headers["location"], risposta.text))
    assert len(viste) == 1


def test_se_l_invito_non_si_legge_la_registrazione_riesce_senza_rinnovo(persona, monkeypatch):  # noqa: F811
    _, link = persona.invito()
    persona.client.get(link)

    def guasto(_numero):
        raise psycopg.OperationalError("prova")

    monkeypatch.setattr(invitations_ui, "_invite_by_id", guasto)
    risposta = persona.registra(RIPRENDI)
    assert destinazione(risposta) == RIPRENDI and biscotti(risposta) == []
    assert persona.mondo.uno("SELECT count(*) FROM users WHERE email='nuova@example.invalid'") == 1


# ================================================================ 2. email dell'invito che ne sostituisce un altro


class Centro:
    """Il Centro inviti della cantina con lo schema completo e un finto SMTP."""

    def __init__(self, mondo, monkeypatch):  # noqa: F811
        self.mondo, self.posta, self.guasta, self.durante = mondo, [], False, None
        centro = self

        class Finto:
            def __init__(self, *_a, **_k):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *_a):
                return False

            def login(self, *_a):
                pass

            def send_message(self, messaggio):
                azione, centro.durante = centro.durante, None
                if azione:
                    azione()
                if centro.guasta:
                    raise transactional_email.smtplib.SMTPDataError(550, b"no")
                centro.posta.append(messaggio.get_content())
                return {}

        monkeypatch.setattr(transactional_email.smtplib, "SMTP_SSL", Finto)
        for nome in ("HOST", "USER", "PASS"):
            monkeypatch.setenv(f"SMTP_{nome}", "finto.example.invalid")
        monkeypatch.setenv("SMTP_PORT", "465")
        self.chi = mondo.mia["titolare"]
        monkeypatch.setattr(invitations_ui, "require_any_role", lambda *_a, **_k: self.chi)
        self.testate = {"x-csrf-token": csrf_token_for_request(Request({"type": "http", "headers": []})), "origin": "http://testserver"}

    def crea(self, **campi):
        risposta = self.mondo.client.post("/app/invitations", data={"recipient_email": DESTINATARIO, "invite_type": "studio", **campi}, headers=self.testate)
        assert risposta.status_code == 200 and "Invito creato" in risposta.text
        return self.mondo.uno("SELECT max(id) FROM invites")

    def reinvia(self, numero):
        self.mondo.db.execute("UPDATE invites SET last_sent_at=last_sent_at-interval '2 minutes' WHERE id=%s", (numero,))
        risposta = self.mondo.client.post(f"/app/invitations/{numero}/resend", headers=self.testate)
        assert risposta.status_code == 200
        return self.mondo.uno("SELECT max(id) FROM invites")


@pytest.fixture
def centro(mondo, monkeypatch):  # noqa: F811
    return Centro(mondo, monkeypatch)


def frasi(testo):
    return (SOSTITUITO in testo, FORSE in testo)


def test_durante_l_invio_nessuna_transazione_e_nessun_blocco(centro):
    visti = []

    def guarda():
        for _ in range(40):  # una connessione appena chiusa può restare in elenco per un attimo
            aperte = centro.mondo.db.execute("""SELECT a.state,a.query FROM pg_stat_activity a WHERE a.datname=current_database()
                AND a.pid<>pg_backend_pid() AND a.backend_type='client backend'
                AND (a.xact_start IS NOT NULL OR EXISTS (SELECT 1 FROM pg_locks l WHERE l.pid=a.pid))""").fetchall()
            if not aperte:
                break
            time.sleep(0.05)
        visti.append(aperte)

    for _ in range(2):
        centro.durante = guarda
        centro.crea()
    assert visti == [[], []] and [frasi(m) for m in centro.posta] == [(False, False), (True, False)]


def test_la_lettura_non_aspetta_chi_sta_modificando_gli_inviti(centro, monkeypatch):
    centro.crea()
    nuovo = centro.crea()
    info = centro.mondo.db.info
    monkeypatch.setenv("PGOPTIONS", "-c lock_timeout=2s")
    with psycopg.connect(info.dsn, password=info.password) as altra:
        altra.execute("SELECT id FROM invites FOR UPDATE")
        altra.execute("SELECT id FROM audit_log FOR UPDATE")
        assert invitations_ui._replaced_note(nuovo) == SOSTITUITO
        altra.rollback()


@pytest.mark.parametrize("quando", ["connessione", "lettura"])
def test_se_il_controllo_fallisce_l_email_parte_e_l_esito_si_registra(centro, monkeypatch, quando):
    centro.crea()
    vera, buona = invitations_ui._replaced_note, collegamento.pg

    def guasta():
        if quando == "connessione":
            raise psycopg.OperationalError("prova")
        conn = buona()
        conn.close()
        return conn

    def controllo(numero):
        with monkeypatch.context() as per_poco:
            per_poco.setattr(collegamento, "pg", guasta)
            return vera(numero)

    monkeypatch.setattr(invitations_ui, "_replaced_note", controllo)
    numero = centro.crea()
    assert len(centro.posta) == 2 and frasi(centro.posta[1]) == (False, False) and "/accept/" in centro.posta[1]
    assert centro.mondo.uno("SELECT last_sent_at IS NOT NULL FROM invites WHERE id=%s", (numero,))


@pytest.mark.parametrize("caso, attesa", [
    ("maiuscole", (True, False)), ("reinviato", (True, False)), ("reinvio-non-riuscito", (False, True)), ("due-non-riusciti", (False, True)),
    ("reinviato-e-annullato", (False, False)), ("accettato", (False, False)), ("terzo", (True, False)), ("altro-vino", (False, False))])
def test_la_frase_e_vera_in_ogni_storia(centro, caso, attesa):
    m = centro.mondo
    uno, due = (m.vino(m.mia) for _ in range(2))
    for vino in (uno, due):
        m.etichetta(vino)
    campi = {}
    if caso == "altro-vino":
        centro.crea(invite_type="wine", wine_id=uno["id"])
        campi = {"invite_type": "wine", "wine_id": due["id"]}
    elif caso == "due-non-riusciti":
        centro.guasta = True
        centro.crea()
        centro.crea()
    else:
        primo = centro.crea()
        if caso == "maiuscole":
            campi = {"recipient_email": " " + DESTINATARIO.upper() + " "}
        elif caso.startswith("rein"):
            centro.guasta = caso == "reinvio-non-riuscito"
            secondo = centro.reinvia(primo)
            if caso == "reinviato-e-annullato":
                invitations.revoke_or_resend(invite_id=secondo, actor=centro.chi)
        elif caso == "accettato":
            chiudi(m, primo, "accettato")
        elif caso == "terzo":
            centro.crea()
    centro.guasta = False
    prima = {r["id"]: r["status"] for r in m.db.execute("SELECT id,status FROM invites").fetchall()}
    centro.crea(**campi)
    dopo = {r["id"]: r["status"] for r in m.db.execute("SELECT id,status FROM invites").fetchall()}
    chiusi = [n for n, stato in prima.items() if stato == "pending" and dopo[n] == "revoked"]
    assert frasi(centro.posta[-1]) == attesa and bool(chiusi) is any(attesa)


def test_la_frase_non_dice_nulla_di_altre_cantine_o_persone(centro):
    """Stessa persona invitata da un'altra cantina, e un'altra persona invitata da questa: email identiche a quelle di un primo invito."""
    altra = centro.mondo.altra
    invitations.create_invitation(invite_type="studio", inviter=altra["titolare"], recipient_email=DESTINATARIO, winery_id=altra["id"], permissions={"can_view": True})
    centro.mondo.db.execute("UPDATE invites SET last_sent_at=now()")
    centro.crea(recipient_email="terza@example.invalid")
    centro.crea()
    pulite = [re.sub(r"/accept/\S+", "/accept/CODICE", testo) for testo in centro.posta]
    assert len(pulite) == 2 and pulite[0] == pulite[1]
    assert altra["nome"] not in pulite[1] and frasi(pulite[1]) == (False, False)
    assert Counter(r["status"] for r in centro.mondo.db.execute("SELECT status FROM invites").fetchall()) == {"pending": 3}


def test_reinvio_ancora_in_viaggio(centro, capsys):
    """Un nuovo invito mentre parte l'email del reinvio: una delle due frasi c'è, e il link nell'email è quello buono."""
    primo = centro.crea()
    centro.durante = centro.crea
    centro.reinvia(primo)
    nuovo = centro.posta[1]
    with capsys.disabled():
        print("\nREINVIO IN VIAGGIO", frasi(nuovo))
    assert any(frasi(nuovo))
    codice = re.search(r"/accept/(\S+)", nuovo).group(1)
    assert invitations.get_invitation(codice)["status"] == "pending"
