"""Un titolare ha una sola cantina: nessuna strada dell'app ne crea una seconda, e ciò che salva o compra resta sulla sua."""
from __future__ import annotations

import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import unquote_plus

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from qrfacile_app import gs1_ui, paypal_ui, winery_register_routes
from qrfacile_app.auth_routes import EMAIL_TAKEN
from qrfacile_app.csrf_core import csrf_token_for_request
from qrfacile_app.legal_core import REQUIRED_LEGAL_DOCUMENTS
from tests.test_g4_accesso_vino_nuovo import mondo  # noqa: F401 - fixture condivisa

APP = Path(__file__).resolve().parents[1] / "qrfacile_app"
ATTIVA = "/app/modules/wine/activate"
FISCALE = {"name": "Cantina Nuova", "vat": "12345678903", "sdi": "ABC1234", "pec": "", "billing_address": "Via delle Prove 1",
           "city": "Benevento", "billing_cap": "82100", "province": "BN", "billing_country": "IT"}


def cantine(mondo, persona):  # noqa: F811
    return [r["name"] for r in mondo.db.execute(
        "SELECT name FROM wineries WHERE owner_user_id=%s ORDER BY id", (persona["id"],)).fetchall()]


def codice():
    return csrf_token_for_request(SimpleNamespace(cookies={}))


def test_solo_due_punti_creano_una_cantina_e_nessuno_ne_cambia_il_titolare():
    crea, cambia = [], []
    for file in sorted(APP.rglob("*.py")):
        testo = file.read_text(encoding="utf-8-sig")
        crea += [file.name] * len(re.findall(r"(?i)insert\s+into\s+(?:public\.)?wineries\b", testo))
        cambia += [m for m in re.findall(r"(?is)update\s+(?:public\.)?wineries\b(.*?)\bwhere\b", testo) if "owner_user_id" in m]
    assert (crea, cambia) == (["account.py", "winery_register_routes.py"], [])


@pytest.mark.integration
def test_attivazioni_nello_stesso_momento_creano_una_sola_cantina(mondo):  # noqa: F811
    azienda = mondo.persona("business")
    chiave = "hashtext('wine-activate'), %s::int"
    mondo.db.execute(f"SELECT pg_advisory_lock({chiave})", (azienda["id"],))
    with ThreadPoolExecutor(4) as insieme:
        try:
            invii = [insieme.submit(mondo.invia, azienda, ATTIVA, name=f"Cantina {n}") for n in range(4)]
            # Tutte hanno già letto il ruolo «business» e aspettano: è il caso peggiore.
            fine = time.monotonic() + 20
            while mondo.uno("SELECT count(*) FROM pg_locks WHERE locktype='advisory' AND NOT granted") < 4:
                assert time.monotonic() < fine, "le quattro richieste non sono arrivate insieme"
                time.sleep(0.05)
        finally:
            mondo.db.execute(f"SELECT pg_advisory_unlock({chiave})", (azienda["id"],))
        assert [i.result().status_code for i in invii] == [303] * 4
    assert len(cantine(mondo, azienda)) == 1
    assert mondo.uno("SELECT count(*) FROM credit_ledger WHERE user_id=%s", (azienda["id"],)) == 1


@pytest.mark.integration
def test_chi_ha_gia_wine_non_ne_attiva_un_altra(mondo):  # noqa: F811
    titolare = mondo.mia["titolare"]
    persone = [titolare, {**titolare, "role": "business"}, *(mondo.persona(r) for r in ("studio", "collaborator", "admin"))]
    prima = mondo.uno("SELECT count(*) FROM wineries")
    for persona in persone:
        risposta = mondo.invia(persona, ATTIVA, name="Seconda")
        assert (risposta.status_code, risposta.headers["location"]) == (303, "/app/dashboard"), persona["role"]
    assert mondo.uno("SELECT count(*) FROM wineries") == prima


@pytest.mark.integration
def test_registrarsi_di_nuovo_con_la_stessa_email_non_aggiunge_cantine(mondo, monkeypatch):  # noqa: F811
    monkeypatch.setattr(winery_register_routes, "create_verification", lambda **_k: None)
    password = codice()[:24]
    campi = {"password": password, "password_confirm": password, "terms_accepted": REQUIRED_LEGAL_DOCUMENTS["terms"],
             "privacy_acknowledged": REQUIRED_LEGAL_DOCUMENTS["privacy"]}

    # Con le condizioni accettate si salva l'indirizzo IP: quello predefinito del client di prova non è valido.
    visitatore = TestClient(mondo.client.app, follow_redirects=False, client=("127.0.0.1", 50000))

    def registra(email, nome):
        return visitatore.post("/register-winery", data={**campi, "email": email, "name": nome},
                                 headers={"origin": "http://testserver"})

    assert registra("nuova@example.invalid", "Prima").headers["location"].startswith("/login?created=1")
    persona = {"id": mondo.uno("SELECT id FROM users WHERE email='nuova@example.invalid'")}
    totale = mondo.uno("SELECT count(*) FROM wineries")
    for email in ("nuova@example.invalid", " NUOVA@Example.invalid ", mondo.mia["titolare"]["email"]):
        assert EMAIL_TAKEN in unquote_plus(registra(email, "Seconda").headers["location"]), email
    assert cantine(mondo, persona) == ["Prima"] and cantine(mondo, mondo.mia["titolare"]) == ["Cantina Mia"]
    assert mondo.uno("SELECT count(*) FROM wineries") == totale


@pytest.mark.integration
def test_la_cantina_di_un_altro_resta_rifiutata(mondo):  # noqa: F811
    # L'app completa monta le pagine GS1 solo in staging: qui si aprono da sole, con gli stessi controlli.
    gs1 = FastAPI()
    gs1.state.gs1_print = True
    gs1.include_router(gs1_ui.router)
    pagine = TestClient(gs1, follow_redirects=False)
    titolare, mia, altra = mondo.mia["titolare"], mondo.mia["id"], mondo.altra["id"]
    for cantina, contesto, formati in ((mia, 303, 200), (altra, 403, 403)):
        scelta = mondo.invia(titolare, "/app/set-winery", winery_id=cantina, csrf_token=codice())
        assert scelta.status_code == contesto and ("active_winery_id" in scelta.headers.get("set-cookie", "")) is (contesto == 303)
        # mondo.invia ha già impostato il titolare come utente collegato.
        assert pagine.get(f"/app/wine-formats?winery_id={cantina}").status_code == formati


@pytest.mark.integration
def test_impostazioni_e_acquisto_restano_sulla_propria_cantina(mondo, monkeypatch):  # noqa: F811
    titolare, mia, altra = mondo.mia["titolare"], mondo.mia["id"], mondo.altra["id"]
    estranea = mondo.db.execute("SELECT * FROM wineries WHERE id=%s", (altra,)).fetchone()
    salva = mondo.invia(titolare, "/app/winery/settings/fiscal", winery_id=altra, csrf_token=codice(), **FISCALE)
    assert salva.status_code == 303 and "msg=" in salva.headers["location"]
    assert cantine(mondo, titolare) == ["Cantina Nuova"]

    inviati = []

    def finto_paypal(_url, **dati):
        inviati.append(dati["json"])
        return SimpleNamespace(status_code=201, json=lambda: {"id": "FINTO1", "links": [
            {"rel": "approve", "href": "https://www.sandbox.paypal.com/checkoutnow?token=FINTO1"}]})

    monkeypatch.setattr(paypal_ui, "PAYPAL_MODE", "sandbox")
    monkeypatch.setattr(paypal_ui, "_with_token", lambda chiama: chiama("finto"))
    monkeypatch.setattr(paypal_ui, "_paypal_post", finto_paypal)
    compra = mondo.invia(titolare, "/paypal/start", pack="start", billing_winery_id=altra, csrf_token=codice(),
                         fiscal_confirmation="IT_ORDINARY")
    assert compra.status_code == 303 and "FINTO1" in compra.headers["location"] and len(inviati) == 1
    ordini = mondo.db.execute("SELECT user_id, billing_winery_id, commercial_snapshot->'customer'->>'name' AS nome FROM orders").fetchall()
    assert ordini == [{"user_id": titolare["id"], "billing_winery_id": mia, "nome": "Cantina Nuova"}]
    assert mondo.db.execute("SELECT * FROM wineries WHERE id=%s", (altra,)).fetchone() == estranea
