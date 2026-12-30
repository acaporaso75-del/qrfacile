"""Testata del sito, guide, uscita, email verificata e pagina d'errore usate con la sola tastiera da un visitatore."""
from __future__ import annotations

import re

import pytest
from ambiente import BASE, crea_account
from area_g4_sito import con_tab, fermate
from passi_comuni2 import sessioni
from playwright.sync_api import expect
from prova_sito_guide import ARRIVI_QUI, GUIDE, TESTI, guida
from prova_sito_guide import LINGUE as LINGUE_GUIDE
from sito import assoluto, controlla_contenuto, posta_ammessa
from strumenti_moduli import attendi, navigazioni_chieste

pytestmark = pytest.mark.area("g4_tastiera")

LEGALI = {"Home": "/", "Prezzi": "/pricing", "Affidabilità": "/trust", "Supporto": "/support", "Accedi": "/login"}
IN_ARRIVO = {"Torna ai moduli": "/#moduli", "Accedi": "/login", "Richiedi informazioni": "/support"}
TESTATE = {
    "/": {"Prezzi": "/pricing", "Accedi": "/login", "Scegli il tuo QR": "#scegli"},
    "/logout": {"Home": "/", "Assistenza": "/support"},
    **dict.fromkeys(("/legal", "/privacy", "/cookies", "/terms", "/trust", "/support"), LEGALI),
    **dict.fromkeys(("/events", "/menu", "/quiz", "/warehouse"), IN_ARRIVO),
}
SALTO = "Vai al contenuto principale"


@pytest.mark.parametrize("pagina", TESTATE)
def prova_testata(nav, pagina):
    page, voci = nav.page, TESTATE[pagina]
    page.goto(pagina)
    assert fermate(page, len(voci) + 2) == [SALTO, "QRFACILE", *voci], "ordine diverso da quello che si vede"
    with nav.controllo(pagina, SALTO, "da sola tastiera: salta la testata", "visitatore", "#main-content"):
        page.goto(pagina)
        con_tab(page, page.locator("a.skipLink"), 1)
        page.keyboard.press("Enter")
        expect(page).to_have_url(f"{BASE}{pagina}#main-content")
        expect(page.locator("#main-content")).to_be_focused()
    for nome, arrivo in voci.items():
        with nav.controllo(pagina, nome, f"da sola tastiera: apre {arrivo}", "visitatore", arrivo):
            page.goto(pagina)
            con_tab(page, page.locator(".topbar-actions").get_by_role("link", name=nome, exact=True), len(voci) + 2)
            page.keyboard.press("Enter")
            expect(page).to_have_url(assoluto(pagina, arrivo))
            controlla_contenuto(page, arrivo)


@pytest.mark.parametrize("ruolo", ["visitatore", "cantina"])
def prova_uscita(nav, db, ruolo):
    """Chi e' entrato conferma l'uscita; chi non lo e' legge che non c'e' un accesso attivo e puo' accedere."""
    page, account = nav.page, crea_account(db, "winery")
    if ruolo == "cantina":
        nav.entra(account["email"], account["parola"])
        page.wait_for_url(re.compile("/app/"))
        assert sessioni(db, account) == 1
    page.goto("/logout")
    if ruolo == "visitatore":
        with nav.controllo("/logout", "Accedi", "da sola tastiera: nessun accesso attivo, si apre la pagina di accesso", ruolo):
            expect(page.get_by_role("heading", level=1)).to_have_text("Non c’è un accesso attivo")
            expect(page.get_by_role("button", name="Esci dall’account", exact=True)).to_have_count(0)
            con_tab(page, page.locator("main").get_by_role("link", name="Accedi", exact=True))
            page.keyboard.press("Enter")
            expect(page).to_have_url(f"{BASE}/login")
            controlla_contenuto(page, "/login")
        return
    with nav.controllo("/logout", "Esci dall’account", "da sola tastiera: nessuna sessione aperta e pagina di accesso", ruolo):
        con_tab(page, page.get_by_role("button", name="Esci dall’account", exact=True))
        page.keyboard.press("Enter")
        expect(page).to_have_url(f"{BASE}/login")
        controlla_contenuto(page, "/login")
        assert sessioni(db, account) == 0


def prova_email_verificata(nav, db, posta):
    page, account = nav.page, crea_account(db, "winery")
    db.execute("UPDATE users SET email_verified=0, email_verification_required=TRUE WHERE id=%s", (account["id"],))
    nav.entra(account["email"], account["parola"])
    page.wait_for_url(re.compile("/verify-email-required"))
    page.get_by_role("button", name="Invia di nuovo l'email").click()
    collegamento = re.search(r"https?://\S+", posta.attendi(account["email"])[0].get_content()).group(0)
    ospite = nav.nuovo_contesto().new_page()
    ospite.goto(collegamento)
    expect(ospite.get_by_role("heading", level=1)).to_have_text("Email verificata")
    with nav.controllo("/verify-email/…", "Accedi", "da sola tastiera: dalla conferma si apre l'accesso", "visitatore"):
        con_tab(ospite, ospite.locator("main").get_by_role("link", name="Accedi", exact=True))
        ospite.keyboard.press("Enter")
        expect(ospite).to_have_url(f"{BASE}/login")
        controlla_contenuto(ospite, "/login")
        assert db.execute("SELECT email_verified FROM users WHERE id=%s", (account["id"],)).fetchone()["email_verified"] == 1


def scrive_a_enolab(page, chieste, indirizzo):
    """La pagina resta aperta e il browser chiede di aprire proprio quel messaggio di posta."""
    assert attendi(page, lambda: list(chieste), "nessun messaggio di posta chiesto") == [indirizzo]


def prova_contatto_del_supporto(nav):
    page, indirizzo = nav.page, "mailto:info@enolab.it?subject=QRFacile%20-%20Assistenza"
    posta_ammessa(nav)
    page.goto("/support")
    chieste = navigazioni_chieste(page)
    with nav.controllo("/support", "info@enolab.it", "da sola tastiera: prepara un'email per l'assistenza", "visitatore"):
        con_tab(page, page.get_by_role("link", name="info@enolab.it", exact=True))
        page.keyboard.press("Enter")
        scrive_a_enolab(page, chieste, indirizzo)
        expect(page).to_have_url(f"{BASE}/support")


@pytest.mark.parametrize("lingua", LINGUE_GUIDE)
def prova_guide(nav, lingua):
    page, indice = nav.page, f"/guides/{lingua}"
    posizione = LINGUE_GUIDE.index(lingua)
    modulo = list(GUIDE)[posizione]
    pagina, titolo = guida(lingua, modulo), GUIDE[modulo][posizione][1]
    _, tutte, _, contatto, _ = TESTI[lingua]
    altra = LINGUE_GUIDE[(posizione + 1) % len(LINGUE_GUIDE)]
    posta_ammessa(nav)
    page.goto(indice)
    assert fermate(page, 8) == ["QRFacile", *(TESTI[x][0] for x in LINGUE_GUIDE), tutte]
    scheda = page.locator(f'main section a[href="{pagina}"]')
    nome = " ".join(scheda.inner_text().split())
    with nav.controllo(indice, nome, f"da sola tastiera: apre {pagina}", "visitatore"):
        page.goto(indice)
        con_tab(page, scheda)
        page.keyboard.press("Enter")
        expect(page).to_have_url(BASE + pagina)
        controlla_contenuto(page, pagina, ARRIVI_QUI)
        assert nome.startswith(titolo)
    with nav.controllo(pagina, TESTI[altra][0], "da sola tastiera: la stessa guida nell'altra lingua", "visitatore"):
        page.goto(pagina)
        con_tab(page, page.locator("header nav").get_by_role("link", name=TESTI[altra][0], exact=True))
        page.keyboard.press("Enter")
        expect(page).to_have_url(BASE + guida(altra, modulo))
        expect(page.locator("html")).to_have_attribute("lang", altra)
        controlla_contenuto(page, guida(altra, modulo), ARRIVI_QUI)
    with nav.controllo(pagina, tutte, f"da sola tastiera: torna a {indice}", "visitatore"):
        page.goto(pagina)
        con_tab(page, page.get_by_role("link", name=tutte, exact=True))
        page.keyboard.press("Enter")
        expect(page).to_have_url(BASE + indice)
        controlla_contenuto(page, indice)
    page.goto(pagina)
    chieste = navigazioni_chieste(page)
    with nav.controllo(pagina, contatto, "da sola tastiera: prepara un'email con modulo e lingua", "visitatore"):
        con_tab(page, page.get_by_role("link", name=contatto, exact=True))
        page.keyboard.press("Enter")
        scrive_a_enolab(page, chieste, f"mailto:info@enolab.it?subject=QRFacile%20{modulo}%20{lingua}")
        expect(page).to_have_url(BASE + pagina)


# Un invito che non esiste: l'errore arriva da un indirizzo vero dell'app.
SBAGLIATO = "/app/invite/studio/accept/invito-che-non-esiste-affatto"


@pytest.mark.parametrize("nome, arrivo", [("Torna indietro", "/"), ("Assistenza", "/support")])
def prova_errore_aperto_da_solo(nav, nome, arrivo):
    """Chi apre un collegamento sbagliato da un'email non ha una pagina precedente: «Torna indietro» porta alla home."""
    page = nav.page
    nav.ammetti("404")
    page.goto("/support")
    with page.expect_popup() as attesa:
        page.evaluate("indirizzo => { window.open(indirizzo, '_blank', 'noopener'); }", SBAGLIATO)
    errore = attesa.value
    expect(errore.get_by_role("heading", level=1)).to_have_text("Pagina non trovata")
    assert errore.evaluate("history.length") == 1
    with nav.controllo("/app/invite/studio/accept/…", nome, f"da sola tastiera: apre {arrivo}", "visitatore", arrivo):
        con_tab(errore, errore.get_by_role("link", name=nome, exact=True))
        errore.keyboard.press("Enter")
        expect(errore).to_have_url(BASE + arrivo)
        controlla_contenuto(errore, arrivo)
