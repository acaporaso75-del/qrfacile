"""Area sito, seconda parte: note legali, supporto, accesso e registrazione viste da un visitatore."""
from __future__ import annotations

import secrets

import pytest
from ambiente import BASE
from playwright.sync_api import expect
from sito import CORNICE, assoluto, collegamenti, controlla_contenuto, nomi, premi, siti_esterni

pytestmark = pytest.mark.area("sito_legali")

TESTATA = {**CORNICE, "Home": "/", "Prezzi": "/pricing", "Affidabilità": "/trust", "Supporto": "/support", "Accedi": "/login"}
ENOLAB = {"Enolab S.r.l.": "https://www.enolab.it/"}
ACCOUNT = {"Registrati come Cantina": "/register-winery", "Registrati come Studio Grafico": "/register-studio"}
MODULO = {**CORNICE, "Home": "/", "Login": "/login", "informativa privacy": "/privacy", "Ho già un account": "/login"}

VOCI = {
    "/legal": {**TESTATA, **ENOLAB, "Affidabilità e continuità": "/trust", "Supporto e assistenza": "/support"},
    "/privacy": {**TESTATA, **ENOLAB},
    "/cookies": TESTATA,
    "/terms": TESTATA,
    "/trust": {**TESTATA, "Supporto e assistenza": "/support"},
    "/support": {**TESTATA, **ENOLAB, "Affidabilità e continuità": "/trust"},
    "/login": {**CORNICE, **ACCOUNT, "Home": "/", "Prezzi": "/pricing", "Password dimenticata?": "/forgot-password",
               "Torna alla home": "/"},
    "/forgot-password": {**CORNICE, "Home": "/", "Login": "/login", "Supporto": "/support", "Torna al login": "/login"},
    "/register-winery": {**MODULO, "Registrati come Studio Grafico": "/register-studio"},
    "/register-studio": {**MODULO, "Registrati come Cantina": "/register-winery"},
}


@pytest.mark.parametrize("pagina", VOCI)
def prova_collegamenti(nav, pagina):
    page, voci = nav.page, VOCI[pagina]
    siti_esterni(nav)
    page.goto(pagina)
    trovati = nomi(page)
    assert set(trovati) == set(voci), f"collegamenti diversi: {set(trovati) ^ set(voci)}"
    for indice, nome in enumerate(trovati):
        arrivo = voci[nome]
        with nav.controllo(pagina, nome, f"apre {arrivo}", "visitatore"):
            page.goto(pagina)
            aperta = premi(page, collegamenti(page).nth(indice))
            expect(aperta).to_have_url(assoluto(pagina, arrivo))
            controlla_contenuto(aperta, arrivo)
            if aperta is not page:
                aperta.close()


CAMPI = {
    "/register-winery": ("Email", {"Nome cantina": "Cantina Doppia"}, "Crea account Cantina"),
    "/register-studio": ("Email di accesso", {
        "Ragione sociale": "Studio Doppio", "Partita IVA": "12345678903", "Codice SDI": "ABC1234",
        "Nome del referente": "Ada Prova", "Telefono del referente": "+39 333 0000000"}, "Crea account Studio"),
}


@pytest.mark.parametrize("pagina", CAMPI)
@pytest.mark.parametrize("prossima", ["", "/app/billing"])
def prova_email_gia_registrata(nav, db, cantina, pagina, prossima):
    """L'errore sull'email offre di accedere o recuperare la password."""
    page, (campo, altri, pulsante) = nav.page, CAMPI[pagina]
    partenza = pagina + (f"?next={prossima}" if prossima else "")
    login = "/login" + (f"?next={prossima}" if prossima else "")

    def compila():
        page.goto(partenza)
        parola = secrets.token_urlsafe(16)
        for nome, valore in {campo: cantina["email"], "Password": parola, "Conferma password": parola, **altri}.items():
            page.get_by_label(nome, exact=True).fill(valore)
        page.locator("input[name=terms_accepted]").check()
        page.locator("input[name=privacy_acknowledged]").check()

    for nome, arrivo in (("Accedi", login), ("Password dimenticata?", "/forgot-password")):
        compila()
        with nav.controllo(pagina, pulsante, "email già usata: messaggio accanto al campo, nessun secondo account", "visitatore"):
            page.get_by_role("button", name=pulsante).click()
            errore = page.locator("#email-error")
            expect(errore).to_be_visible()
            assert db.execute("SELECT count(*) AS n FROM users WHERE email=%s", (cantina["email"],)).fetchone()["n"] == 1
        with nav.controllo(pagina, nome, f"dall'errore si apre {arrivo}", "visitatore"):
            errore.get_by_role("link", name=nome, exact=True).click()
            expect(page).to_have_url(BASE + arrivo)
            controlla_contenuto(page, arrivo)
