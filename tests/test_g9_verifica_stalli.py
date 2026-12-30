"""Controllo indipendente dell'ordine unico dei blocchi: percorsi e operazioni che le altre prove non toccano (PostgreSQL)."""
import random
import threading
import time
from collections import Counter

import psycopg
import pytest
from fastapi import HTTPException
from psycopg.rows import dict_row
from test_g4_accesso_vino_nuovo import RADICE, mondo  # noqa: F401 - mondo e' una fixture condivisa
from test_g5_admin_cantina import conta
from test_g7_permessi_creazione import Richiesta, ferma
from test_g8_blocchi import Invito

from qrfacile_app import auth_core, publish_routes
from qrfacile_app.db import pg
from qrfacile_app.services import collaboration_management as servizio
from qrfacile_app.services import invitations, wine_ingredients
from qrfacile_app.shield import wine as shield

pytestmark = pytest.mark.integration
PERMESSI = {"can_view": True, "can_edit": True}


def test_a_restarted_creation_writes_everything_once(mondo, monkeypatch):  # noqa: F811
    """L'invito viene accettato mentre l'etichetta aspetta: la creazione riparte, ma scrive una volta sola."""
    invito = Invito(mondo, accettato=False)
    annota, leggi, richieste, letture = invitations._audit, invitations._wine_invitations, [], []

    def durante(cur, azione, *altri):
        annota(cur, azione, *altri)
        if azione == "invitation_accepted":
            richieste.append(Richiesta(invito.crea))
            ferma(mondo, richieste[0])

    monkeypatch.setattr(invitations, "_audit", durante)
    monkeypatch.setattr(invitations, "_wine_invitations", lambda *v: letture.append(leggi(*v)) or letture[-1])
    invito.accetta()
    assert richieste[0].fine().status_code == 303
    assert len(letture) == 3, "la creazione non e' ripartita: la prova non vale"
    assert conta(mondo, "wine_labels") == 2 and conta(mondo, "label_collaborators") == 2
    assert mondo.uno("SELECT count(*) FROM invitation_grants WHERE scope_type='label'") == 2
    assert mondo.uno("SELECT count(*) FROM invitation_grants WHERE scope_type='wine'") == 1


def test_two_resends_together_make_one_new_invitation(mondo, monkeypatch):  # noqa: F811
    invito = Invito(mondo, accettato=False)
    crea, richieste = invitations._create, []

    def rimanda():
        return invitations.revoke_or_resend(invite_id=invito.fatto["id"], actor=invito.titolare, resend=True)

    def con_incontro(*valori, **altri):
        if not richieste:
            richieste.append(Richiesta(rimanda))
            ferma(mondo, richieste[0])
        return crea(*valori, **altri)

    monkeypatch.setattr(invitations, "_create", con_incontro)
    assert rimanda()["status"] == "pending"
    richieste[0].join(30)
    assert isinstance(richieste[0].errore, HTTPException) and richieste[0].errore.status_code == 409
    assert conta(mondo, "invites") == 2 and mondo.uno("SELECT count(*) FROM invites WHERE status='pending'") == 1


@pytest.mark.parametrize("cantina_prima", [True, False], ids=["ora", "come-prima"])
def test_the_studio_revokes_while_its_invitation_is_being_accepted(mondo, monkeypatch, cantina_prima):  # noqa: F811
    """Tre richieste sugli stessi accessi: ognuna deve finire e nessun accesso deve restare."""
    if not cantina_prima:  # senza il blocco della cantina aggiunto in questo giro
        monkeypatch.setattr(invitations, "_lock_own_winery", lambda *valori, **altri: None)
    titolare, studio, vino = mondo.mia["titolare"], mondo.persona("studio"), mondo.vino(mondo.mia)
    mondo.db.execute("UPDATE users SET email_verified=1")
    mondo.etichetta(vino)
    dallo_studio = invitations.create_invitation(
        invite_type="winery", inviter=studio, recipient_email=titolare["email"], winery_id=None, permissions=PERMESSI)
    attesa = invitations.create_invitation(
        invite_type="wine", inviter=titolare, recipient_email=studio["email"], winery_id=mondo.mia["id"], wine_id=vino["id"],
        permissions=PERMESSI)
    annota, chiudi, richieste = invitations._audit, invitations.close_studio_invitations, {}

    def durante_la_risposta(cur, azione, *altri):
        annota(cur, azione, *altri)
        if azione == "invitation_accepted" and "revoca" not in richieste:
            richieste["revoca"] = Richiesta(lambda: invitations.revoke_invitation_access(invite_id=dallo_studio["id"], actor=studio))
            ferma(mondo, richieste["revoca"])

    def durante_la_chiusura(*valori, **altri):
        richieste["seconda"] = Richiesta(lambda: invitations.decide_invitation_by_id(
            invite_id=attesa["id"], user=studio, decision="accept"))
        ferma(mondo, richieste["seconda"])
        return chiudi(*valori, **altri)

    monkeypatch.setattr(invitations, "_audit", durante_la_risposta)
    monkeypatch.setattr(invitations, "close_studio_invitations", durante_la_chiusura)
    assert invitations.decide_invitation_by_id(invite_id=dallo_studio["id"], user=titolare, decision="accept")["status"] == "accepted"
    assert richieste["revoca"].fine()
    richieste["seconda"].join(30)
    assert isinstance(richieste["seconda"].errore, HTTPException), richieste["seconda"].errore
    assert conta(mondo, "studio_clients") == 0
    assert mondo.uno("SELECT count(*) FROM label_collaborators WHERE active") == 0


@pytest.mark.parametrize("cantina_prima", [True, False], ids=["ora", "come-prima"])
@pytest.mark.parametrize("reinviato", [False, True], ids=["primo-invito", "reinviato"])
def test_an_acceptance_and_the_disconnection_of_another_studio_both_finish(mondo, monkeypatch, reinviato, cantina_prima):  # noqa: F811
    invito, altro = Invito(mondo, accettato=False), mondo.persona("studio")
    legame, numero = mondo.collega(altro, mondo.mia), invito.fatto["id"]
    if reinviato:
        numero = invitations.revoke_or_resend(invite_id=numero, actor=invito.titolare, resend=True)["id"]
    if not cantina_prima:
        monkeypatch.setattr(servizio, "lock_winery_invitations", lambda cur, *, winery_id, studio_id: invitations._lock_invites(
            cur, "winery_id=%s OR (winery_id IS NULL AND inviter_user_id=%s)", (winery_id, studio_id)))
    ricorda, richieste = invitations._remember_link, []

    def con_incontro(cur, **valori):
        ricorda(cur, **valori)
        richieste.append(Richiesta(lambda: servizio.revoke_studio_connection(actor=invito.titolare, studio_client_id=legame)))
        ferma(mondo, richieste[0])

    monkeypatch.setattr(invitations, "_remember_link", con_incontro)
    assert invitations.decide_invitation_by_id(invite_id=numero, user=invito.studio, decision="accept")["status"] == "accepted"
    assert richieste[0].fine()
    assert mondo.uno("SELECT count(*) FROM studio_clients WHERE studio_user_id=%s", (altro["id"],)) == 0


def catena(invito, volte):
    """L'invito reinviato piu' volte: numeri dal primo all'ultimo."""
    numeri = [invito.fatto["id"]]
    for _ in range(volte):
        invito.mondo.db.execute("UPDATE invites SET last_sent_at=NULL")
        numeri.append(invitations.revoke_or_resend(invite_id=numeri[-1], actor=invito.titolare, resend=True)["id"])
    return numeri


@pytest.mark.parametrize("precedente", ["annullato", "cancellato"])
def test_a_chain_of_resends_and_a_disconnection_both_finish(mondo, monkeypatch, precedente):  # noqa: F811
    invito, altro = Invito(mondo, accettato=False), mondo.persona("studio")
    legame, numeri = mondo.collega(altro, mondo.mia), catena(invito, 3)
    if precedente == "cancellato":
        mondo.db.execute("DELETE FROM invites WHERE id=%s", (numeri[-2],))
    ricorda, richieste = invitations._remember_link, []

    def con_incontro(cur, **valori):
        ricorda(cur, **valori)
        richieste.append(Richiesta(lambda: servizio.revoke_studio_connection(actor=invito.titolare, studio_client_id=legame)))
        ferma(mondo, richieste[0])

    monkeypatch.setattr(invitations, "_remember_link", con_incontro)
    assert invitations.decide_invitation_by_id(invite_id=numeri[-1], user=invito.studio, decision="accept")["status"] == "accepted"
    assert richieste[0].fine()
    assert mondo.uno("SELECT count(*) FROM studio_clients WHERE studio_user_id=%s", (altro["id"],)) == 0
    with pytest.raises(HTTPException) as errore:  # un invito gia' sostituito resta senza valore
        invitations.decide_invitation_by_id(invite_id=numeri[0], user=invito.studio, decision="accept")
    assert errore.value.status_code == 409


def test_the_replaced_invitation_disappears_during_the_acceptance(mondo, local_test_database_url):  # noqa: F811
    invito = Invito(mondo, accettato=False)
    numeri = catena(invito, 2)
    with psycopg.connect(local_test_database_url) as conn:
        conn.execute("DELETE FROM invites WHERE id=%s", (numeri[1],))
        richiesta = Richiesta(lambda: invitations.decide_invitation_by_id(invite_id=numeri[2], user=invito.studio, decision="accept"))
        ferma(mondo, richiesta)
        assert richiesta.is_alive()
        conn.commit()
    assert richiesta.fine()["status"] == "accepted"
    assert conta(mondo, "label_collaborators") == 1 and conta(mondo, "invitation_grants") == 2


def test_the_revocation_restarts_once_before_writing(mondo, monkeypatch):  # noqa: F811
    """La cantina si scopre aspettando: una sola ripartenza, una sola scrittura, e solo per chi ha invitato."""
    titolare, studio, estraneo = mondo.mia["titolare"], mondo.persona("studio"), mondo.persona("studio")
    mondo.db.execute("UPDATE users SET email_verified=1")
    fatto = invitations.create_invitation(
        invite_type="winery", inviter=studio, recipient_email=titolare["email"], winery_id=None, permissions=PERMESSI)
    annota, blocca, richieste, blocchi = invitations._audit, invitations.lock_winery_invitations, [], []

    def durante(cur, azione, *altri):
        annota(cur, azione, *altri)
        if azione == "invitation_accepted":
            for persona in (studio, estraneo):
                richieste.append(Richiesta(lambda chi=persona: invitations.revoke_invitation_access(invite_id=fatto["id"], actor=chi)))
            richieste[1].join(30)
            ferma(mondo, richieste[0])

    def conta_blocchi(cur, **valori):
        blocchi.append((valori, cur.execute("SELECT count(*) AS n FROM invitation_grants WHERE NOT active").fetchone()["n"]))
        return blocca(cur, **valori)

    monkeypatch.setattr(invitations, "_audit", durante)
    monkeypatch.setattr(invitations, "lock_winery_invitations", conta_blocchi)
    invitations.decide_invitation_by_id(invite_id=fatto["id"], user=titolare, decision="accept")
    assert richieste[0].fine()["grants_revoked"] == 1
    assert isinstance(richieste[1].errore, HTTPException) and richieste[1].errore.status_code == 404
    assert blocchi == [({"winery_id": mondo.mia["id"], "studio_id": studio["id"]}, 0)]
    assert conta(mondo, "studio_clients") == 0 and conta(mondo, "invitation_grants") == 1
    assert mondo.uno("SELECT count(*) FROM audit_log WHERE action='invitation_access_revoked'") == 1


def test_the_other_operations_together(mondo, monkeypatch, capsys):  # noqa: F811
    """Come la prova a piu' persone, con cio' che manca li': approvazione, pubblicazione, reinvio, rifiuto, annullamento,
    revoca dello studio, impostazioni della cantina, piano consigliato, ingredienti, etichetta con invito."""
    mondo.db.execute((RADICE / "sql/2026_shield_v1.sql").read_text(encoding="utf-8"))
    monkeypatch.setenv("SHIELD_WINE_KEY", "k" * 40)
    titolare, cantina = mondo.mia["titolare"], mondo.mia["id"]
    studi = [mondo.persona("studio") for _ in range(3)]
    mondo.db.execute("UPDATE users SET email_verified=1")
    for studio in studi:
        mondo.collega(studio, mondo.mia)
    vini = [mondo.vino(mondo.mia) for _ in range(2)]
    prime = [mondo.etichetta(vino) for vino in vini]
    mondo.db.execute("UPDATE qr_items SET status='attiva'")
    persone = {p["id"]: dict(p) for p in (titolare, *studi)}
    monkeypatch.setattr(auth_core, "get_current_user", lambda request: persone[int(request.headers["x-prova"])])

    def candidato(db, slug, actor):
        db.execute("SELECT 1 FROM qr_items").fetchall()
        vino = next(v for v in vini if v["slug"] == slug)
        return {"identity": [str(v) for v in (titolare["id"], cantina, vino["qr"], vino["id"], slug, None, "L1")],
                "pages": {"it": "prova"}}, "impronta"

    monkeypatch.setattr(shield, "candidate", candidato)
    chi, esiti, penna, fine = threading.local(), Counter(), threading.Lock(), time.monotonic() + 15

    def scelta(caso, query, valori=()):
        righe = chi.db.execute(query, valori).fetchall()
        return next(iter(caso.choice(righe).values())) if righe else None

    def invecchia():  # il limite orario non deve fermare la prova
        chi.db.execute("UPDATE invites SET created_at=now()-interval '2 hours',last_sent_at=NULL WHERE id IN ("
                       "SELECT id FROM invites WHERE created_at>now()-interval '1 hour' ORDER BY id FOR UPDATE SKIP LOCKED)")

    def nuova(caso):
        modo, studio = caso.choice(["self", "connected", "invite", "studio"]), caso.choice(studi)
        campi = {"wine_id": caso.choice(vini)["id"], "creation_key": f"{caso.getrandbits(128):032x}"}
        if modo != "studio":
            campi["studio_work_mode"] = modo
        if modo == "connected":
            campi["assigned_studio_user_id"] = studio["id"]
        if modo == "invite":
            campi["invite_studio_email"] = studio["email"]
        return mondo.client.post("/app/new-label/create", data=campi, headers={
            "origin": "http://testserver", "x-prova": str((studio if modo == "studio" else titolare)["id"])}).status_code

    def invita(caso):
        invecchia()
        studio, n = caso.choice(studi), caso.randrange(2)
        tipo = caso.choice(["wine", "label", "studio", "collaborator", "winery"])
        if tipo == "winery":
            invitations.create_invitation(invite_type=tipo, inviter=studio, recipient_email=titolare["email"], winery_id=None, permissions=PERMESSI)
        else:
            invitations.create_invitation(
                invite_type=tipo, inviter=titolare, recipient_email=studio["email"], winery_id=cantina, permissions=PERMESSI,
                wine_id=vini[n]["id"] if tipo == "wine" else None, label_id=prime[n] if tipo == "label" else None)
        return tipo

    def rispondi(caso):
        numero = scelta(caso, "SELECT id FROM invites WHERE status='pending'")
        if not numero:
            return "vuoto"
        email = chi.db.execute("SELECT invitee_email FROM invites WHERE id=%s", (numero,)).fetchone()["invitee_email"]
        persona = next(p for p in persone.values() if p["email"] == email)
        return invitations.decide_invitation_by_id(
            invite_id=numero, user=persona, decision=caso.choice(["accept", "accept", "accept", "reject"]))["status"]

    def attesa(caso):
        invecchia()
        numero = scelta(caso, "SELECT id FROM invites WHERE status='pending'")
        if not numero:
            return "vuoto"
        mittente = chi.db.execute("SELECT inviter_user_id AS n FROM invites WHERE id=%s", (numero,)).fetchone()["n"]
        reinvia = caso.random() < .7
        invitations.revoke_or_resend(invite_id=numero, actor=persone[mittente], resend=reinvia)
        return "reinviato" if reinvia else "annullato"

    def revoca(caso):
        numero = scelta(caso, """SELECT i.id FROM invites i WHERE status='accepted' AND EXISTS (
                                   SELECT 1 FROM invitation_grants g WHERE g.invitation_id=i.id AND g.active)""")
        if not numero:
            return "vuoto"
        mittente = chi.db.execute("SELECT inviter_user_id AS n FROM invites WHERE id=%s", (numero,)).fetchone()["n"]
        invitations.revoke_invitation_access(invite_id=numero, actor=persone[mittente])
        return "ok"

    def legame(caso):
        numero = scelta(caso, "SELECT id FROM studio_clients")
        if not numero:
            return "vuoto"
        if caso.random() < .3:
            servizio.revoke_studio_connection(actor=titolare, studio_client_id=numero)
            return "scollegato"
        servizio.update_studio_connection_profile(actor=titolare, studio_client_id=numero, profile=caso.choice(["view", "graphic", "full"]))
        return "profilo"

    def singola(caso):
        etichetta = scelta(caso, "SELECT id FROM wine_labels")
        if caso.random() < .3:
            servizio.clear_label_collaboration(actor=titolare, label_id=etichetta)
            return "ritirata"
        servizio.assign_studio_to_label(actor=titolare, label_id=etichetta, studio_user_id=caso.choice(studi)["id"])
        return "affidata"

    def lotto(caso):
        valore = caso.choice(["self", f"studio:{caso.choice(studi)['id']}"])
        risposta = mondo.client.post(
            f"/app/wine/{caso.choice(vini)['id']}/management/set", data={"management_value": valore},
            headers={"origin": "http://testserver", "x-prova": str(titolare["id"])})
        return f"{risposta.status_code} {'err' if 'err=' in risposta.headers.get('location', '') else 'msg'}"

    def approva(caso):
        try:
            with pg() as db:
                db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
                # Autori diversi: lo stesso autore scriverebbe ogni volta lo stesso evento del registro Shield.
                shield.approve(db, caso.choice(vini)["slug"], caso.getrandbits(40), "impronta")
        except HTTPException as errore:
            assert errore.status_code == 409
            return 409
        return "ok"

    def pubblica(caso):
        vino, acceso = caso.choice(vini), caso.random() < .8
        with pg() as conn, conn.cursor(row_factory=dict_row) as cur:
            publish_routes._set_qr_status(cur, vino["qr"], "attiva" if acceso else "bozza")
            publish_routes._set_labels_public(cur, vino["id"], acceso)
            conn.commit()
        return acceso

    def contorno(caso):
        with pg() as conn, conn.cursor(row_factory=dict_row) as cur:
            quale = caso.choice(["cantina", "consiglio", "ingredienti"])
            if quale == "cantina":
                cur.execute("UPDATE wineries SET name=name WHERE id=%s", (cantina,))
            elif quale == "consiglio":
                cur.execute("UPDATE studio_clients SET recommended_pack=NULL WHERE studio_user_id=%s AND winery_id=%s",
                            (caso.choice(studi)["id"], cantina))
            else:
                wine_ingredients.lock_wine(cur, caso.choice(vini)["id"])
            conn.commit()
        return quale

    azioni = {nuova: 5, invita: 4, rispondi: 5, attesa: 2, revoca: 2, legame: 2, singola: 3, lotto: 4, approva: 3, pubblica: 2, contorno: 2}

    def lavora(seme):
        caso = random.Random(seme)
        with psycopg.connect(mondo.db.info.dsn, password=mondo.db.info.password, autocommit=True, row_factory=dict_row) as chi.db:
            while time.monotonic() < fine:
                azione = caso.choices(list(azioni), list(azioni.values()))[0]
                try:
                    voce = str(azione(caso))
                except HTTPException as errore:
                    voce = f"http {errore.status_code}"
                except Exception as errore:  # noqa: BLE001 - contato e mostrato sotto
                    voce = f"ERRORE {type(errore).__name__}: {str(errore)[:500]}"
                with penna:
                    esiti[azione.__name__, voce] += 1

    lavoratori = [threading.Thread(target=lavora, args=(100 + n,), daemon=True) for n in range(10)]
    for lavoratore in lavoratori:
        lavoratore.start()
    for lavoratore in lavoratori:
        lavoratore.join(90)
        assert not lavoratore.is_alive(), "una richiesta non finisce"
    riepilogo = "\n".join(f"{n:5} {k[0]:9} {k[1]}" for k, n in sorted(esiti.items()))
    with capsys.disabled():
        print("\nESITI-VERIFICA\n" + riepilogo)
    assert conta(mondo, "wine_labels") == 2 + esiti["nuova", "303"] and esiti["nuova", "303"] > 20, riepilogo
    assert conta(mondo, "shield_wine_labels") == esiti["approva", "ok"] > 0, riepilogo
    # Nessun permesso oltre il collegamento, nessun accesso senza collegamento, nessuna concessione doppia.
    assert mondo.db.execute("""
        SELECT lc.id FROM label_collaborators lc JOIN wine_labels wl ON wl.id=lc.wine_label_id
        LEFT JOIN studio_clients sc ON sc.studio_user_id=lc.collaborator_user_id AND sc.winery_id=wl.winery_id
        WHERE lc.active AND (sc.id IS NULL OR NOT sc.can_view OR (lc.can_edit AND NOT sc.can_edit) OR lc.can_publish)""").fetchall() == []
    assert mondo.db.execute("""
        SELECT g.id FROM invitation_grants g JOIN invites i ON i.id=g.invitation_id
        WHERE g.active AND NOT EXISTS (SELECT 1 FROM studio_clients sc WHERE sc.winery_id=i.winery_id AND sc.studio_user_id=
              CASE WHEN i.invite_type='winery' THEN i.inviter_user_id ELSE i.accepted_by_user_id END)""").fetchall() == []
    assert mondo.db.execute("""SELECT invitation_id FROM invitation_grants
                               GROUP BY invitation_id,user_id,scope_type,scope_id HAVING count(*)>1""").fetchall() == []
    assert not [k for k in esiti if "ERRORE" in k[1]], riepilogo
