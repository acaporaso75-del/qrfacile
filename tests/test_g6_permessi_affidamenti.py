"""Il profilo di uno studio o collaboratore vale anche per le etichette già affidate (PostgreSQL)."""
from __future__ import annotations

import threading
import time

import psycopg
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from psycopg.rows import dict_row
from test_audit_invitations_database import OWNER, db, migrate  # noqa: F401 - db e' una fixture

from qrfacile_app import collaboration_management_ui
from qrfacile_app.services import collaboration_management as servizio
from qrfacile_app.services.collaboration_access import studio_exportable_wines

pytestmark = pytest.mark.integration
PROFILI = {"view": (True, False, False), "graphic": (True, True, False), "full": (True, True, True)}
# vedere, modificare, immagini, scaricare
TUTTO, SENZA_FILE, VEDE_E_SCARICA, VEDE = (
    (True, True, True, True), (True, True, True, False), (True, False, False, True), (True, False, False, False))
AFFIDATE = {10: TUTTO, 11: SENZA_FILE, 12: VEDE_E_SCARICA, 13: VEDE}
PERSONE = {"studio": 2, "collaboratore": 4}


@pytest.fixture(params=PERSONE.values(), ids=PERSONE)
def persona(request):
    return request.param


@pytest.fixture()
def mondo(db, persona):  # noqa: F811
    """Due cantine. Nella prima la persona ha quattro etichette su tre vini; un altro studio ne condivide una."""
    migrate(db)
    db.execute("""
        CREATE TABLE studios(user_id bigint, company_name text);
        INSERT INTO users VALUES (4,'interno@example.invalid','collaborator',1),(5,'altra@example.invalid','winery',1);
        INSERT INTO wineries VALUES (200,5,'Altra cantina');
        INSERT INTO qr_wines VALUES (80,200);
        INSERT INTO wine_labels VALUES (12,100,70),(13,100,72),(20,200,80);
    """)
    return db


def collega(db, persona, profilo, cantina=100):  # noqa: F811
    return db.execute("""INSERT INTO studio_clients(studio_user_id,winery_id,can_view,can_edit,can_create,created_at)
                         VALUES (%s,%s,%s,%s,%s,1) RETURNING id""", (persona, cantina, *PROFILI[profilo])).fetchone()["id"]


def affida(db, persona, etichetta, permessi, attiva=True):  # noqa: F811
    db.execute("""INSERT INTO label_collaborators(wine_label_id,collaborator_user_id,role,can_view,can_edit,can_media,
                  can_export,can_publish,active,created_at) VALUES (%s,%s,'studio',%s,%s,%s,%s,false,%s,now())""",
               (etichetta, persona, *permessi, attiva))


def affidamenti(db, persona):  # noqa: F811
    righe = db.execute("""SELECT wine_label_id,can_view,can_edit,can_media,can_export FROM label_collaborators
                          WHERE collaborator_user_id=%s AND active ORDER BY 1""", (persona,)).fetchall()
    return {riga["wine_label_id"]: tuple(riga.values())[1:] for riga in righe}


def collegamenti(db):  # noqa: F811
    righe = db.execute("SELECT id,can_view,can_edit,can_create FROM studio_clients ORDER BY id").fetchall()
    return {riga["id"]: tuple(riga.values())[1:] for riga in righe}


def imposta(collegamento, profilo, chi=OWNER):
    return servizio.update_studio_connection_profile(actor=chi, studio_client_id=collegamento, profile=profilo)


@pytest.mark.parametrize("con_trigger", [True, False], ids=["con-trigger", "senza-trigger"])
@pytest.mark.parametrize("dopo", PROFILI)
@pytest.mark.parametrize("prima", ["graphic", "full"])
def test_il_profilo_vale_per_ogni_etichetta_affidata_e_solo_li(mondo, persona, prima, dopo, con_trigger):
    mio, altrove, altro = collega(mondo, persona, prima), collega(mondo, persona, "full", 200), collega(mondo, 3, "full")
    for etichetta, permessi in AFFIDATE.items():
        affida(mondo, persona, etichetta, permessi)
    affida(mondo, persona, 20, TUTTO)
    affida(mondo, 3, 10, TUTTO)
    if not con_trigger:
        mondo.execute("DROP TRIGGER trg_sync_label_permissions_from_studio_client ON studio_clients")
        mondo.execute("DROP TRIGGER trg_enforce_studio_label_permissions ON label_collaborators")

    imposta(mio, dopo)

    attese = dict.fromkeys(AFFIDATE, VEDE) if dopo == "view" else AFFIDATE
    assert affidamenti(mondo, persona) == {**attese, 20: TUTTO}
    assert affidamenti(mondo, 3) == {10: TUTTO}
    assert collegamenti(mondo) == {mio: PROFILI[dopo], altrove: PROFILI["full"], altro: PROFILI["full"]}
    with mondo.cursor(row_factory=dict_row) as cur:
        assert studio_exportable_wines(cur, persona) == ({80} if dopo == "view" else {70, 80})


@pytest.mark.parametrize("dopo", ["graphic", "full"])
def test_un_profilo_piu_ampio_non_allarga_gli_affidamenti(mondo, persona, dopo):
    mio = collega(mondo, persona, "full")
    for etichetta, permessi in AFFIDATE.items():
        affida(mondo, persona, etichetta, permessi)
    imposta(mio, "view")
    imposta(mio, dopo)
    assert affidamenti(mondo, persona) == dict.fromkeys(AFFIDATE, VEDE)
    # La cantina riapre una sola etichetta: le altre restano come sono.
    servizio.assign_studio_to_label(actor=OWNER, label_id=10, studio_user_id=persona, profile="graphic")
    assert affidamenti(mondo, persona) == {**dict.fromkeys(AFFIDATE, VEDE), 10: TUTTO}


def test_un_affidamento_chiuso_resta_chiuso(mondo, persona):
    mio = collega(mondo, persona, "full")
    affida(mondo, persona, 10, TUTTO, attiva=False)
    for profilo in ("view", "full"):
        imposta(mio, profilo)
        assert affidamenti(mondo, persona) == {}


@pytest.mark.parametrize("chi,profilo,stato", [
    ({"id": 5, "role": "winery"}, "view", 403), ({"id": 2, "role": "studio"}, "full", 403), (OWNER, "altro", 422)],
    ids=["altra-cantina", "studio", "profilo-inesistente"])
def test_una_richiesta_rifiutata_non_cambia_nulla(mondo, persona, chi, profilo, stato):
    mio = collega(mondo, persona, "graphic")
    affida(mondo, persona, 10, TUTTO)
    with pytest.raises(HTTPException) as errore:
        imposta(mio, profilo, chi)
    assert errore.value.status_code == stato
    assert (collegamenti(mondo), affidamenti(mondo, persona)) == ({mio: PROFILI["graphic"]}, {10: TUTTO})


def test_se_un_affidamento_non_si_aggiorna_non_cambia_neanche_il_profilo(mondo, persona):
    mio = collega(mondo, persona, "full")
    affida(mondo, persona, 10, TUTTO)
    affida(mondo, persona, 11, TUTTO)
    mondo.execute("ALTER TABLE label_collaborators ADD CHECK (wine_label_id<>11 OR can_export)")
    with pytest.raises(psycopg.errors.CheckViolation):
        imposta(mio, "view")
    assert (collegamenti(mondo), affidamenti(mondo, persona)) == ({mio: PROFILI["full"]}, {10: TUTTO, 11: TUTTO})


@pytest.mark.parametrize("chi", [OWNER, {"id": 9, "role": "admin"}], ids=["cantina", "admin"])
def test_la_pagina_conferma_solo_cio_che_e_salvato(mondo, persona, monkeypatch, chi):
    mio = collega(mondo, persona, "full")
    affida(mondo, persona, 10, TUTTO)
    monkeypatch.setattr(collaboration_management_ui, "require_any_role", lambda *_: chi)
    monkeypatch.setattr(collaboration_management_ui, "require_csrf_or_same_origin", lambda *_: None)
    app = FastAPI()
    app.include_router(collaboration_management_ui.router)
    risposta = TestClient(app).post("/app/settings/studios/set", data={"sc_id": mio, "preset": "view"}, follow_redirects=False)
    assert risposta.status_code == 303 and "msg=Permessi+aggiornati" in risposta.headers["location"]
    assert affidamenti(mondo, persona) == {10: VEDE}


def test_profilo_cambiato_mentre_si_affida_un_etichetta(mondo, persona, monkeypatch):
    mio = collega(mondo, persona, "full")
    leggi, letture, errori = servizio._current_studio, [], []

    def riduci():
        try:
            imposta(mio, "view")
        except Exception as errore:  # noqa: BLE001 - riportato sotto
            errori.append(errore)

    altra = threading.Thread(target=riduci)

    def con_incontro(cur, label_id):
        letture.append(label_id)
        if len(letture) == 2:  # etichetta affidata ma non ancora confermata
            altra.start()
            altra.join(2)
        return leggi(cur, label_id)

    monkeypatch.setattr(servizio, "_current_studio", con_incontro)
    servizio.assign_studio_to_label(actor=OWNER, label_id=10, studio_user_id=persona, profile="graphic")
    altra.join(30)
    assert not altra.is_alive() and errori == []
    assert collegamenti(mondo) == {mio: PROFILI["view"]} and affidamenti(mondo, persona) == {10: VEDE}


def test_profilo_cambiato_mentre_il_collegamento_viene_tolto(mondo, persona, local_test_database_url):
    mio, esiti = collega(mondo, persona, "full"), []

    def cambia():
        try:
            esiti.append(imposta(mio, "view"))
        except Exception as errore:  # noqa: BLE001 - controllato sotto
            esiti.append(errore)

    richiesta = threading.Thread(target=cambia)
    with psycopg.connect(local_test_database_url) as revoca:
        revoca.execute("DELETE FROM studio_clients WHERE id=%s", (mio,))
        richiesta.start()
        fine = time.monotonic() + 10
        while not mondo.execute("SELECT EXISTS (SELECT 1 FROM pg_locks WHERE NOT granted) AS attesa").fetchone()["attesa"]:
            assert time.monotonic() < fine and richiesta.is_alive()
            time.sleep(0.05)
        revoca.commit()
    richiesta.join(30)
    assert len(esiti) == 1 and isinstance(esiti[0], HTTPException) and esiti[0].status_code == 404
    assert collegamenti(mondo) == {}


def test_chi_affida_aspetta_il_collegamento_prima_di_prendere_l_etichetta(mondo, persona, local_test_database_url):
    collega(mondo, persona, "full")
    esiti = []

    def affida_ora():
        try:
            esiti.append(servizio.assign_studio_to_label(actor=OWNER, label_id=10, studio_user_id=persona, profile="graphic"))
        except Exception as errore:  # noqa: BLE001 - controllato sotto
            esiti.append(errore)

    richiesta = threading.Thread(target=affida_ora)
    with psycopg.connect(local_test_database_url) as invito:  # l'ordine di chi accetta un invito
        invito.execute("SELECT 1 FROM studio_clients WHERE studio_user_id=%s FOR UPDATE", (persona,))
        richiesta.start()
        fine = time.monotonic() + 10
        while not mondo.execute("SELECT EXISTS (SELECT 1 FROM pg_locks WHERE NOT granted) AS attesa").fetchone()["attesa"]:
            assert time.monotonic() < fine and richiesta.is_alive()
            time.sleep(0.05)
        invito.execute("SELECT 1 FROM wine_labels WHERE id=10 FOR UPDATE NOWAIT")
        invito.commit()
    richiesta.join(30)
    assert len(esiti) == 1 and not isinstance(esiti[0], Exception), esiti
    assert affidamenti(mondo, persona) == {10: TUTTO}
