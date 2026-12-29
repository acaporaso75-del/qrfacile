"""Guide, note legali e supporto: chi è già entrato trova la sua area; /login spiega con quale account; richieste note all'assistenza."""
import re
from html import unescape
from urllib.parse import quote

import pytest

from qrfacile_app import auth_core, module_plans
from qrfacile_app.pricing_config import list_billing_packs
from tests.test_g6_sito_accesso import AREA, AREE, browser, stato, utente  # noqa: F401 - fixture compresa

LEGALI = ("/legal", "/privacy", "/cookies", "/terms", "/trust", "/support")
PAGINE = (*LEGALI, "/guide", "/register-interest", "/register-interest?type=horeca")
ACCEDI = re.compile(r"<a\b[^>]*href=[\"']/login[\"'][^>]*>\s*Accedi\s*</a>")
SERVIZI = {"assistenza_start": "Avvio assistito base", "assistenza_completa": "Avvio assistito cantina",
           "assistenza_continuativa": "Assistenza QRFACILE Continuativa"}
OGGETTI = {
    "start": "Pacchetto QR vino Start", "pro": "Pacchetto QR vino Cantina", "plus": "Pacchetto QR vino Business",
    "generic_10": "Pacchetto QR Link", **SERVIZI,
    "pass_link": "Piano Link dinamico", "pass_marketing": "Piano Marketing", "pass_vcard": "Piano Biglietti", "pass_menu": "Piano Menù",
    "pass_events": "Piano Eventi", "pass_quiz": "Piano Quiz", "pass_warehouse": "Piano Magazzino", "pass_ai": "Grafica AI",
    "pass_business": "Piano Business", "pass_professional": "Piano Professional",
}
AVVISO = "Sei già collegato"


def corpo(html):
    return html.split("<main", 1)[1].split("</main>", 1)[0]


# --- testata ----------------------------------------------------------------------------------


@pytest.mark.parametrize("pagina", PAGINE)
@pytest.mark.parametrize("ruolo, area", AREE.items())
def test_chi_e_entrato_trova_la_sua_area(stato, pagina, ruolo, area):  # noqa: F811
    stato.utente = utente(ruolo)
    risposta = browser("buona").get(pagina)
    assert risposta.status_code == 200 and not ACCEDI.search(risposta.text)
    assert re.search(rf'<a class="btn[^"]*" href="{area}">{AREA}</a>', risposta.text)
    assert risposta.headers["cache-control"] == "private, no-store"
    assert "cookie" in risposta.headers["vary"].lower()
    assert "ada@example.test" not in risposta.text


@pytest.mark.parametrize("pagina", PAGINE)
@pytest.mark.parametrize("sessione, esiste", [("", True), ("scaduta", True), ("buona", False)], ids=["visitatore", "scaduta", "senza-utente"])
def test_il_visitatore_trova_accedi(stato, pagina, sessione, esiste):  # noqa: F811
    stato.utente = utente() if esiste else None
    risposta = browser(sessione).get(pagina)
    assert risposta.status_code == 200 and ACCEDI.search(risposta.text) and AREA not in risposta.text
    assert "cookie" in risposta.headers["vary"].lower()


@pytest.mark.parametrize("pagina", LEGALI)
def test_il_testo_legale_e_uguale_per_tutti(stato, pagina):  # noqa: F811
    stato.utente = utente()
    assert corpo(browser("buona").get(pagina).text) == corpo(browser().get(pagina).text)


@pytest.mark.parametrize("pagina", ["/legal", "/guide", "/register-interest"])
def test_senza_database_le_pagine_restano_aperte(stato, monkeypatch, pagina):  # noqa: F811
    def guasto(_token):
        raise RuntimeError("database spento")

    monkeypatch.setattr(auth_core, "_session_user_id", guasto)
    risposta = browser("buona").get(pagina)
    assert risposta.status_code == 200 and ACCEDI.search(risposta.text)


def test_chi_deve_verificare_l_email_va_alla_verifica(stato):  # noqa: F811
    stato.utente = utente(email_verified=0)
    assert f'href="/verify-email-required?next=/app/dashboard">{AREA}</a>' in browser("buona").get("/support").text


# --- pagina di accesso ------------------------------------------------------------------------


@pytest.mark.parametrize("ruolo, area", AREE.items())
@pytest.mark.parametrize("indirizzo", ["/login", "/login?expired=1", "/login?next=https://altrove.example.test/", "/login?next=/login"])
def test_la_pagina_di_accesso_dice_quale_account_e_aperto(stato, ruolo, area, indirizzo):  # noqa: F811
    stato.utente = utente(ruolo, email="ada+<b>@example.test")
    risposta = browser("buona").get(indirizzo)
    assert risposta.status_code == 200
    assert risposta.headers["cache-control"] == "private, no-store"
    testo = corpo(risposta.text)
    assert AVVISO in testo and "ada+&lt;b&gt;@example.test" in testo and "ada+<b>" not in testo
    assert f'href="{area}">Vai alla tua area</a>' in testo
    assert 'method="post" action="/logout"' in testo and ">Esci e accedi</button>" in testo
    assert 'action="/login"' not in risposta.text and "altrove.example.test" not in risposta.text
    assert "set-cookie" not in risposta.headers


def test_con_una_pagina_chiesta_non_ci_si_ferma(stato):  # noqa: F811
    stato.utente = utente()
    risposta = browser("buona").get("/login", params={"next": "/app/billing?da=1"})
    assert (risposta.status_code, risposta.headers["location"]) == (303, "/app/billing?da=1")


# --- richieste all'assistenza -----------------------------------------------------------------


def test_i_servizi_sono_quelli_in_vendita_nei_crediti():
    in_vendita = {chiave: pacchetto["name"] for chiave, pacchetto in list_billing_packs()
                  if pacchetto.get("kind") == "assisted_service" and not pacchetto.get("disabled")}
    assert in_vendita == SERVIZI


def test_ogni_pacchetto_e_piano_in_vendita_ha_il_suo_oggetto():
    """Un pacchetto o un piano nuovo, senza oggetto in /support, fa fallire questa prova."""
    in_vendita = {chiave for chiave, pacchetto in list_billing_packs() if not pacchetto.get("disabled")}
    in_vendita |= {f"pass_{sku}" for sku in module_plans.CATALOG}
    assert in_vendita == set(OGGETTI)
    client = browser()
    senza = [codice for codice in sorted(in_vendita) if "Richiesta: " not in client.get("/support", params={"subject": codice}).text]
    assert senza == []


@pytest.mark.parametrize("codice, nome", OGGETTI.items())
def test_l_assistenza_riconosce_il_servizio(stato, codice, nome):  # noqa: F811
    html = browser().get("/support", params={"subject": codice}).text
    assert f"<b>Richiesta: {nome}</b>" in html and "€" not in nome
    assert "_" not in codice or codice not in html
    assert [unescape(x) for x in re.findall(r'href="(mailto:[^"]*)"', html)] == [
        f"mailto:info@enolab.it?subject=QRFacile%20-%20{quote(nome)}"]


@pytest.mark.parametrize("codice", ["assistenza_premium", "unlimited", "annual_start", "pass_", "pass_trial", "pass_inesistente", "menu", "ASSISTENZA_START", "assistenza_start ", "Paga qui", "<b>ciao</b>"])
def test_l_assistenza_ignora_ogni_altro_valore(stato, codice):  # noqa: F811
    client = browser()
    assert client.get("/support", params={"subject": codice}).text == client.get("/support").text
