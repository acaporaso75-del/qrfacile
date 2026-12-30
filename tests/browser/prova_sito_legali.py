"""Area sito, seconda parte: note legali, supporto, accesso e registrazione viste da un visitatore."""
from __future__ import annotations

import re
import secrets

import pytest
from ambiente import BASE, crea_account
from playwright.sync_api import expect
from sito import CORNICE, assoluto, collegamenti, controlla_contenuto, nomi, posta_ammessa, premi, siti_esterni
from strumenti import pulsante_uscita

pytestmark = pytest.mark.area("sito_legali")

TESTATA = {**CORNICE, "Home": "/", "Prezzi": "/pricing", "Affidabilità": "/trust", "Supporto": "/support", "Accedi": "/login"}
ENOLAB = {"Enolab S.r.l.": "https://www.enolab.it/"}
POSTA = "mailto:info@enolab.it?subject=QRFacile%20-%20"
ACCOUNT = {"Registrati come Cantina": "/register-winery", "Registrati come Studio Grafico": "/register-studio"}
MODULO = {**CORNICE, "Home": "/", "Accedi": "/login", "informativa privacy": "/privacy", "Ho già un account": "/login"}
APRI_WINE = "/login?next=/app/modules/wine/activate"  # chi ha gia' un account ritrova i suoi vini

VOCI = {
    "/legal": {**TESTATA, **ENOLAB, "Affidabilità e continuità": "/trust", "Supporto e assistenza": "/support"},
    "/privacy": {**TESTATA, **ENOLAB},
    "/cookies": TESTATA,
    "/terms": TESTATA,
    "/trust": {**TESTATA, "Supporto e assistenza": "/support"},
    "/support": {**TESTATA, **ENOLAB, "Affidabilità e continuità": "/trust", "info@enolab.it": f"{POSTA}Assistenza"},
    "/login": {**CORNICE, **ACCOUNT, "Home": "/", "Prezzi": "/pricing", "Password dimenticata?": "/forgot-password",
               "Torna alla home": "/"},
    "/forgot-password": {**CORNICE, "Home": "/", "Accedi": "/login", "Supporto": "/support", "Torna all'accesso": "/login"},
    "/register-winery": {**CORNICE, "Home": "/", "informativa privacy": "/privacy", "Accedi": APRI_WINE, "Ho già un account": APRI_WINE,
                         "Registrati come Studio Grafico": "/register-studio"},
    "/register-studio": {**MODULO, "Registrati come Cantina": "/register-winery"},
}


@pytest.mark.parametrize("pagina", VOCI)
def prova_collegamenti(nav, pagina):
    page, voci = nav.page, VOCI[pagina]
    siti_esterni(nav)
    posta_ammessa(nav)
    page.goto(pagina)
    trovati = nomi(page)
    assert set(trovati) == set(voci), f"collegamenti diversi: {set(trovati) ^ set(voci)}"
    for indice, nome in enumerate(trovati):
        arrivo = voci[nome]
        with nav.controllo(pagina, nome, f"apre {arrivo}", "visitatore"):
            page.goto(pagina)
            if arrivo.startswith("mailto:"):
                expect(collegamenti(page).nth(indice)).to_have_attribute("href", arrivo)
                arrivo = pagina  # si apre il programma di posta, la pagina resta quella
            aperta = premi(page, collegamenti(page).nth(indice))
            expect(aperta).to_have_url(assoluto(pagina, arrivo))
            controlla_contenuto(aperta, arrivo)
            if aperta is not page:
                aperta.close()


@pytest.mark.parametrize("richiesta, riconosciuta", [("Preventivo retroetichetta", True), ("Paga qui", False)])
def prova_supporto_con_la_richiesta(nav, richiesta, riconosciuta):
    """Chi arriva da «Richiedi un preventivo» trova la richiesta già scritta; un testo qualsiasi non viene mostrato."""
    page, codificata = nav.page, richiesta.replace(" ", "%20")
    posta_ammessa(nav)
    page.goto(f"/support?subject={codificata}")
    controlla_contenuto(page, "/support")
    expect(page.get_by_text(richiesta)).to_have_count(int(riconosciuta))
    with nav.controllo("/support", "info@enolab.it", "apre un'email con la richiesta giusta", "visitatore"):
        contatto = page.get_by_role("link", name="info@enolab.it", exact=True)
        expect(contatto).to_have_attribute("href", POSTA + (codificata if riconosciuta else "Assistenza"))
        contatto.click()
        controlla_contenuto(page, "/support")


def arrivo_da(indirizzo):
    """Pagina che si apre premendo un collegamento a quell'indirizzo: per il visitatore e' proprio quella."""
    return indirizzo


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
    nav.ammetti("422")  # la risposta con l'errore, letta senza ricaricare la pagina
    partenza = pagina + (f"?next={prossima}" if prossima else "")
    login = f"/login?next={prossima}" if prossima else APRI_WINE if pagina == "/register-winery" else "/login"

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
            expect(page).to_have_url(BASE + arrivo_da(arrivo))
            controlla_contenuto(page, arrivo_da(arrivo))


def prova_recupero_password_collegamenti(nav, posta, cantina):
    """Pagina per scegliere la nuova password: con un collegamento buono e con uno inesistente."""
    page = nav.page
    page.goto("/forgot-password")
    page.get_by_label("Email", exact=True).fill(cantina["email"])
    page.get_by_role("button", name="Invia link di recupero").click()
    buono = re.search(r"https?://\S+", posta.attendi(cantina["email"])[0].get_content()).group(0).removeprefix(BASE)
    comuni = {"Home": "/", "Accedi": "/login", "Torna all'accesso": "/login", "Richiedi nuovo link": "/forgot-password"}
    for indirizzo, titolo in ((buono, "Reimposta password"), ("/reset-password?token=inesistente", "Link non valido")):
        page.goto(indirizzo)
        expect(page.get_by_role("heading", level=1)).to_have_text(titolo)
        assert set(nomi(page)) == {*CORNICE, *comuni}
        for nome, arrivo in comuni.items():
            with nav.controllo("/reset-password", nome, f"{titolo}: apre {arrivo}", "visitatore"):
                page.goto(indirizzo)
                page.get_by_role("link", name=nome, exact=True).first.click()
                expect(page).to_have_url(BASE + arrivo_da(arrivo))
                controlla_contenuto(page, arrivo_da(arrivo))


@pytest.mark.parametrize("ruolo", ["winery", "studio", "business"])
def prova_email_da_verificare(nav, db, posta, ruolo):
    page, account = nav.page, crea_account(db, ruolo)
    db.execute("UPDATE users SET email_verified=0, email_verification_required=TRUE WHERE id=%s", (account["id"],))
    persona = {"winery": "cantina"}.get(ruolo, ruolo)
    da_verificare = page.get_by_role("heading", name="Verifica il tuo indirizzo email")

    def attesa():
        page.goto("/verify-email-required")
        if "/login" in page.url:
            nav.entra(account["email"], account["parola"])
        page.wait_for_url(re.compile("/verify-email-required"))
        expect(da_verificare).to_be_visible()

    with nav.controllo("/verify-email-required", "Assistenza", "apre il supporto", persona):
        attesa()
        page.get_by_role("link", name="Assistenza", exact=True).click()
        expect(page).to_have_url(f"{BASE}/support")
        controlla_contenuto(page, "/support")
    with nav.controllo("/verify-email-required", "Esci", "chiude la sessione e riporta all'accesso", persona):
        attesa()
        pulsante_uscita(page, "Esci", "main").click()
        expect(page).to_have_url(f"{BASE}/login")
        controlla_contenuto(page, "/login")
        assert db.execute("SELECT count(*) AS n FROM sessions WHERE user_id=%s", (account["id"],)).fetchone()["n"] == 0
    with nav.controllo("/verify-email/…", "Accedi e chiedi una nuova email", "dopo l'accesso si puo' chiedere una nuova email", "visitatore"):
        nav.ammetti("404")
        assert page.goto("/verify-email/collegamento-inesistente").status == 404
        expect(page.get_by_role("heading", level=1)).to_have_text("Verifica non riuscita")
        page.get_by_role("link", name="Accedi e chiedi una nuova email").click()
        expect(page).to_have_url(re.compile(r"/login\?next=/verify-email-required"))
        page.get_by_label("Email", exact=True).fill(account["email"])
        page.get_by_label("Password", exact=True).fill(account["parola"])
        page.get_by_role("button", name="Entra", exact=True).click()
        expect(da_verificare).to_be_visible()
    page.get_by_role("button", name="Invia di nuovo l'email").click()
    collegamento = re.search(r"https?://\S+", posta.attendi(account["email"])[0].get_content()).group(0)
    with nav.controllo("/verify-email/…", "Vai alla tua area", "email confermata, poi si apre l'area di chi e' entrato", persona):
        page.goto(collegamento)
        expect(page.get_by_role("heading", level=1)).to_have_text("Email verificata")
        assert db.execute("SELECT email_verified FROM users WHERE id=%s", (account["id"],)).fetchone()["email_verified"] == 1
        page.locator("main").get_by_role("link", name="Vai alla tua area", exact=True).click()
        expect(page).to_have_url(BASE + ("/app/dashboard" if ruolo == "winery" else "/app/start"))
        expect(page.locator(".sidebarUserEmail")).to_have_text(account["email"])
