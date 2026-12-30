"""Registrazione: gli errori compaiono senza ricaricare la pagina e ciò che è scritto resta, password compresa."""
from __future__ import annotations

import re
import secrets

import pytest
from ambiente import BASE
from playwright.sync_api import expect
from prova_accesso import utente
from prova_cantina_inviti import _registra_cantina, _registra_studio
from prova_g12_accesso import nello_schermo
from prova_g5_ruoli_sito_account import _registra_azienda
from prova_link import modulo_link  # noqa: F401 - accende la registrazione delle aziende

pytestmark = pytest.mark.area("g22_registrazione")
MODULI = {
    "/register-winery": (_registra_cantina, "name", "Indica il nome della cantina"),
    "/register-studio": (_registra_studio, "company_name", "Compila tutti i campi obbligatori"),
    "/register-business": (_registra_azienda, "business_name", "Indica il nome dell'attività"),
}
CASELLE = ("terms_accepted", "privacy_acknowledged")


def apri(page, pagina):
    email, parola = f"resta-{secrets.token_hex(5)}@example.test", secrets.token_urlsafe(16)
    page.goto(pagina)
    crea = MODULI[pagina][0](page, email, parola)
    for casella in CASELLE:
        page.locator(f"input[name={casella}]").check()
    modulo = page.locator(f'form[action="{pagina}"]')
    return email, parola, crea, modulo, modulo.get_by_role("button", name=crea, exact=True)


def resta_scritto(page, modulo, email, parola):
    expect(modulo.locator("input[name=email]")).to_have_value(email)
    for nome in ("password", "password_confirm"):
        expect(modulo.locator(f"input[name={nome}]")).to_have_value(parola)
    for casella in CASELLE:
        expect(modulo.locator(f"input[name={casella}]")).to_be_checked()
    assert parola not in page.url and email not in page.url
    assert page.evaluate("localStorage.length + sessionStorage.length") == 0
    nello_schermo(page)


@pytest.mark.parametrize("pagina", MODULI)
def prova_g22_errore_poi_account(nav, db, posta, pagina):
    page, (_, campo, messaggio) = nav.page, MODULI[pagina]
    nav.ammetti("422")
    email, parola, crea, modulo, pulsante = apri(page, pagina)
    casella = modulo.locator(f"input[name={campo}]")
    giusto = casella.input_value()
    casella.fill("   ")
    with nav.controllo(pagina, crea, "campo di soli spazi: errore accanto, tutto il resto resta scritto e nessun account", "visitatore"):
        pulsante.click()
        expect(page.locator(f"#{campo}-error")).to_contain_text(messaggio)
        expect(casella).to_be_focused()
        expect(casella).to_have_attribute("aria-describedby", f"{campo}-error")
        expect(page).to_have_url(BASE + pagina)
        resta_scritto(page, modulo, email, parola)
        assert utente(db, email) is None
    with nav.controllo(pagina, crea, "corretto solo quel campo: un account e una sola email", "visitatore"):
        casella.fill(giusto)
        expect(page.locator(f"#{campo}-error")).to_have_count(0)
        pulsante.dblclick()
        expect(page).to_have_url(re.compile(r"/login\?created=1"))
        assert db.execute("SELECT count(*) AS n FROM users WHERE email=%s", (email,)).fetchone()["n"] == 1
        assert len(posta.attendi(email)) == 1


@pytest.mark.parametrize("caso", ["rifiutata", "interrotta"])
@pytest.mark.parametrize("pagina", MODULI)
def prova_g22_risposta_mancata(nav, db, pagina, caso):
    page = nav.page
    nav.ammetti("403" if caso == "rifiutata" else "Failed to load resource")
    email, parola, crea, modulo, pulsante = apri(page, pagina)
    page.evaluate("location.hash = 'main-content'")
    page.route("**" + pagina, lambda r: r.fulfill(status=403, body="no") if caso == "rifiutata" else r.abort())
    atteso = "l’account non è stato creato" if caso == "rifiutata" else "controlla la tua email"
    with nav.controllo(pagina, crea, f"richiesta {caso}: messaggio chiaro, dati ancora scritti e pulsante di nuovo attivo", "visitatore"):
        pulsante.click()
        errore = page.locator("#registration-error")
        expect(errore).to_contain_text(atteso)
        expect(errore.get_by_role("link", name="Ricarica la pagina", exact=True)).to_have_count(1 if caso == "rifiutata" else 0)
        expect(pulsante).to_be_enabled()
        resta_scritto(page, modulo, email, parola)
        assert utente(db, email) is None
    page.unroute("**" + pagina)
    if caso == "rifiutata":
        with nav.controllo(pagina, "Ricarica la pagina", "si riapre il modulo vuoto anche con un # nell'indirizzo", "visitatore"):
            errore.get_by_role("link", name="Ricarica la pagina", exact=True).click()
            expect(modulo.locator("input[name=email]")).to_have_value("")
            expect(errore).to_have_count(0)
    else:
        nav.ammetti("403")
        page.route("**" + pagina, lambda r: r.fulfill(status=403, body="no"))
        with nav.controllo(pagina, crea, "rifiutata dopo un invio senza risposta: non dice che l'account manca", "visitatore"):
            pulsante.click()
            expect(pulsante).to_be_enabled()
            expect(errore).to_contain_text(atteso)
            expect(errore).not_to_contain_text("non è stato creato")


@pytest.mark.parametrize("pagina", ["/register-winery", "/register-studio"])
def prova_g22_documenti_aggiornati(nav, db, pagina):
    """Documenti cambiati a pagina aperta: torna il modulo con le versioni nuove e i dati scritti, senza password."""
    page = nav.page
    nav.ammetti("422")
    email, parola, crea, modulo, pulsante = apri(page, pagina)
    termini = modulo.locator("input[name=terms_accepted]")
    versione = termini.get_attribute("value")
    termini.evaluate("e => { e.value = 'versione-vecchia'; }")
    invii = []
    page.on("request", lambda r: invii.append(r.url) if r.method == "POST" and r.url.split("?")[0].endswith(pagina) else None)
    with nav.controllo(pagina, crea, "documenti aggiornati: modulo con le versioni nuove e i dati già scritti", "visitatore"):
        pulsante.click()
        expect(page.locator("#terms_accepted-error")).to_contain_text("I documenti sono stati aggiornati")
        expect(termini).to_have_attribute("value", versione)
        expect(modulo.locator("input[name=email]")).to_have_value(email)
        expect(modulo.locator("input[name=password]")).to_have_value("")
        assert email not in page.url and utente(db, email) is None
        assert len(invii) == 1, "la pagina va riaperta senza inviare di nuovo la registrazione"
    with nav.controllo(pagina, crea, "confermate le versioni nuove: account creato", "visitatore"):
        for nome in ("password", "password_confirm"):
            modulo.locator(f"input[name={nome}]").fill(parola)
        for casella in CASELLE:
            modulo.locator(f"input[name={casella}]").check()
        pulsante.click()
        expect(page).to_have_url(re.compile(r"/login\?created=1"))
        assert utente(db, email) is not None


def prova_g22_un_solo_errore(nav):
    """L'errore scritto dal server nel tentativo precedente sparisce quando ne arriva un altro."""
    page = nav.page
    page.goto("/register-winery?err=Email+non+valida&field=email")
    expect(page.locator("#email-error")).to_be_visible()
    _registra_cantina(page, "una@example.test", secrets.token_urlsafe(16))
    page.get_by_label("Conferma password", exact=True).fill(secrets.token_urlsafe(16))
    for casella in CASELLE:
        page.locator(f"input[name={casella}]").check()
    with nav.controllo("/register-winery", "Crea account Cantina", "resta solo l'errore nuovo, accanto alla conferma", "visitatore"):
        page.get_by_role("button", name="Crea account Cantina", exact=True).click()
        expect(page.locator("#password_confirm-error")).to_have_text("Le password non coincidono")
        expect(page.get_by_role("alert")).to_have_count(1)
        expect(page.locator("[aria-invalid]")).to_have_count(1)
