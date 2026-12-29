"""Controllo indipendente di affidamenti e accettazioni in fila (PostgreSQL, più connessioni)."""
import random
import secrets
import subprocess
import threading
import time
import types
from collections import Counter

import psycopg
import pytest
import test_g9_verifica_affidamento as carico_lotto
import test_g9_verifica_stalli as carico_operazioni
from fastapi import HTTPException
from psycopg.rows import dict_row
from test_g4_accesso_vino_nuovo import RADICE, mondo  # noqa: F401 - fixture condivisa
from test_g5_admin_cantina import attiva
from test_g7_permessi_creazione import (  # noqa: F401 - altra e' una fixture condivisa
    Richiesta,
    altra,
)
from test_g9_affidamento import Lotto, parole
from test_g9_stalli import attende, terza  # noqa: F401 - terza e' una fixture condivisa
from test_g10_stallo import Salvataggio, affidati, tiene

from qrfacile_app import invitations_ui, premium_ui, publish_routes
from qrfacile_app.services import collaboration_management as servizio
from qrfacile_app.services import invitations, wine_ingredients

pytestmark = pytest.mark.integration
BASE = "8e953ce"


@pytest.fixture(scope="module")
def prima():
    """I due servizi com'erano prima della correzione, letti dalla storia del repository."""
    moduli = []
    for nome in ("invitations", "collaboration_management"):
        letto = subprocess.run(["git", "show", f"{BASE}:qrfacile_app/services/{nome}.py"], cwd=RADICE, capture_output=True, check=False)
        if letto.returncode:
            pytest.skip("manca la storia del repository per il confronto")
        modulo = types.ModuleType(f"prima_{nome}")
        exec(compile(letto.stdout.decode("utf-8"), f"prima_{nome}.py", "exec"), modulo.__dict__)  # noqa: S102 - codice nostro
        moduli.append(modulo)
    vecchi_inviti, vecchio_servizio = moduli
    vecchio_servizio.close_studio_invitations = vecchi_inviti.close_studio_invitations
    vecchio_servizio.lock_winery_invitations = vecchi_inviti.lock_winery_invitations
    return types.SimpleNamespace(inviti=vecchi_inviti, servizio=vecchio_servizio)


ORA = types.SimpleNamespace(inviti=invitations, servizio=servizio)


# ---------------------------------------------------------------- PostgreSQL da solo, senza l'applicazione


def fermabile(mondo, etichetta):  # noqa: F811
    """Vero se un'altra operazione può prendere tutta la riga: nessuno la tiene più."""
    try:
        mondo.db.execute("SELECT 1 FROM wine_labels WHERE id=%s FOR UPDATE NOWAIT", (etichetta,))
    except psycopg.errors.LockNotAvailable:
        return False
    return True


@pytest.mark.parametrize("modo", ["lettura", "chiave-esterna"])
@pytest.mark.parametrize("testo_lungo", [False, True])
def test_a_key_share_lock_taken_during_a_save(mondo, altra, terza, modo, testo_lungo):  # noqa: F811
    lotto = Lotto(mondo)
    etichetta = lotto.etichette[0]
    if testo_lungo:
        salva = Salvataggio(mondo, altra, etichetta, True)
    else:
        altra.execute("UPDATE wine_labels SET updated_at=2 WHERE id=%s", (etichetta,))
    if modo == "lettura":
        terza.execute("SELECT 1 FROM wine_labels WHERE id=%s FOR KEY SHARE", (etichetta,))
    else:
        terza.execute("""INSERT INTO label_collaborators (wine_label_id,collaborator_user_id,role,can_view)
                         VALUES (%s,%s,'studio',TRUE)""", (etichetta, lotto.scelto["id"]))
    if testo_lungo:
        salva.finisce()
    else:
        altra.commit()
    # La terza connessione non ha confermato: il suo blocco dovrebbe valere ancora.
    assert fermabile(mondo, etichetta) is testo_lungo
    terza.rollback()


def test_a_share_lock_waits_for_the_save_and_is_kept(mondo, altra, terza):  # noqa: F811
    lotto = Lotto(mondo)
    etichetta = lotto.etichette[0]
    salva = Salvataggio(mondo, altra, etichetta, True)
    preso = Richiesta(lambda: terza.execute("SELECT 1 FROM wine_labels WHERE id=%s FOR SHARE", (etichetta,)).fetchall())
    preso.join(1)
    assert preso.is_alive()
    salva.finisce()
    preso.fine()
    assert not fermabile(mondo, etichetta)
    terza.rollback()


# ---------------------------------------------------------------- nessun nuovo giro di attese


OPERAZIONI = ("accetta", "accetta-vino", "singola", "ritira", "lotto", "nuova", "scollega", "profilo", "reinvia", "revoca")
ORDINI = [random.Random(seme).sample(OPERAZIONI, len(OPERAZIONI)) for seme in range(8)]


@pytest.mark.parametrize("fermo", ["pubblicazione", "approvazione", "salvataggio", "affidamento"])
@pytest.mark.parametrize("ordine", ORDINI, ids=range(len(ORDINI)))
def test_everything_queued_behind_one_operation_finishes(mondo, altra, ordine, fermo):  # noqa: F811
    lotto = Lotto(mondo)
    titolare, cantina, vino = lotto.titolare, mondo.mia["id"], lotto.vino
    quarto, quinto = mondo.persona("studio"), mondo.persona("studio")
    mondo.db.execute("UPDATE users SET email_verified=1")

    def invita(tipo, persona, n=0):
        return invitations.create_invitation(
            invite_type=tipo, inviter=titolare, recipient_email=persona["email"], winery_id=cantina,
            label_id=lotto.etichette[n] if tipo == "label" else None, wine_id=vino["id"] if tipo == "wine" else None,
            permissions={"can_view": True, "can_edit": True})

    legami = {p["id"]: mondo.uno("SELECT id FROM studio_clients WHERE studio_user_id=%s", (p["id"],)) for p in (lotto.prima, lotto.scelto)}
    accettato = invita("label", quinto, 1)
    invitations.decide_invitation(raw=accettato["raw_token"], user=quinto, decision="accept")
    per_etichetta, per_vino, in_attesa = invita("label", lotto.arrivato), invita("wine", quarto), invita("label", lotto.scelto, 1)
    mondo.db.execute("UPDATE invites SET last_sent_at=NULL")
    azioni = {
        "accetta": lambda: invitations.decide_invitation(raw=per_etichetta["raw_token"], user=lotto.arrivato, decision="accept"),
        "accetta-vino": lambda: invitations.decide_invitation(raw=per_vino["raw_token"], user=quarto, decision="accept"),
        "singola": lambda: servizio.assign_studio_to_label(actor=titolare, label_id=lotto.etichette[0], studio_user_id=lotto.scelto["id"]),
        "ritira": lambda: servizio.clear_label_collaboration(actor=titolare, label_id=lotto.etichette[1]),
        "lotto": lambda: mondo.invia(titolare, f"/app/wine/{vino['id']}/management/set", management_value=f"studio:{lotto.scelto['id']}"),
        "nuova": lambda: mondo.invia(titolare, "/app/new-label/create", wine_id=vino["id"], studio_work_mode="connected",
                                     assigned_studio_user_id=lotto.scelto["id"]),
        "scollega": lambda: servizio.revoke_studio_connection(actor=titolare, studio_client_id=legami[lotto.prima["id"]]),
        "profilo": lambda: servizio.update_studio_connection_profile(
            actor=titolare, studio_client_id=legami[lotto.scelto["id"]], profile="view"),
        "reinvia": lambda: invitations.revoke_or_resend(invite_id=in_attesa["id"], actor=titolare, resend=True),
        "revoca": lambda: invitations.revoke_invitation_access(invite_id=accettato["id"], actor=titolare),
    }
    salva = None
    if fermo == "pubblicazione":
        cur = altra.cursor(row_factory=dict_row)
        publish_routes._set_qr_status(cur, vino["qr"], "attiva")
        publish_routes._set_labels_public(cur, vino["id"], True)
    elif fermo == "approvazione":
        for tabella, numero in (("wineries", cantina), ("qr_items", vino["qr"]), ("qr_wines", vino["id"])):
            altra.execute(f"SELECT 1 FROM {tabella} WHERE id=%s FOR NO KEY UPDATE", (numero,))
    elif fermo == "salvataggio":
        salva = Salvataggio(mondo, altra, lotto.etichette[0], True)
    else:
        tiene(altra, lotto.etichette[0], lotto.prima)
    richieste = {}
    for nome in ordine:
        richieste[nome] = Richiesta(azioni[nome])
        richieste[nome].join(.08)
    assert any(r.is_alive() for r in richieste.values())
    salva.finisce() if salva else altra.commit()
    for nome, richiesta in richieste.items():
        richiesta.join(30)
        assert not richiesta.is_alive(), nome
        assert richiesta.errore is None or isinstance(richiesta.errore, HTTPException), (nome, richiesta.errore)
    assert not isinstance(richieste["singola"].errore, HTTPException) and richieste["lotto"].risposta.status_code == 303
    senza_diritto = mondo.db.execute(
        """SELECT lc.id FROM label_collaborators lc JOIN wine_labels wl ON wl.id=lc.wine_label_id
           LEFT JOIN studio_clients sc ON sc.studio_user_id=lc.collaborator_user_id AND sc.winery_id=wl.winery_id
           WHERE lc.active AND (sc.id IS NULL OR (lc.can_edit AND NOT sc.can_edit) OR lc.can_publish)""").fetchall()
    assert senza_diritto == []


def test_an_acceptance_that_widens_the_link_and_the_single_label_both_finish(mondo, altra):  # noqa: F811
    """Ampliare il collegamento tocca tutte le righe dello studio, anche quelle ritirate, prima dell'etichetta."""
    lotto = Lotto(mondo)
    inviti = [invitations.create_invitation(
        invite_type="label", inviter=lotto.titolare, recipient_email=lotto.arrivato["email"], winery_id=mondo.mia["id"],
        label_id=lotto.etichette[n], permissions={"can_view": True, "can_edit": modifica}) for n, modifica in ((0, False), (1, False))]
    for invito in inviti:
        invitations.decide_invitation(raw=invito["raw_token"], user=lotto.arrivato, decision="accept")
    servizio.clear_label_collaboration(actor=lotto.titolare, label_id=lotto.etichette[1])
    nuovo = invitations.create_invitation(
        invite_type="label", inviter=lotto.titolare, recipient_email=lotto.arrivato["email"], winery_id=mondo.mia["id"],
        label_id=lotto.etichette[1], permissions={"can_view": True, "can_edit": True})
    altra.execute("UPDATE wine_labels SET updated_at=2 WHERE id=ANY(%s)", (lotto.etichette,))
    accetta = Richiesta(lambda: invitations.decide_invitation(raw=nuovo["raw_token"], user=lotto.arrivato, decision="accept"))
    attende(mondo, accetta, altra)
    altre = []
    for azione in (
        lambda: servizio.assign_studio_to_label(actor=lotto.titolare, label_id=lotto.etichette[1], studio_user_id=lotto.scelto["id"]),
        lambda: servizio.assign_studio_to_label(actor=lotto.titolare, label_id=lotto.etichette[0], studio_user_id=lotto.arrivato["id"]),
    ):
        altre.append(Richiesta(azione))
        altre[-1].join(.3)
    altra.commit()
    assert accetta.fine()["status"] == "accepted" and all(r.fine() for r in altre)
    assert (0, lotto.arrivato["id"]) in affidati(lotto)


# ---------------------------------------------------------------- chi salva mentre altri affidano


def test_saving_and_publishing_do_not_wait_for_a_single_label_in_line(mondo, altra, terza):  # noqa: F811
    lotto = Lotto(mondo)
    altra.execute("SELECT 1 FROM studio_clients WHERE studio_user_id=%s FOR UPDATE", (lotto.scelto["id"],))
    singola = Richiesta(lambda: servizio.assign_studio_to_label(
        actor=lotto.titolare, label_id=lotto.etichette[0], studio_user_id=lotto.scelto["id"]))
    attende(mondo, singola, altra)
    terza.execute("SET lock_timeout='2s'")
    cur = terza.cursor(row_factory=dict_row)
    publish_routes._set_qr_status(cur, lotto.vino["qr"], "attiva")
    publish_routes._set_labels_public(cur, lotto.vino["id"], True)
    cur.execute("UPDATE wine_labels SET title_override=%s WHERE id=%s", (secrets.token_hex(8000), lotto.etichette[0]))
    terza.commit()
    # Ingredienti e nuove etichette dello stesso vino aspettano, come già dietro all'affidamento del lotto.
    terza.execute("SET lock_timeout='1s'")
    with pytest.raises(psycopg.errors.LockNotAvailable):
        wine_ingredients.lock_wine(terza.cursor(row_factory=dict_row), lotto.vino["id"])
    terza.rollback()
    altra.commit()
    assert singola.fine()


@pytest.mark.parametrize("carico, giro", [(c, g) for c, volte in (
    ("lotto", 3), ("operazioni", 3), ("operazioni-prima", 1)) for g in range(volte)])
def test_the_two_loads_with_long_texts_being_saved(mondo, monkeypatch, capsys, prima, carico, giro):  # noqa: F811
    """I due carichi del giro 9 con due persone che salvano testi lunghi. Con il codice di prima si conta soltanto."""
    modulo = carico_lotto if carico.startswith("lotto") else carico_operazioni
    vecchio = carico.endswith("-prima")
    if vecchio:
        monkeypatch.setattr(modulo, "servizio", prima.servizio)
        monkeypatch.setattr(modulo, "invitations", prima.inviti)
    basta, tempi, errori, rosse = threading.Event(), [], [], []

    def salva(seme):
        caso = random.Random(seme)
        with psycopg.connect(mondo.db.info.dsn, password=mondo.db.info.password, autocommit=True) as db:
            while not basta.is_set():
                inizio = time.monotonic()
                try:
                    db.execute("""UPDATE wine_labels SET title_override=%s WHERE id=(
                                    SELECT id FROM wine_labels ORDER BY random() LIMIT 1)""", (caso.randbytes(8000).hex(),))
                except psycopg.Error as errore:
                    errori.append(f"{type(errore).__name__}: {errore}")
                tempi.append(time.monotonic() - inizio)
                time.sleep(.002)

    prova = modulo.test_many_people_on_one_lot if modulo is carico_lotto else modulo.test_the_other_operations_together
    salvano = [threading.Thread(target=salva, args=(10 * giro + n,), daemon=True) for n in range(2)]
    for uno in salvano:
        uno.start()
    try:
        prova(mondo, monkeypatch, capsys)
    except AssertionError as errore:
        rosse.append(str(errore)[-1500:])
    finally:
        basta.set()
        for uno in salvano:
            uno.join(30)
    tempi.sort()
    with capsys.disabled():
        print(f"\nCARICO {carico}: giro={giro} rosse={len(rosse)} salvataggi={len(tempi)} mediana={tempi[len(tempi) // 2]:.3f}s "
              f"p99={tempi[len(tempi) * 99 // 100]:.3f}s massimo={tempi[-1]:.3f}s errori={len(errori)}")
        for rossa in rosse:
            print("ROSSA", carico, " | ".join(r.strip() for r in rossa.splitlines() if "ERRORE" in r or "assert" in r)[:700])
    if not vecchio:
        assert rosse == [] and errori == []
        assert tempi[-1] < 5


# ---------------------------------------------------------------- stessi permessi di prima


class Lato:
    """Una cantina con tre studi e due vini, usata con il codice di prima oppure con quello di adesso."""

    def __init__(self, mondo, codice):  # noqa: F811
        self.mondo, self.codice, self.inviti = mondo, codice, []
        self.cantina = mondo.cantina("Cantina di confronto")
        self.titolare = self.cantina["titolare"]
        self.studi = [mondo.persona("studio") for _ in range(3)]
        self.vini = [mondo.vino(self.cantina) for _ in range(2)]
        self.etichette = [mondo.etichetta(vino) for vino in self.vini for _ in range(2)]

    def legame(self, s):
        riga = self.mondo.db.execute("SELECT id FROM studio_clients WHERE studio_user_id=%s AND winery_id=%s",
                                     (self.studi[s]["id"], self.cantina["id"])).fetchone()
        return riga["id"] if riga else 0

    def invita(self, tipo, s, n, modifica, crea):
        permessi = {"can_view": True, "can_edit": modifica, "can_create": crea}
        da_studio = tipo == "winery"
        fatto = self.codice.inviti.create_invitation(
            invite_type=tipo, inviter=self.studi[s] if da_studio else self.titolare,
            recipient_email=(self.titolare if da_studio else self.studi[s])["email"],
            winery_id=None if da_studio else self.cantina["id"], permissions=permessi,
            label_id=self.etichette[n] if tipo == "label" else None, wine_id=self.vini[n % 2]["id"] if tipo == "wine" else None)
        self.inviti.append((fatto["id"], self.titolare if da_studio else self.studi[s], self.studi[s] if da_studio else self.titolare))

    def rispondi(self, k, decisione):
        numero, persona, _ = self.inviti[k]
        return self.codice.inviti.decide_invitation_by_id(invite_id=numero, user=persona, decision=decisione)["status"]

    def revoca(self, k):
        numero, _, mittente = self.inviti[k]
        esito = self.codice.inviti.revoke_invitation_access(invite_id=numero, actor=mittente)
        return {c: v for c, v in esito.items() if c != "id"}

    def annulla(self, k):
        numero, _, mittente = self.inviti[k]
        return self.codice.inviti.revoke_or_resend(invite_id=numero, actor=mittente)["status"]

    def affida(self, n, s, profilo):
        self.codice.servizio.assign_studio_to_label(
            actor=self.titolare, label_id=self.etichette[n], studio_user_id=self.studi[s]["id"], profile=profilo)

    def ritira(self, n):
        return self.codice.servizio.clear_label_collaboration(actor=self.titolare, label_id=self.etichette[n])["deactivated"]

    def lotto(self, n, s):
        valore = "self" if s is None else f"studio:{self.studi[s]['id']}"
        risposta = self.mondo.invia(self.titolare, f"/app/wine/{self.vini[n]['id']}/management/set", management_value=valore)
        return risposta.status_code, "err=" in risposta.headers.get("location", "")

    def nuova(self, n):
        stato = self.mondo.invia(self.titolare, "/app/new-label/create", wine_id=self.vini[n]["id"], studio_work_mode="self").status_code
        self.etichette.append(self.mondo.uno("SELECT max(id) FROM wine_labels WHERE wine_id=%s", (self.vini[n]["id"],)))
        return stato

    def profilo(self, s, quale):
        self.codice.servizio.update_studio_connection_profile(actor=self.titolare, studio_client_id=self.legame(s), profile=quale)

    def scollega(self, s):
        return self.codice.servizio.revoke_studio_connection(actor=self.titolare, studio_client_id=self.legame(s))["labels_revoked"]

    def collega(self, s, modifica, crea):
        if not self.legame(s):
            self.mondo.collega(self.studi[s], self.cantina, modifica=modifica, crea=crea)

    def esegui(self, nome, valori):
        try:
            return getattr(self, nome)(*valori)
        except HTTPException as errore:
            return errore.status_code, errore.detail
        except (psycopg.Error, RuntimeError) as errore:
            return type(errore).__name__, str(errore).splitlines()[0]

    def accessi(self):
        chi = {p["id"]: s for s, p in enumerate(self.studi)}
        dove = {numero: n for n, numero in enumerate(self.etichette)}
        legami = {chi[r["studio_user_id"]]: (r["can_view"], r["can_edit"], r["can_create"]) for r in self.mondo.db.execute(
            "SELECT * FROM studio_clients WHERE winery_id=%s", (self.cantina["id"],)).fetchall()}
        righe = {(dove[r["wine_label_id"]], chi[r["collaborator_user_id"]]):
                 (r["can_view"], r["can_edit"], r["can_media"], r["can_export"], r["can_publish"]) for r in self.mondo.db.execute(
                     "SELECT * FROM label_collaborators WHERE active AND wine_label_id=ANY(%s)", (self.etichette,)).fetchall()}
        stati = [self.mondo.uno("SELECT status FROM invites WHERE id=%s", (numero,)) for numero, _, _ in self.inviti]
        return legami, righe, stati

    def concessioni(self):
        quale = {numero: k for k, (numero, _, _) in enumerate(self.inviti)}
        return Counter((quale[r["invitation_id"]], r["scope_type"]) for r in self.mondo.db.execute(
            "SELECT * FROM invitation_grants WHERE active AND invitation_id=ANY(%s)", (list(quale),)).fetchall())


def passa_il_tempo(mondo):  # noqa: F811
    """Ogni azione avviene due ore dopo la precedente. Senza le regole del database: non deve cambiare alcun permesso."""
    mondo.db.execute("SET session_replication_role=replica")
    mondo.db.execute("""UPDATE invites SET created_at=created_at-interval '2 hours',accepted_at=accepted_at-interval '2 hours',
                               last_sent_at=last_sent_at-interval '2 hours'""")
    mondo.db.execute("UPDATE invitation_grants SET created_at=created_at-interval '2 hours'")
    mondo.db.execute("UPDATE label_collaborators SET created_at=created_at-interval '2 hours'")
    mondo.db.execute("UPDATE studio_clients SET created_at=created_at-7200")
    mondo.db.execute("SET session_replication_role=DEFAULT")


def passo(caso, lato, tipi):
    s, n = caso.randrange(2 if len(tipi) < 7 else 3), caso.randrange(4)
    nome = caso.choices(
        ["invita", "rispondi", "revoca", "annulla", "affida", "ritira", "lotto", "nuova", "profilo", "scollega", "collega"],
        [7, 8, 8, 1, 2, 3, 1, 1, 1, .4, .6])[0]
    # Quasi sempre un invito a cui l'azione si applica davvero; a volte uno qualsiasi, come un vecchio pulsante.
    aperti = sorted({k for k, _ in lato.concessioni()}) if nome == "revoca" else [
        k for k, stato in enumerate(lato.accessi()[2]) if stato == "pending"]
    k = caso.choice(aperti) if aperti and caso.random() < .85 else caso.randrange(len(lato.inviti)) if lato.inviti else None
    if nome in ("rispondi", "revoca", "annulla") and k is None:
        nome = "invita"
    return nome, {
        "invita": lambda: (caso.choice(tipi), s, n,
                           caso.random() < .5, caso.random() < .2),
        "rispondi": lambda: (k, caso.choice(["accept"] * 6 + ["reject"])), "revoca": lambda: (k,), "annulla": lambda: (k,),
        "affida": lambda: (n, s, caso.choice(["view", "graphic"])), "ritira": lambda: (n,),
        "lotto": lambda: (n % 2, caso.choice([None, s])), "nuova": lambda: (n % 2,),
        "profilo": lambda: (s, caso.choice(["view", "graphic", "full"])), "scollega": lambda: (s,),
        "collega": lambda: (s, caso.random() < .5, caso.random() < .3),
    }[nome]()


@pytest.mark.parametrize("gruppo", range(4))
def test_the_same_actions_leave_the_same_permissions(mondo, prima, capsys, gruppo):  # noqa: F811
    conta, chiuse_in_piu, saltate = Counter(), 0, 0
    # Nei gruppi dispari solo etichette e vini: lì il collegamento nasce dagli inviti e finisce con loro.
    tipi = ["label", "label", "wine"] if gruppo % 2 else ["label", "label", "label", "wine", "studio", "collaborator", "winery"]
    for seme in range(gruppo * 100, gruppo * 100 + 15):
        caso, ieri, oggi = random.Random(seme), Lato(mondo, prima), Lato(mondo, ORA)
        mondo.db.execute("UPDATE users SET email_verified=1")
        rimaste, storia = set(), []
        for _ in range(45):
            nome, valori = passo(caso, oggi, tipi)
            if nome in ("revoca", "rispondi") and valori[0] in rimaste:
                saltate += 1  # concessione che solo il codice di prima lascia aperta: vista nella prova qui sotto
                continue
            esiti = [lato.esegui(nome, valori) for lato in (ieri, oggi)]
            storia.append((nome, valori, esiti[1]))
            assert esiti[0] == esiti[1], (seme, storia)
            assert ieri.accessi() == oggi.accessi(), (seme, storia)
            vecchie, nuove = ieri.concessioni(), oggi.concessioni()
            assert not nuove - vecchie, (seme, storia)
            legati = oggi.accessi()[0]
            for k, tipo in vecchie - nuove:
                if k not in rimaste:
                    # Si chiude solo la concessione di un'etichetta, per uno studio rimasto senza collegamento.
                    persona = oggi.inviti[k][1]
                    assert tipo == "label" and oggi.studi.index(persona) not in legati, (seme, storia)
                    rimaste.add(k)
                    chiuse_in_piu += 1
            conta[nome, "ok" if not (isinstance(esiti[1], tuple) and esiti[1][0] != 303) else str(esiti[1][0])] += 1
            passa_il_tempo(mondo)
    with capsys.disabled():
        print(f"\nCONFRONTO {gruppo}: chiuse in più={chiuse_in_piu} saltate={saltate} "
              + ", ".join(f"{a} {b}={n}" for (a, b), n in sorted(conta.items())))
    assert conta["rispondi", "ok"] > 60 and conta["revoca", "ok"] > 40 and sum(conta.values()) > 500
    assert chiuse_in_piu or not gruppo % 2, "nessun collegamento finito con concessioni rimaste: il confronto non basta"


@pytest.mark.parametrize("resta", ["vino", "etichetta", "collaboratore", "a-mano", "altra-cantina"])
def test_another_valid_concession_keeps_its_access(mondo, resta):  # noqa: F811
    """Ritirata a mano la prima etichetta e revocata la seconda: ciò che è ancora concesso non cambia."""
    lato = Lato(mondo, ORA)
    mondo.db.execute("UPDATE users SET email_verified=1")
    for n in (0, 1):
        lato.invita("label", 0, n, True, False)
        assert lato.rispondi(n, "accept") == "accepted"
    if resta == "altra-cantina":
        fuori = Lato(mondo, ORA)
        fuori.studi = lato.studi
        fuori.invita("label", 0, 2, True, False)
        assert fuori.rispondi(0, "accept") == "accepted"
        tenuta = fuori
    else:
        tenuta = lato
        if resta == "a-mano":
            lato.affida(2, 0, "graphic")
        else:
            lato.invita({"vino": "wine", "etichetta": "label", "collaboratore": "collaborator"}[resta], 0, 3, True, False)
            assert lato.rispondi(2, "accept") == "accepted"
    lato.ritira(0)
    lato.revoca(1)
    legami, righe, _ = tenuta.accessi()
    assert legami[0][:2] == (True, True)
    if resta != "collaboratore":
        assert any(s == 0 and permessi[:3] == (True, True, True) for (_, s), permessi in righe.items())
        assert (1, 0) not in lato.accessi()[1] and (0, 0) not in lato.accessi()[1]
    if resta != "a-mano":
        assert sum(tenuta.concessioni().values()) >= 1
    if resta == "altra-cantina":
        assert lato.accessi()[0] == {} and not lato.concessioni()


@pytest.mark.parametrize("quando", ["prima", "ora"])
def test_an_old_invitation_revoked_after_a_new_start(mondo, prima, quando):  # noqa: F811
    """Collegamento finito, studio ricollegato a mano con la stessa etichetta, poi «Revoca accesso» sul vecchio invito."""
    lato = Lato(mondo, prima if quando == "prima" else ORA)
    mondo.db.execute("UPDATE users SET email_verified=1")
    for n in (0, 1):
        lato.invita("label", 0, n, False, False)
        lato.rispondi(n, "accept")
    for azione in (lambda: lato.ritira(0), lambda: lato.revoca(1), lambda: lato.collega(0, True, False), lambda: lato.affida(0, 0, "view")):
        passa_il_tempo(mondo)
        azione()
    passa_il_tempo(mondo)
    esito = lato.esegui("revoca", (0,))
    if quando == "prima":
        assert esito["grants_revoked"] == 1 and lato.accessi()[1] == {}
    else:
        assert esito[0] == 409 and list(lato.accessi()[1]) == [(0, 0)]


# ---------------------------------------------------------------- collegamento nato o sparito durante l'attesa


class Cursore:
    """Il cursore vero; prima di una certa istruzione fa succedere qualcosa da un'altra connessione."""

    def __init__(self, vero, incontri):
        self.vero, self.incontri = vero, incontri

    def __getattr__(self, nome):
        return getattr(self.vero, nome)

    def execute(self, query, *altri):
        for inizio in [i for i in self.incontri if query.strip().startswith(i)]:
            self.incontri.pop(inizio)()
        return self.vero.execute(query, *altri)


def con_incontri(monkeypatch, modulo, incontri):
    collega = modulo._link_for_labels
    monkeypatch.setattr(modulo, "_link_for_labels", lambda cur, **valori: collega(Cursore(cur, incontri) if incontri else cur, **valori))


def test_a_link_that_disappears_is_explained_and_leaves_nothing(mondo, monkeypatch):  # noqa: F811
    lotto = Lotto(mondo)
    invito = invitations.create_invitation(
        invite_type="label", inviter=lotto.titolare, recipient_email=lotto.arrivato["email"], winery_id=mondo.mia["id"],
        label_id=lotto.etichette[0], permissions={"can_view": True, "can_edit": True})
    con_incontri(monkeypatch, invitations, {
        "INSERT INTO studio_clients": lambda: mondo.collega(lotto.arrivato, mondo.mia),
        "SELECT 1 FROM studio_clients": lambda: mondo.db.execute(
            "DELETE FROM studio_clients WHERE studio_user_id=%s", (lotto.arrivato["id"],))})
    monkeypatch.setattr(invitations_ui, "require_csrf", lambda *valori: None)
    monkeypatch.setattr(invitations_ui, "_resume_id", lambda request: invito["id"])

    def stato():
        return [mondo.uno(q, (lotto.arrivato["id"],)) for q in (
            "SELECT count(*) FROM studio_clients WHERE studio_user_id=%s",
            "SELECT count(*) FROM label_collaborators WHERE collaborator_user_id=%s",
            "SELECT count(*) FROM invitation_grants WHERE user_id=%s",
            "SELECT count(*) FROM audit_log WHERE user_id=%s")] + [
            mondo.uno("SELECT status FROM invites WHERE id=%s", (invito["id"],))]

    risposta = mondo.invia(lotto.arrivato, "/app/invite/decide", decision="accept")
    assert risposta.status_code == 409
    testo = parole(risposta.text)
    assert "La cantina sta cambiando questo accesso: riprova tra poco" in testo and "Torna indietro" in testo
    assert stato() == [0, 0, 0, 0, "pending"]
    assert mondo.invia(lotto.arrivato, "/app/invite/decide", decision="accept").status_code == 303
    assert stato() == [1, 1, 1, 1, "accepted"]


@pytest.mark.parametrize("quando", ["prima", "ora"])
def test_two_invitations_accepted_together_by_a_new_studio(mondo, monkeypatch, capsys, prima, quando):  # noqa: F811
    """Uno in sola lettura e uno con modifica: qui conta che il codice di adesso faccia come quello di prima."""
    codice = prima if quando == "prima" else ORA
    lato = Lato(mondo, codice)
    mondo.db.execute("UPDATE users SET email_verified=1")
    lato.invita("label", 0, 0, False, False)
    lato.invita("label", 0, 1, True, False)
    con_incontri(monkeypatch, codice.inviti, {"INSERT INTO studio_clients": lambda: lato.rispondi(0, "accept")})
    assert lato.rispondi(1, "accept") == "accepted"
    legami, righe, _ = lato.accessi()
    with capsys.disabled():
        print(f"\nINSIEME {quando}: collegamento={legami} etichette={righe}")
    assert legami == {0: (True, False, False)} and set(righe) == {(0, 0), (1, 0)}


# ---------------------------------------------------------------- nuova etichetta affidata a uno studio


LEGAMI = {"assente": None, "vista": (True, False, False), "modifica": (True, True, False), "crea": (True, True, True),
          "crea-senza-modifica": (True, False, True), "senza-vista": (False, True, True)}
MODI = ("self", "connected", "nessuno", "invite")


def modulo(lato, vino, modo, scelto, **altro):
    campi = {"wine_id": vino["id"], "studio_work_mode": modo, "label_type": "back", "language": "en", "title_override": "Retro export"}
    if modo in ("connected", "nessuno"):
        campi |= {"studio_work_mode": "connected", "assigned_studio_user_id": scelto["id"] if modo == "connected" else 0}
    if modo == "invite":
        campi["invite_studio_email"] = scelto["email"]
    return campi | altro


def dopo_i_blocchi(monkeypatch, azione):
    """`azione` avviene una volta sola, appena «Crea etichetta» ha preso i suoi primi blocchi."""
    originale, da_fare = premium_ui._lock_label_creation, [azione]

    def con_incontro(*valori):
        originale(*valori)
        if da_fare:
            da_fare.pop()()

    monkeypatch.setattr(premium_ui, "_lock_label_creation", con_incontro)


@pytest.mark.parametrize("nato", [False, True], ids=["da-tempo", "appena-nato"])
@pytest.mark.parametrize("autore", ["winery", "admin", "studio", "collaborator"])
def test_a_normal_creation_gives_the_same_permissions(mondo, monkeypatch, capsys, autore, nato):  # noqa: F811
    """Con e senza il nuovo passaggio, senza nessuno che intanto cambi il collegamento: stessa risposta, stessi permessi."""
    vero, esiti = premium_ui._hold_chosen_studio, Counter()
    creazione = premium_ui._lock_label_creation
    for (nome, diritti), modo, invitato in [(x, m, i) for x in LEGAMI.items() for m in MODI for i in (False, True)]:
        viste = []
        for passaggio in (lambda *valori: True, vero):
            lato = Lato(mondo, ORA)
            mondo.db.execute("UPDATE users SET email_verified=1")
            scelto = mondo.persona("collaborator" if autore == "collaborator" else "studio")
            mondo.db.execute("UPDATE users SET email_verified=1")
            lato.studi[2] = scelto
            if invitato:  # un altro studio ha già un invito a tutto il vino
                lato.invita("wine", 0, 0, True, False)
                lato.rispondi(0, "accept")
            collega = (lambda lato=lato, diritti=diritti: mondo.collega(
                lato.studi[2], lato.cantina, *diritti)) if diritti else (lambda: None)
            monkeypatch.setattr(premium_ui, "_lock_label_creation", creazione)
            dopo_i_blocchi(monkeypatch, collega) if nato else collega()
            chi = {"winery": lato.titolare, "admin": mondo.persona("admin")}.get(autore, scelto)
            if autore == "admin":
                attiva(mondo, chi, lato.cantina)
            if autore in PERSONE_CHE_CREANO and diritti and not nato:  # chi crea deve avere già un'etichetta del vino
                mondo.db.execute("""INSERT INTO label_collaborators (wine_label_id,collaborator_user_id,role,can_view,can_edit)
                                    VALUES (%s,%s,'studio',TRUE,TRUE)""", (lato.etichette[0], scelto["id"]))
            monkeypatch.setattr(premium_ui, "_hold_chosen_studio", passaggio)
            risposta = mondo.invia(chi, "/app/new-label/create", **modulo(lato, lato.vini[0], modo, scelto))
            nuove = [r["id"] for r in mondo.db.execute(
                "SELECT id FROM wine_labels WHERE winery_id=%s AND NOT id=ANY(%s) ORDER BY id", (lato.cantina["id"], lato.etichette))]
            lato.etichette += nuove
            legami, righe, _ = lato.accessi()
            for (_, s), (vede, cambia, *_resto, pubblica) in righe.items():
                assert vede <= legami[s][0] and cambia <= legami[s][1] and not pubblica
            viste.append((risposta.status_code, len(nuove), legami, righe,
                          mondo.uno("SELECT count(*) FROM invites WHERE winery_id=%s AND status='pending'", (lato.cantina["id"],)),
                          premium_ui.CHOOSE_STUDIO in risposta.text))
        assert viste[0] == viste[1], (nome, modo, invitato, viste)
        esiti[modo, viste[1][0]] += 1
        assert (viste[1][0] == 303) == (viste[1][1] == 1)
    with capsys.disabled():
        print(f"\nCREAZIONE {autore} nato={nato}: {dict(esiti)}")
    assert any(stato == 303 for _, stato in esiti) or (autore in PERSONE_CHE_CREANO and nato)


PERSONE_CHE_CREANO = ("studio", "collaborator")
TABELLE = ("wine_labels", "label_collaborators", "qr_items", "qr_wines", "credit_ledger", "invites", "invitation_grants", "audit_log")


def test_the_refused_form_keeps_everything_and_saves_nothing(mondo, monkeypatch):  # noqa: F811
    lato = Lato(mondo, ORA)
    resta = mondo.collega(lato.studi[0], lato.cantina) and lato.studi[0]
    mondo.db.execute("INSERT INTO credit_ledger (user_id,credit_type,delta,reason,created_at) VALUES (%s,'wine',3,'prova',1)",
                     (lato.titolare["id"],))

    def contenuto():
        return {t: mondo.uno(f"SELECT coalesce(jsonb_agg(to_jsonb(t) ORDER BY to_jsonb(t)::text),'[]') FROM {t} t") for t in TABELLE}

    prima_di, chiave, scelto = contenuto(), "c" * 32, lato.studi[1]
    campi = modulo(lato, lato.vini[1], "connected", scelto, creation_key=chiave)
    risposta = mondo.invia(lato.titolare, "/app/new-label/create", **campi)
    assert risposta.status_code == 422 and contenuto() == prima_di
    testo = risposta.text
    assert premium_ui.CHOOSE_STUDIO in testo and f'value="{chiave}"' in testo and 'value="Retro export"' in testo
    assert '<option value="back" selected>' in testo and '<option value="en" selected>' in testo
    assert f"<option value='{lato.vini[1]['id']}' selected>" in testo and resta["email"] in testo
    # Lo stesso modulo, con lo studio che c'è, crea una sola etichetta anche premendo due volte insieme.
    campi["assigned_studio_user_id"] = resta["id"]
    due = [Richiesta(lambda: mondo.invia(lato.titolare, "/app/new-label/create", **campi)) for _ in range(2)]
    risposte = [uno.fine() for uno in due]
    assert [r.status_code for r in risposte] == [303, 303] and len({r.headers["location"] for r in risposte}) == 1
    dopo = contenuto()
    assert len(dopo["wine_labels"]) == len(prima_di["wine_labels"]) + 1 and len(dopo["label_collaborators"]) == 1
    assert dopo["credit_ledger"] == prima_di["credit_ledger"] and len(dopo["qr_items"]) == len(prima_di["qr_items"])


@pytest.mark.parametrize("seme", range(16))
def test_a_creation_with_a_link_just_born_and_everyone_else(mondo, monkeypatch, seme):  # noqa: F811
    """Il collegamento nasce per ultimo, fuori dall'ordine delle persone: tutti finiscono, senza accessi in più."""
    caso, lato = random.Random(seme), Lato(mondo, ORA)
    mondo.db.execute("UPDATE users SET email_verified=1")
    # Chi è invitato al vino viene prima o dopo, per numero, dello studio scelto.
    invitato, scelto = (0, 2) if seme % 2 else (2, 0)
    lato.invita("wine", invitato, 0, True, False)
    lato.rispondi(0, "accept")
    lato.collega(1, True, True)
    lato.invita("label", scelto, 2, True, False)  # accettato durante la creazione: crea il collegamento
    lato.invita("label", scelto, 0, True, False)
    lato.invita("wine", scelto, 1, True, False)
    richieste = {}

    def chiama(nome, valori):
        return Richiesta(lambda: getattr(lato, nome)(*valori))

    def arrivano():
        lato.rispondi(1, "accept")
        altre = [("rispondi", (2, "accept")), ("rispondi", (3, "accept")), ("lotto", (0, scelto)), ("lotto", (1, scelto)),
                 ("affida", (0, scelto, "graphic")), ("affida", (2, 1, "graphic")), ("ritira", (2,)), ("profilo", (scelto, "view")),
                 ("profilo", (invitato, "view")), ("revoca", (0,)), ("revoca", (1,)), ("scollega", (scelto,)), ("scollega", (1,))]
        for n, azione in enumerate(caso.sample(altre, 7)):
            richieste[n, *azione] = chiama(*azione)
            richieste[n, *azione].join(caso.choice([0, .05]))

    dopo_i_blocchi(monkeypatch, arrivano)
    crea = Richiesta(lambda: mondo.invia(lato.titolare, "/app/new-label/create", **modulo(lato, lato.vini[0], "connected", lato.studi[scelto])))
    risposta = crea.fine()
    assert risposta.status_code in (303, 422)
    for azione, richiesta in richieste.items():
        richiesta.join(30)
        assert not richiesta.is_alive(), azione
        assert richiesta.errore is None or isinstance(richiesta.errore, HTTPException), (azione, richiesta.errore)
    assert mondo.uno("SELECT count(*) FROM wine_labels WHERE title_override='Retro export'") == (risposta.status_code == 303)
    assert mondo.db.execute(
        """SELECT lc.id FROM label_collaborators lc JOIN wine_labels wl ON wl.id=lc.wine_label_id
           LEFT JOIN studio_clients sc ON sc.studio_user_id=lc.collaborator_user_id AND sc.winery_id=wl.winery_id
           WHERE lc.active AND (sc.id IS NULL OR NOT sc.can_view OR (lc.can_edit AND NOT sc.can_edit) OR lc.can_publish)""").fetchall() == []
