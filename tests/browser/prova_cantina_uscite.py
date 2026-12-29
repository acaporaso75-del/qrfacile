"""Cantina: «Menu» e «Logout» di ogni pagina, piu' i collegamenti di accesso, registrazione e verifica dell'email."""
from __future__ import annotations

import re

import pytest
from aiuti_cantina import chiudi_sessioni, contenuto, pulsante_di_uscita, sessione_scaduta, sessioni
from aiuti_etichette import collegamento_a, entra, prepara, testo_pagina  # noqa: F401 - prepara e' una fixture condivisa
from ambiente import BASE, VINO
from playwright.sync_api import expect
from prova_accesso import FATTO, collegamento, compila, nuova, registra, utente

pytestmark = pytest.mark.area("cantina_uscite")
S, L = "/app/wine/{w}", "/app/label/{l}"

# pagina nel registro: indirizzo da aprire
CON_USCITA = {
    "/app/dashboard": "/app/dashboard?view=full", "/app/new-label": "/app/new-label", "/app/new-wine": "/app/new-wine",
    "/app/new-wine-master": "/app/new-wine-master", "/app/start": "/app/start", "/app/billing": "/app/billing",
    "/app/labels/search": "/app/labels/search", "/app/wine/…": S, "/app/wine/…/compliance": S + "/compliance",
    "/app/wine/…/images": S + "/images", "/app/wine/…/export": S + "/export", "/app/label/…": L, "/app/label/…/acl": L + "/acl",
    "/app/winery/logo": "/app/winery/logo", "/app/winery/settings": "/app/winery/settings",
}
CON_MENU = ("/app/dashboard", "/app/new-label", "/app/new-wine", "/app/new-wine-master", "/app/wine/…", "/app/billing",
            "/app/winery/logo", "/app/winery/settings")


@pytest.mark.parametrize("pagina", list(CON_USCITA))
def prova_uscita(nav, db, cantina, prepara, pagina):  # noqa: F811
    dati, page = prepara("bozza"), nav.page
    partenza = CON_USCITA[pagina].format(**dati)
    entra(nav, cantina)
    altra = nav.contesto.new_page()
    altra.goto(partenza)
    page.goto(partenza)
    # Anche il doppio clic deve chiudere la sessione senza errori: si prova sulla pagina piu' usata.
    with nav.controllo(pagina, "Logout", "sessione chiusa nel database e ritorno alla pagina di accesso"):
        pulsante_di_uscita(page).click(click_count=2 if pagina == "/app/start" else 1)
        expect(page).to_have_url(re.compile("/login"))
        expect(page.get_by_role("button", name="Entra", exact=True)).to_be_visible()
        assert sessioni(db, cantina) == 0
        assert not [c for c in nav.contesto.cookies() if c["name"] == "session_token"]
    with nav.controllo(pagina, "tasto Indietro", "dopo l'uscita i dati della cantina non riappaiono"):
        page.go_back()
        expect(page).to_have_url(re.compile("/login"))
        expect(page.get_by_text(cantina["email"])).to_have_count(0)
    with nav.controllo(pagina, "altra scheda rimasta aperta", "anche lì la pagina chiede di entrare"):
        altra.reload()
        expect(altra).to_have_url(re.compile("/login"))
        expect(altra.get_by_text(VINO)).to_have_count(0)


@pytest.mark.parametrize("pagina", CON_MENU)
def prova_ritorno_al_menu(nav, db, cantina, prepara, pagina):  # noqa: F811
    dati, page = prepara("bozza"), nav.page
    partenza = CON_USCITA[pagina].format(**dati)
    entra(nav, cantina)
    page.goto(partenza)
    # Sul telefono «Menu» in alto e' nascosto e il salto porta al menu in fondo: il salto resta fuori dal controllo.
    voce = collegamento_a(page, "Menu", "/app/start")
    with nav.controllo(pagina, "Menu", "si apre il Centro Moduli con i crediti di questa cantina", destinazione="/app/start"):
        voce.click()
        expect(page).to_have_url(f"{BASE}/app/start")
        expect(page.get_by_role("heading", name="Centro Moduli", exact=True)).to_be_visible()
        expect(page.locator(".start-summary")).to_contain_text("Cantina")
        expect(page.locator(".start-balances")).to_contain_text("QR vino 3")
    page.goto(partenza)
    voce = collegamento_a(page, "Menu", "/app/start")
    with nav.controllo(pagina, "Menu", "con la sessione scaduta chiede di entrare di nuovo", destinazione="/app/start"):
        chiudi_sessioni(db, cantina)
        voce.click()
        expect(page).to_have_url(re.compile("/login"))
        sessione_scaduta(page)


# ------------------------------------------------------------------ accesso e registrazione

REGISTRAZIONI = {
    "Registrati come Cantina": ("/register-winery", "Registrazione Cantina"),
    "Registrati come Studio Grafico": ("/register-studio", "Registrazione Studio"),
}


@pytest.mark.parametrize("nome", list(REGISTRAZIONI))
@pytest.mark.parametrize("zona", [".topbar-actions", ".login-register-grid"], ids=["in-alto", "nel-riquadro"])
def prova_dal_login_alla_registrazione(nav, nome, zona):
    page, (href, titolo) = nav.page, REGISTRAZIONI[nome]
    page.goto("/login")
    with nav.controllo("/login", nome, f"{zona}: si apre {href} con il suo modulo", "visitatore", destinazione=href):
        page.locator(zona).get_by_role("link", name=nome, exact=True).click()
        expect(page).to_have_url(BASE + href)
        expect(page.get_by_role("heading", name=titolo)).to_be_visible()
        expect(page.locator(f'form[action="{href}"]')).to_have_count(1)
    with nav.controllo("/login", "tasto Indietro", "si ritrova la pagina di accesso", "visitatore"):
        page.go_back()
        expect(page.get_by_role("button", name="Entra", exact=True)).to_be_visible()


def prova_collegamenti_della_registrazione_cantina(nav, db):
    page, dati = nav.page, nuova()
    with nav.controllo("/register-winery", "Registrati come Studio Grafico", "si apre la registrazione dello studio", "visitatore",
                       destinazione="/register-studio"):
        page.goto("/register-winery")
        page.locator(".topbar-actions").get_by_role("link", name="Registrati come Studio Grafico", exact=True).click()
        expect(page).to_have_url(f"{BASE}/register-studio")
        expect(page.get_by_role("heading", name="Registrazione Studio")).to_be_visible()
    compila(page, dati)
    with nav.controllo("/register-winery", "Termini di servizio", "i termini si aprono in un'altra scheda e il modulo compilato non si perde",
                       "visitatore", destinazione="/terms"):
        with page.expect_popup() as attesa:
            page.locator('form[action="/register-winery"]').get_by_role("link", name="Termini di servizio", exact=True).click()
        termini = attesa.value
        expect(termini).to_have_url(f"{BASE}/terms")
        expect(termini.get_by_role("heading", level=1)).to_have_text("Termini di servizio")
        termini.close()
        expect(page.get_by_label("Email", exact=True)).to_have_value(dati["email"])
        expect(page.get_by_label("Nome cantina", exact=True)).to_have_value(dati["nome"])
        expect(page.locator("input[name=terms_accepted]")).to_be_checked()
        assert utente(db, dati["email"]) is None


@pytest.mark.parametrize("zona", ["main .card", ".topbar-actions"], ids=["nel-riquadro", "in-alto"])
def prova_accedi_dopo_la_verifica(nav, posta, db, zona):
    page, dati = nav.page, nuova()
    compila(page, dati)
    registra(page)
    expect(page).to_have_url(re.compile("/login"))
    link = collegamento(posta.attendi(dati["email"])[0])
    page.goto(link)
    expect(page.get_by_role("heading", name="Email verificata")).to_be_visible()
    with nav.controllo("/verify-email/…", "Accedi", f"{zona}: si apre l'accesso e l'account appena verificato entra", "visitatore", destinazione="/login"):
        page.locator(zona).get_by_role("link", name="Accedi", exact=True).click()
        expect(page).to_have_url(f"{BASE}/login")
        nav.entra(dati["email"], dati["parola"])
        expect(page).to_have_url(FATTO)
        assert utente(db, dati["email"])["email_verified"] == 1
    nav.ammetti("404")
    with nav.controllo("/verify-email/…", "collegamento sbagliato", "nessun «Email verificata»: lo dice e spiega che cosa fare", "visitatore"):
        page.goto("/verify-email/" + "x" * 43)
        expect(page.get_by_role("heading", name="Verifica non riuscita")).to_be_visible()
        # Qui si è già entrati: non si chiede di accedere, si propone la propria area.
        expect(contenuto(page).get_by_role("link", name="Vai alla tua area", exact=True)).to_be_visible()
        expect(contenuto(page).get_by_role("link", name="Accedi e chiedi una nuova email")).to_have_count(0)
        expect(testo_pagina(page)).not_to_contain_text("Email verificata")
        page.context.clear_cookies(name="session_token")
        page.reload()
        expect(page.get_by_role("heading", name="Verifica non riuscita")).to_be_visible()
        expect(contenuto(page).get_by_role("link", name="Accedi e chiedi una nuova email")).to_be_visible()
        expect(testo_pagina(page)).not_to_contain_text("Email verificata")
