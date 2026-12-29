"""Giro 14, PEC: la PEC e i dati di fatturazione hanno un gruppo di compilazione automatica proprio, separato dall'accesso."""
from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_audit_invitations_database import db, site  # noqa: F401 - fixture condivise
from test_print_send_and_files import area  # noqa: F401 - area e' una fixture
from test_ux_accesso import CANTINA, FISCALI, STUDIO, Pagina, _invia, browser, vero  # noqa: F401 - browser e vero sono fixture
from test_ux_studio_acquisti import FISCAL, inviting  # noqa: F401 - inviting e' una fixture

from qrfacile_app import ui_shell
from qrfacile_app.modules import billing_ui
from qrfacile_app.winery_settings_ui import _fiscal_fields

PEC = "section-pec email"
FATTURA = "section-billing billing "
ACCESSO = {"email": "email", "password": "new-password", "password_confirm": "new-password"}  # pragma: allowlist secret
ATTESI = {
    "/register-winery": {
        **ACCESSO, "name": "organization", "vat": "off", "sdi": "off", "pec": PEC, "phone": "tel",
        "billing_address": FATTURA + "address-line1", "city": FATTURA + "address-level2",
        "billing_cap": FATTURA + "postal-code", "province": FATTURA + "address-level1",
    },
    "/register-studio": {
        **ACCESSO, "company_name": "organization", "vat": "off", "sdi": "off", "pec": PEC,
        "contact_name": "name", "contact_phone": "tel",
        "billing_address": FATTURA + "address-line1", "billing_city": FATTURA + "address-level2",
        "billing_cap": FATTURA + "postal-code", "billing_province": FATTURA + "address-level1",
    },
    "impostazioni": {
        "name": FATTURA + "organization", "vat": None, "sdi": None, "pec": PEC,
        "billing_address": FATTURA + "address-line1", "city": FATTURA + "address-level2",
        "billing_cap": FATTURA + "postal-code", "province": FATTURA + "address-level1",
    },
    "dati fattura": {
        "name": FATTURA + "organization", "vat_number": None, "fiscal_code": None, "address": FATTURA + "address-line1",
        "postcode": FATTURA + "postal-code", "city": FATTURA + "address-level2", "province": FATTURA + "address-level1",
        "sdi": None, "pec": PEC, "invoice_email": "email",
    },
}
REGISTRAZIONI = [("/register-winery", {**CANTINA, **FISCALI, "pec": "cantina@pec.example"}), ("/register-studio", STUDIO)]

# Specifica HTML, "Autofill": per ogni nome, i tipi di <input> che lo accettano. Mancano quelli di piu' righe,
# come street-address, che valgono solo per <textarea>, <select> e campi nascosti.
TESTO = {"text", "search"}
TIPI = {
    **dict.fromkeys(("name", "organization", "address-line1", "address-level1", "address-level2", "postal-code"), TESTO),
    "email": TESTO | {"email"}, "tel": TESTO | {"tel"}, "new-password": TESTO | {"password"},
}


def valido(valore, tipo):
    """Ordine della specifica: section-* facoltativo, poi shipping o billing facoltativo, poi il nome del campo."""
    if valore in {None, "off", "on"}:
        return True
    parti = valore.split()
    if parti and parti[0].startswith("section-"):
        parti.pop(0)
    if parti and parti[0] in {"shipping", "billing"}:
        parti.pop(0)
    return len(parti) == 1 and tipo in TIPI.get(parti[0], set())


def controlla(campi, attesi):
    visibili = {nome: dati for nome, dati in campi.items() if dati.get("type") not in {"hidden", "checkbox"}}
    assert {nome: dati.get("autocomplete") for nome, dati in visibili.items()} == attesi
    for nome, dati in visibili.items():
        assert valido(dati.get("autocomplete"), dati.get("type", "text")), nome


def del_profilo(testo):
    """I soli campi del profilo fiscale: nella pagina c'è anche il modulo per invitare lo studio."""
    return Pagina(testo.split('id="profilo-fiscale"', 1)[1].split("</form>", 1)[0]).campi


@pytest.mark.parametrize("valore, tipo, atteso", [
    ("section-pec email", "text", True), ("section-pec email", "email", True),
    ("section-billing billing postal-code", "text", True),
    ("billing section-billing postal-code", "text", False), ("section-billing postal-code billing", "text", False),
    ("street-address", "text", False), ("postal-code", "email", False), ("section-pec pec", "text", False), ("section-pec", "text", False),
])
def test_il_controllo_riconosce_i_valori_sbagliati(valore, tipo, atteso):
    assert valido(valore, tipo) is atteso


@pytest.mark.parametrize("percorso, dati", REGISTRAZIONI)
def test_registrazione_ogni_campo_ha_il_suo_gruppo_anche_dopo_un_errore(browser, percorso, dati):  # noqa: F811
    controlla(Pagina(browser.get(percorso).text).campi, ATTESI[percorso])
    for sbagliato in ({"password_confirm": "diversa"}, {"email": "sbagliata"}):  # pragma: allowlist secret
        _, pagina = _invia(browser, percorso, {**dati, **sbagliato})
        controlla(pagina.campi, ATTESI[percorso])
        assert pagina.campi["pec"]["value"] == dati["pec"] != pagina.campi["email"]["value"]


def test_registrazione_cantina_dopo_un_errore_sui_dati_fiscali(browser):  # noqa: F811
    _, pagina = _invia(browser, "/register-winery", {**CANTINA, **FISCALI, "province": "Benevento"})
    assert pagina.errore_di("province").strip()
    controlla(pagina.campi, ATTESI["/register-winery"])


@pytest.mark.parametrize("errori", [{}, {"pec": "Scrivi una PEC valida."}, {"billing_address": "Scrivi l'indirizzo."}])
def test_profilo_fiscale_ogni_campo_ha_il_suo_gruppo(errori):
    controlla(Pagina(_fiscal_fields(FISCAL, errori)).campi, ATTESI["impostazioni"])


@pytest.mark.integration
def test_impostazioni_cantina_anche_dopo_un_errore_e_salvataggio(inviting, db):  # noqa: F811
    client = inviting[0]
    dati = {**FISCAL, "sdi": "", "pec": "Cantina@PEC.example"}
    controlla(del_profilo(client.get("/app/winery/settings").text), ATTESI["impostazioni"])
    risposta = client.post("/app/winery/settings/fiscal", data={**dati, "billing_cap": "82"})
    assert risposta.status_code == 422
    controlla(del_profilo(risposta.text), ATTESI["impostazioni"])
    assert client.post("/app/winery/settings/fiscal", data=dati).status_code == 303
    assert db.execute("SELECT pec,billing_address,city,province FROM wineries").fetchone() == {
        "pec": "cantina@pec.example", "billing_address": "Via Prova 1", "city": "Benevento", "province": "BN"}


@pytest.mark.integration
@pytest.mark.parametrize("percorso, dati", REGISTRAZIONI)
def test_la_registrazione_salva_pec_ed_email_distinte(vero, percorso, dati):  # noqa: F811
    risposta = vero.browser.post(percorso, data=dati)
    assert risposta.headers["location"].startswith("/login?created=1")
    tabella, chiave = ("wineries", "owner_user_id") if percorso == "/register-winery" else ("studios", "user_id")
    riga = vero.db.execute(f"SELECT u.email, t.pec, t.billing_address, t.billing_cap FROM users u JOIN {tabella} t ON t.{chiave}=u.id")
    assert riga.fetchall() == [(dati["email"], dati["pec"], dati["billing_address"], dati["billing_cap"])]


class SenzaDatabase:
    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def cursor(self, **_):
        return self

    def commit(self):
        pass


def test_dati_per_la_fattura_anche_dopo_un_errore_e_salvataggio(monkeypatch):
    salvati = []
    monkeypatch.setattr(billing_ui, "pg", SenzaDatabase)
    monkeypatch.setattr(billing_ui, "require_any_role", lambda *a, **k: {"id": 9, "email": "bar@example.test", "role": "business"})
    monkeypatch.setattr(billing_ui, "require_csrf_or_same_origin", lambda *a: None)
    monkeypatch.setattr(billing_ui, "load_billing_profile", lambda *a: None)
    monkeypatch.setattr(billing_ui, "save_billing_profile", lambda _cur, _utente, profilo: salvati.append(profilo))
    monkeypatch.setattr(ui_shell, "_credits_for_email", lambda *a: None)
    app = FastAPI()
    app.state.app_base_url = "https://testserver"
    app.include_router(billing_ui.router)
    client = TestClient(app, base_url="https://testserver", follow_redirects=False)
    dati = {"customer_type": "company", "country": "IT", "name": "Bar Prova", "vat_number": "12345678903", "sdi": "",
            "pec": "bar@pec.example", "invoice_email": "bar@example.test", "address": "Via Prova 1", "postcode": "82100",
            "city": "Benevento", "province": "BN"}

    controlla(Pagina(client.get(billing_ui.PATH).text).campi, ATTESI["dati fattura"])
    risposta = client.post(billing_ui.PATH, data={**dati, "vat_number": "12345678900"})
    assert risposta.status_code == 303 and "err=" in risposta.headers["location"] and not salvati
    campi = Pagina(client.get(risposta.headers["location"]).text).campi
    controlla(campi, ATTESI["dati fattura"])
    assert (campi["pec"]["value"], campi["invoice_email"]["value"]) == ("bar@pec.example", "bar@example.test")
    assert "msg=" in client.post(billing_ui.PATH, data=dati).headers["location"]
    profilo, = salvati
    assert (profilo["pec"], profilo["invoice_email"], profilo["address"]) == ("bar@pec.example", "bar@example.test", "Via Prova 1")


@pytest.mark.integration
@pytest.mark.parametrize("pagina", ["/app/wine/71/export", "/app/print/send?slug=originale"])
def test_il_browser_non_propone_la_propria_email_per_la_tipografia(area, pagina):  # noqa: F811
    campo = Pagina(area.client.get(pagina).text).campi["to_email"]
    assert (campo["type"], campo["autocomplete"]) == ("email", "off") and "required" in campo
