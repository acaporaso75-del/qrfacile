"""Controllo indipendente dell'ordine dei blocchi della nuova etichetta (PostgreSQL, più connessioni)."""
import random
import threading
import time
from collections import Counter

import psycopg
import pytest
from fastapi import HTTPException
from psycopg.rows import dict_row
from test_g4_accesso_vino_nuovo import assegnazioni, mondo  # noqa: F401 - mondo e' una fixture condivisa
from test_g5_admin_cantina import conta
from test_g7_permessi_creazione import Richiesta, altra, ferma  # noqa: F401 - altra e' una fixture condivisa
from test_g8_blocchi import Invito
from test_g8_blocchi import test_label_acceptance_and_revocation_all_finish as tre_insieme

from qrfacile_app import auth_core, premium_ui
from qrfacile_app.db import pg
from qrfacile_app.services import collaboration_management as servizio
from qrfacile_app.services import invitations

pytestmark = pytest.mark.integration


def blocca(cur, invito):
    invitations.lock_wine_for_new_label(cur, wine_id=invito.vino["id"], winery_id=invito.mondo.mia["id"])


def test_every_row_stays_locked_until_the_commit(mondo, altra):  # noqa: F811
    invito = Invito(mondo)
    righe = {"invites": invito.fatto["id"], "qr_wines": invito.vino["id"], "studio_clients": invito.legame}
    with pg() as conn, conn.cursor(row_factory=dict_row) as cur:
        blocca(cur, invito)
        for tabella, numero in righe.items():
            with pytest.raises(psycopg.errors.LockNotAvailable):
                altra.execute(f"SELECT 1 FROM {tabella} WHERE id=%s FOR UPDATE NOWAIT", (numero,))
            altra.rollback()
        conn.commit()
    for tabella, numero in righe.items():
        altra.execute(f"SELECT 1 FROM {tabella} WHERE id=%s FOR UPDATE NOWAIT", (numero,))


def test_two_acceptances_in_a_row_and_the_label(mondo, monkeypatch, capsys):  # noqa: F811
    """La creazione ricomincia più volte, finisce, e la nuova etichetta spetta a entrambi."""
    primo = Invito(mondo, accettato=False)
    altro = mondo.persona("studio")
    mondo.db.execute("UPDATE users SET email_verified=1")
    secondo = invitations.create_invitation(
        invite_type="wine", inviter=primo.titolare, recipient_email=altro["email"], winery_id=mondo.mia["id"],
        wine_id=primo.vino["id"], permissions={"can_view": True, "can_edit": True})
    annota, richieste, letture = invitations._audit, [], []
    leggi = invitations._wine_invitations

    def in_attesa(quante):
        limite = time.monotonic() + 20
        while mondo.uno("SELECT count(*) FROM pg_stat_activity WHERE datname=current_database() "
                        "AND cardinality(pg_blocking_pids(pid))>0") < quante:
            assert time.monotonic() < limite
            time.sleep(0.02)

    def durante(cur, azione, *altri):
        annota(cur, azione, *altri)
        if azione == "invitation_accepted" and not richieste:
            richieste.append(Richiesta(primo.crea))
            in_attesa(1)
            richieste.append(Richiesta(lambda: invitations.decide_invitation(raw=secondo["raw_token"], user=altro, decision="accept")))
            in_attesa(2)

    monkeypatch.setattr(invitations, "_audit", durante)
    monkeypatch.setattr(invitations, "_wine_invitations", lambda *v: letture.append(leggi(*v)) or letture[-1])
    primo.accetta()
    assert richieste[0].fine().status_code == 303
    assert richieste[1].fine()["status"] == "accepted"
    with capsys.disabled():
        print("\nLETTURE", letture)
    assert len(letture) <= 4
    attesi = sorted([(primo.studio["id"], True, True, False), (altro["id"], True, True, False)] * 2)
    assert sorted(assegnazioni(mondo, primo.vino)) == attesi


def _senza_ripresa(cur, *, wine_id, winery_id, person_id=0):
    noti = invitations._wine_invitations(cur, wine_id)
    cur.execute("SELECT id FROM invites WHERE id=ANY(%s) ORDER BY id FOR SHARE", (sorted(noti),))
    cur.execute("SELECT id FROM qr_wines WHERE id=%s FOR UPDATE", (wine_id,))
    cur.execute("""SELECT studio_user_id FROM studio_clients WHERE winery_id=%s AND (studio_user_id=%s OR studio_user_id IN (
                   SELECT user_id FROM invitation_grants WHERE scope_type='wine' AND scope_id=%s AND active))
                   ORDER BY studio_user_id FOR SHARE""", (winery_id, person_id, wine_id))


@pytest.mark.parametrize("scelto", [True, False])
@pytest.mark.parametrize("variante", ["nessun-invito-bloccato", "nessuna-ripresa"])
def test_the_three_requests_test_notices_a_missing_step(mondo, monkeypatch, scelto, variante):  # noqa: F811
    if variante == "nessun-invito-bloccato":
        monkeypatch.setattr(invitations, "_wine_invitations", lambda *v: set())
    else:
        monkeypatch.setattr(premium_ui, "lock_wine_for_new_label", _senza_ripresa)
    with pytest.raises(BaseException) as errore:
        tre_insieme(mondo, monkeypatch, scelto)
    assert "deadlock" in str(errore.value).lower()


@pytest.mark.parametrize("variante", ["ora", "prima"])
def test_label_and_approval_of_the_same_wine(mondo, altra, monkeypatch, variante):  # noqa: F811
    """Stessa istruzione di shield/wine.py approve(): QR, vino e cantina insieme."""
    if variante == "prima":
        monkeypatch.setattr(premium_ui, "lock_wine_for_new_label", lambda cur, *, wine_id, **altri: cur.execute(
            "SELECT id FROM qr_wines WHERE id=%s FOR UPDATE", (wine_id,)))
    vino, titolare = mondo.vino(mondo.mia), mondo.mia["titolare"]
    originale, richieste = premium_ui._lock_label_creation, []

    def con_incontro(*valori):
        originale(*valori)
        richieste.append(Richiesta(lambda: altra.execute(
            """SELECT q.id FROM qr_items q JOIN qr_wines v ON v.qr_item_id=q.id JOIN wineries w ON w.id=v.winery_id
               WHERE q.id=%s AND v.id=%s FOR UPDATE OF q,v,w""", (vino["qr"], vino["id"])).fetchone()))
        ferma(mondo, richieste[0])

    monkeypatch.setattr(premium_ui, "_lock_label_creation", con_incontro)
    risposta = mondo.invia(titolare, "/app/new-label/create", wine_id=vino["id"], studio_work_mode="self")
    altra_risposta = richieste[0].fine()
    assert risposta.status_code == 303 and altra_risposta


def test_everything_together(mondo, monkeypatch, capsys):  # noqa: F811
    """Operazioni vere, a caso, da più persone sugli stessi due vini: nessuna deve bloccarsi con un'altra."""
    titolare, cantina = mondo.mia["titolare"], mondo.mia["id"]
    studi = [mondo.persona("studio") for _ in range(3)]
    mondo.db.execute("UPDATE users SET email_verified=1")
    for studio in studi:
        mondo.collega(studio, mondo.mia)
    vini = [mondo.vino(mondo.mia) for _ in range(2)]
    prime = [mondo.etichetta(vino) for vino in vini]
    chi = threading.local()
    monkeypatch.setattr(auth_core, "get_current_user", lambda request: persone[int(request.headers["x-prova"])])
    persone = {p["id"]: dict(p) for p in (titolare, *studi)}
    esiti, fine, penna = Counter(), time.monotonic() + 35, threading.Lock()

    def segna(*voce):
        with penna:
            esiti[voce] += 1

    def righe(query, valori=()):
        return [next(iter(r.values())) for r in chi.db.execute(query, valori).fetchall()]

    def invia(persona, indirizzo, **campi):
        return mondo.client.post(indirizzo, data=campi, headers={"origin": "http://testserver", "x-prova": str(persona["id"])}).status_code

    def nuova(caso):
        vino, studio = caso.choice(vini), caso.choice(studi)
        modo = caso.choice(["cantina", "scelto", "studio"])
        if modo == "studio":
            return invia(studio, "/app/new-label/create", wine_id=vino["id"])
        extra = {"assigned_studio_user_id": studio["id"], "studio_work_mode": "connected"} if modo == "scelto" else {"studio_work_mode": "self"}
        return invia(titolare, "/app/new-label/create", wine_id=vino["id"], **extra)

    def accetta(fatto, persona):
        try:
            return invitations.decide_invitation(raw=fatto["raw_token"], user=persona, decision="accept")["status"]
        finally:  # il limite orario non deve fermare la prova
            chi.db.execute("UPDATE invites SET created_at=now()-interval '2 hours' WHERE id=%s", (fatto["id"],))

    def invita(caso):
        studio, tipo = caso.choice(studi), caso.choice(["wine", "wine", "label", "studio", "collaborator", "winery"])
        permessi = {"can_view": True, "can_edit": caso.random() < .7, "can_create": tipo in ("studio", "winery")}
        n = caso.randrange(2)
        if tipo == "winery":
            fatto = invitations.create_invitation(invite_type=tipo, inviter=studio, recipient_email=titolare["email"], winery_id=None, permissions=permessi)
            return accetta(fatto, titolare)
        fatto = invitations.create_invitation(
            invite_type=tipo, inviter=titolare, recipient_email=studio["email"], winery_id=cantina, permissions=permessi,
            wine_id=vini[n]["id"] if tipo == "wine" else None, label_id=prime[n] if tipo == "label" else None)
        return accetta(fatto, studio)

    def revoca(caso):
        scelte = righe("SELECT id FROM invites WHERE status='accepted' AND inviter_user_id=%s", (titolare["id"],))
        return invitations.revoke_invitation_access(invite_id=caso.choice(scelte), actor=titolare) and "ok" if scelte else "vuoto"

    def legame(caso):
        scelte = righe("SELECT id FROM studio_clients WHERE winery_id=%s", (cantina,))
        if not scelte:
            return "vuoto"
        if caso.random() < .3:
            servizio.revoke_studio_connection(actor=titolare, studio_client_id=caso.choice(scelte))
            return "scollegato"
        servizio.update_studio_connection_profile(actor=titolare, studio_client_id=caso.choice(scelte), profile=caso.choice(["view", "graphic", "full"]))
        return "profilo"

    def affida(caso):
        studio, n = caso.choice(studi), caso.randrange(2)
        if caso.random() < .5:
            valore = caso.choice(["self", f"studio:{studio['id']}"])
            return invia(titolare, f"/app/wine/{vini[n]['id']}/management/set", management_value=valore)
        if caso.random() < .3:
            servizio.clear_label_collaboration(actor=titolare, label_id=prime[n])
        else:
            servizio.assign_studio_to_label(actor=titolare, label_id=prime[n], studio_user_id=studio["id"])
        return "ok"

    def lavora(seme):
        caso = random.Random(seme)
        with psycopg.connect(mondo.db.info.dsn, password=mondo.db.info.password, autocommit=True, row_factory=dict_row) as chi.db:
            while time.monotonic() < fine:
                azione = caso.choices([nuova, invita, revoca, legame, affida], [4, 4, 2, 2, 3])[0]
                try:
                    segna(azione.__name__, str(azione(caso)))
                except HTTPException as errore:
                    segna(azione.__name__, f"http {errore.status_code}")
                except Exception as errore:  # noqa: BLE001 - contato e mostrato sotto
                    segna(azione.__name__, f"ERRORE {type(errore).__name__}: {str(errore)[:600]}")

    lavoratori = [threading.Thread(target=lavora, args=(n,), daemon=True) for n in range(10)]
    for lavoratore in lavoratori:
        lavoratore.start()
    for lavoratore in lavoratori:
        lavoratore.join(90)
        assert not lavoratore.is_alive(), "una richiesta non finisce"
    riepilogo = "\n".join(f"{n:5} {k[0]:8} {k[1]}" for k, n in sorted(esiti.items()))
    with capsys.disabled():
        print("\nESITI\n" + riepilogo)
    fuori = mondo.db.execute("""
        SELECT lc.id, lc.can_edit, sc.can_edit AS limite FROM label_collaborators lc JOIN wine_labels wl ON wl.id=lc.wine_label_id
        LEFT JOIN studio_clients sc ON sc.studio_user_id=lc.collaborator_user_id AND sc.winery_id=wl.winery_id
        WHERE lc.active AND (sc.id IS NULL OR (lc.can_edit AND NOT sc.can_edit))""").fetchall()
    assert fuori == []
    assert esiti["nuova", "303"] > 20 and conta(mondo, "wine_labels") == 2 + esiti["nuova", "303"], riepilogo
    # Nessuno stallo e nessun errore, in nessuna operazione. Unica eccezione, che non è uno stallo e non salva nulla:
    # tutto il lotto torna alla cantina (wine_hub_ui.py) mentre uno studio accetta un'etichetta, e la pagina si ferma.
    noto = "ERRORE RuntimeError: Verifica persistenza gestione diretta del lotto fallita"
    assert not [k for k in esiti if "ERRORE" in k[1] and k != ("affida", noto)], riepilogo
