"""Invito da collaboratore interno e risposta ripetuta: accettazione, revoca, diritti dati a mano, doppio clic."""
from __future__ import annotations

import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient
from test_audit_invitations_database import (  # noqa: F401 - db e' una fixture
    OWNER, STUDIO, accepted, active_labels, close_from, db, link_rows, meet, migrate, revoke, run_together,
)

from qrfacile_app import invitations_ui
from qrfacile_app.csrf_core import csrf_token_for_request
from qrfacile_app.services import invitations

pytestmark = pytest.mark.integration
INTERNO = {"id": 4, "role": "studio", "email": "interno@example.invalid"}
VEDE, MODIFICA, TUTTO = (True, False, False), (True, True, False), (True, True, True)
CHIAVI = ("can_view", "can_edit", "can_create")


@pytest.fixture()
def pronto(db):  # noqa: F811
    migrate(db)
    db.execute("INSERT INTO users VALUES (4,'interno@example.invalid','collaborator',1)")
    return db


def invita(permessi=VEDE, persona=INTERNO, tipo="collaborator"):
    return invitations.create_invitation(invite_type=tipo, inviter=OWNER, recipient_email=persona["email"],
                                         winery_id=100, permissions=dict(zip(CHIAVI, permessi)))


def rispondi(invito, persona=INTERNO, risposta="accept"):
    return invitations.decide_invitation(raw=invito["raw_token"], user=persona, decision=risposta)


def accetta(permessi=VEDE, persona=INTERNO, tipo="collaborator"):
    invito = invita(permessi, persona, tipo)
    rispondi(invito, persona)
    return invito["id"]


def a_mano(db, permessi, persona=INTERNO):  # noqa: F811
    db.execute("INSERT INTO studio_clients(studio_user_id,winery_id,can_view,can_edit,can_create,created_at) VALUES (%s,100,%s,%s,%s,1)",
               (persona["id"], *permessi))


def diritti(db):  # noqa: F811
    righe = [riga[2:] for riga in link_rows(db)]
    assert len(righe) <= 1
    return righe[0] if righe else None


def concessioni_attive(db):  # noqa: F811
    return db.execute("SELECT count(*) n FROM invitation_grants WHERE active").fetchone()["n"]


@pytest.mark.parametrize("persona", [INTERNO, STUDIO], ids=["collaboratore", "registrato-come-studio"])
@pytest.mark.parametrize("permessi", [VEDE, MODIFICA, TUTTO])
def test_accettare_collega_con_i_soli_permessi_e_la_revoca_li_toglie(pronto, persona, permessi):
    invito = accetta(permessi, persona)
    assert link_rows(pronto) == [(persona["id"], 100, *permessi)]
    assert active_labels(pronto) == []  # nessun vino si apre da solo
    assert revoke(invito) == {"id": invito, "grants_revoked": 1}
    assert link_rows(pronto) == [] and concessioni_attive(pronto) == 0
    with pytest.raises(HTTPException) as errore:
        revoke(invito)
    assert errore.value.status_code == 409


@pytest.mark.parametrize("mano", [VEDE, MODIFICA, TUTTO])
@pytest.mark.parametrize("invitato", [VEDE, MODIFICA, TUTTO])
def test_la_revoca_rimette_i_diritti_dati_a_mano(pronto, mano, invitato):
    a_mano(pronto, mano)
    invito = accetta(invitato)
    assert diritti(pronto) == tuple(a or b for a, b in zip(mano, invitato))
    assert revoke(invito)["access_retained"] is True
    assert diritti(pronto) == mano


def test_un_permesso_aggiunto_a_mano_dopo_l_invito_resta(pronto):
    a_mano(pronto, VEDE)
    invito = accetta(MODIFICA)
    pronto.execute("UPDATE studio_clients SET can_create=true")
    revoke(invito)
    assert diritti(pronto) == (True, False, True)


def test_la_revoca_non_ridona_cio_che_la_cantina_aveva_tolto(pronto):
    a_mano(pronto, TUTTO)
    invito = accetta(TUTTO)
    pronto.execute("UPDATE studio_clients SET can_edit=false,can_create=false")
    revoke(invito)
    assert diritti(pronto) == VEDE


@pytest.mark.parametrize("prima_il_primo", [True, False])
@pytest.mark.parametrize("mano", [None, VEDE])
def test_due_inviti_si_rispettano(pronto, prima_il_primo, mano):
    if mano:
        a_mano(pronto, mano)
    primo, secondo = accetta(MODIFICA), accetta(TUTTO)
    ordine = [(primo, TUTTO), (secondo, mano)] if prima_il_primo else [(secondo, MODIFICA), (primo, mano)]
    for invito, atteso in ordine:
        revoke(invito)
        assert diritti(pronto) == atteso


@pytest.mark.parametrize("ordine", ["studio-prima", "collaboratore-prima"])
@pytest.mark.parametrize("revoca", ["studio", "collaborator"])
def test_invito_da_studio_e_da_collaboratore_alla_stessa_persona(pronto, ordine, revoca):
    tipi = ["studio", "collaborator"] if ordine == "studio-prima" else ["collaborator", "studio"]
    inviti = {tipo: accetta(MODIFICA, STUDIO, tipo) for tipo in tipi}
    assert revoke(inviti.pop(revoca))["access_retained"] is True
    assert diritti(pronto) == MODIFICA
    assert "access_retained" not in revoke(*inviti.values())
    assert diritti(pronto) is None


@pytest.mark.parametrize("primo", ["label", "collaborator"])
def test_nessun_collegamento_vuoto_dopo_invito_a_etichetta_e_da_collaboratore(pronto, primo):
    interno = accetta(VEDE, STUDIO) if primo == "collaborator" else None
    etichetta = accepted("label", label_id=10)
    interno = interno or accetta(VEDE, STUDIO)
    revoke(etichetta)
    assert active_labels(pronto) == [] and diritti(pronto) is not None
    revoke(interno)
    assert diritti(pronto) is None


@pytest.mark.parametrize("posto", ["invitations", "settings"])
def test_revoca_dal_centro_inviti_e_dalle_impostazioni_sono_uguali(pronto, posto):
    invito = accetta(MODIFICA, STUDIO)
    pronto.execute("""INSERT INTO label_collaborators(wine_label_id,collaborator_user_id,role,can_view,can_edit,can_media,
        can_export,can_publish,active,created_at) VALUES (10,2,'studio',true,true,true,true,false,true,now())""")
    in_attesa = invita(TUTTO, STUDIO)["id"]
    close_from(posto, pronto, invito)
    assert link_rows(pronto) == [] and active_labels(pronto) == [] and concessioni_attive(pronto) == 0
    assert pronto.execute("SELECT status FROM invites WHERE id=%s", (in_attesa,)).fetchone()["status"] == "revoked"
    # Un collegamento dato a mano piu' tardi non dipende dal vecchio invito.
    a_mano(pronto, MODIFICA, STUDIO)
    with pytest.raises(HTTPException) as errore:
        revoke(invito)
    assert errore.value.status_code == 409 and diritti(pronto) == MODIFICA


def test_un_vecchio_invito_senza_effetto_non_tocca_il_collegamento_di_oggi(pronto):
    vecchio = accetta(MODIFICA)
    pronto.execute("DELETE FROM studio_clients")
    pronto.execute("UPDATE invitation_grants SET permissions=permissions-'link_id'")
    a_mano(pronto, VEDE)
    revoke(vecchio)
    assert diritti(pronto) == VEDE


def test_invito_di_un_titolare_precedente_non_vale(pronto):
    invito = invita()
    pronto.execute("UPDATE wineries SET owner_user_id=3 WHERE id=100")
    with pytest.raises(HTTPException) as errore:
        rispondi(invito)
    assert errore.value.status_code == 409 and link_rows(pronto) == []
    assert invitations.get_invitation(invito["raw_token"])["status"] == "pending"


def test_ruoli_e_indirizzi_non_adatti_restano_fuori(pronto):
    invito = invita()
    with pytest.raises(HTTPException) as errore:
        rispondi(invito, STUDIO)
    assert errore.value.status_code == 403
    pronto.execute("UPDATE users SET role='winery' WHERE id=4")
    with pytest.raises(HTTPException) as errore:
        rispondi(invito)
    assert errore.value.status_code == 403 and link_rows(pronto) == []


# --- la stessa risposta due volte ------------------------------------------

def registrate(db, azione):  # noqa: F811
    return db.execute("SELECT count(*) n FROM audit_log WHERE action=%s", (azione,)).fetchone()["n"]


@pytest.mark.parametrize("tipo,persona", [("studio", STUDIO), ("collaborator", INTERNO)])
@pytest.mark.parametrize("risposta,altra,stato", [("accept", "reject", "accepted"), ("reject", "accept", "rejected")])
def test_stessa_risposta_vale_una_volta_e_quella_diversa_e_rifiutata(pronto, tipo, persona, risposta, altra, stato):
    invito = invita(MODIFICA, persona, tipo)
    assert rispondi(invito, persona, risposta)["status"] == stato
    prima = pronto.execute("SELECT * FROM invites").fetchall()
    assert rispondi(invito, persona, risposta)["status"] == stato
    with pytest.raises(HTTPException) as errore:
        rispondi(invito, persona, altra)
    assert errore.value.status_code == 409
    assert pronto.execute("SELECT * FROM invites").fetchall() == prima
    assert registrate(pronto, f"invitation_{stato}") == 1
    assert (len(link_rows(pronto)), concessioni_attive(pronto)) == ((1, 1) if risposta == "accept" else (0, 0))


@pytest.mark.parametrize("risposta,stato", [("accept", "accepted"), ("reject", "rejected")])
def test_ripetere_la_risposta_di_un_altro_e_rifiutato(pronto, risposta, stato):
    invito = invita()
    rispondi(invito, risposta=risposta)
    with pytest.raises(HTTPException) as errore:
        rispondi(invito, STUDIO, risposta)
    assert errore.value.status_code == 409


def test_accettare_di_nuovo_dopo_la_revoca_e_rifiutato(pronto):
    invito = invita()
    rispondi(invito)
    revoke(invito["id"])
    with pytest.raises(HTTPException) as errore:
        rispondi(invito)
    assert errore.value.status_code == 409 and link_rows(pronto) == []


@pytest.mark.parametrize("risposta,stato", [("accept", "accepted"), ("reject", "rejected")])
def test_due_risposte_uguali_insieme(pronto, monkeypatch, risposta, stato):
    invito, esiti = invita(), []
    meet(monkeypatch, *[(invitations, "validate_token")] * 2)
    run_together(*[lambda: esiti.append(rispondi(invito, risposta=risposta)["status"])] * 2)
    assert esiti == [stato, stato] and registrate(pronto, f"invitation_{stato}") == 1


def test_due_inviti_accettati_insieme(pronto):
    # L'invito nuovo annulla quello in attesa: qui servono entrambi.
    primo = invita(VEDE)
    pronto.execute("UPDATE invites SET invitee_email='altro' WHERE id=%s", (primo["id"],))
    secondo = invita(MODIFICA)
    pronto.execute("UPDATE invites SET invitee_email=%s", (INTERNO["email"],))
    run_together(lambda: rispondi(primo), lambda: rispondi(secondo))
    assert diritti(pronto) == MODIFICA and concessioni_attive(pronto) == 2
    revoke(secondo["id"])
    assert diritti(pronto) == VEDE
    revoke(primo["id"])
    assert diritti(pronto) is None


@pytest.fixture()
def pagina(pronto, monkeypatch):
    monkeypatch.setattr(invitations_ui, "require_any_role", lambda *a, **k: INTERNO)
    app = FastAPI()
    app.include_router(invitations_ui.router)
    gettone = csrf_token_for_request(Request({"type": "http", "headers": []}))
    with TestClient(app, follow_redirects=False) as client:
        client.headers.update({"x-csrf-token": gettone, "origin": "http://testserver"})
        yield client


@pytest.mark.parametrize("risposta,altra", [("accept", "reject"), ("reject", "accept")])
def test_doppio_invio_del_modulo(pagina, risposta, altra):
    ricordo = {"cookie": f"{invitations_ui.RESUME_COOKIE}={invitations_ui._resume_value(invita()['id'])}"}

    def invia(decisione):
        return pagina.post("/app/invite/decide", data={"decision": decisione}, headers=ricordo)

    prima, seconda = invia(risposta), invia(risposta)
    assert (prima.status_code, seconda.status_code) == (303, 303)
    assert prima.headers["location"] == seconda.headers["location"]
    assert invia(altra).status_code == 409


def test_chi_non_ha_un_account_sa_cosa_lo_aspetta(pagina, monkeypatch):
    monkeypatch.setattr(invitations_ui, "_current_user_or_none", lambda request: None)
    interno = pagina.get(f"/app/invite/collaborator/accept/{invita()['raw_token']}").text
    assert "/register-studio?next=/app/invite/resume" in interno and "crea un account Studio" in interno
    studio = pagina.get(f"/app/invite/studio/accept/{invita(persona=STUDIO, tipo='studio')['raw_token']}").text
    assert "crea un account Studio" not in studio
