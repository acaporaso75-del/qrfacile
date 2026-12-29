"""Con QR Link spento nessun invito e nessun collegamento finisce su una pagina inesistente; acceso, tutto resta com'era.

Le prove con l'interruttore spento vengono prima: l'app rilegge l'interruttore ogni dieci secondi.
"""
from __future__ import annotations

import re
import time
from urllib.parse import urljoin, urlsplit

import pytest
from ambiente import BASE
from grafica_comuni2 import scegli_grafica, tabelle_della_grafica
from passi_admin_studio import entra, scade_la_sessione
from passi_comuni2 import persona, rientra, tabella_commissioni
from playwright.sync_api import expect
from sito import controlla_contenuto

pytestmark = pytest.mark.area("g5_link_spento")
SPENTO = "QRFacile Link non è attivo in questo momento"
AZIENDE, GRAFICA, PIANO = "/register-business", "/app/ai/link/prova", "/app/piani?sku=link"
ESEMPIO = "/static/scopri/vcard.html"
PAGA = re.compile("^Paga 4,90 € con PayPal")
CREDITI, APRI = "/app/billing", "Apri QRFacile Link →"
PACCHETTO = 'form:has(input[name=pack][value=generic_10])'
INVITO = "Scopri come registrarti"


@pytest.fixture(scope="session", autouse=True)
def tabelle(dsn):
    tabelle_della_grafica(dsn)
    tabella_commissioni(dsn)


@pytest.fixture
def interruttore(nav, db):
    def porta(link, vendite=True):
        voluto = {"link": link, "link_sales_it": vendite}
        ora = {r["key"]: r["enabled"] for r in db.execute("SELECT key, enabled FROM module_switches").fetchall()}
        if any(ora[chiave] != valore for chiave, valore in voluto.items()):
            for chiave, valore in voluto.items():
                db.execute("UPDATE module_switches SET enabled=%s WHERE key=%s", (valore, chiave))
            time.sleep(11)
    return porta


def account_di(db, ruolo, cantina):
    return {**cantina, "ruolo": ruolo} if ruolo == "cantina" else persona(db, ruolo)


def rotti(page, *pagine):
    """Apre le pagine e segue ogni loro collegamento interno: restituisce quelli che non esistono."""
    trovati, visti = [], set()
    for pagina in pagine:
        assert page.goto(pagina).status == 200, pagina
        for valore in page.locator("a[href]").evaluate_all("els => els.map(e => e.getAttribute('href'))"):
            url = urlsplit(urljoin(page.url, valore))
            arrivo = url.path + (f"?{url.query}" if url.query else "")
            if f"{url.scheme}://{url.netloc}" != BASE or arrivo in visti:
                continue
            visti.add(arrivo)
            if page.request.get(arrivo).status == 404:
                trovati.append(f"{arrivo} (da {pagina})")
    assert len(visti) > 10
    return trovati


PUBBLICHE = ("/", "/link", "/login", "/pricing", AZIENDE, ESEMPIO)
RISERVATE = ("/app/start", "/app/billing", "/app/piani", PIANO, GRAFICA)


def prova_spento_collegamenti_pubblici(nav, interruttore):
    interruttore(False)
    with nav.controllo("pagine pubbliche", "tutti i collegamenti", "QR Link spento: nessuna pagina inesistente", "visitatore"):
        assert rotti(nav.page, *PUBBLICHE) == []


@pytest.mark.parametrize("ruolo", ["business", "cantina", "studio", "collaboratore", "admin"])
def prova_spento_collegamenti_riservati(nav, db, cantina, interruttore, ruolo):
    interruttore(False)
    account = account_di(db, ruolo, cantina)
    scegli_grafica(db, account, "link")
    entra(nav, account)
    with nav.controllo("pagine riservate", "tutti i collegamenti", "QR Link spento: nessuna pagina inesistente", ruolo):
        assert rotti(nav.page, *RISERVATE) == []


@pytest.mark.parametrize("nome, arrivo", [("cantina", "/register-winery"), ("studio", "/register-studio")])
def prova_spento_invito_smartcard(nav, interruttore, nome, arrivo):
    interruttore(False)
    page = nav.page
    page.goto("/")
    riquadro = page.locator(".sc-launch")
    expect(riquadro.locator(f'a[href="{AZIENDE}"]')).to_have_count(0)
    with nav.controllo("/", nome, f"QR Link spento: si apre {arrivo}", "visitatore", arrivo):
        riquadro.get_by_role("link", name=nome, exact=True).click()
        expect(page).to_have_url(BASE + arrivo)
        controlla_contenuto(page, arrivo)


def prova_spento_registrazione_aziende(nav, interruttore):
    interruttore(False)
    page, nome = nav.page, INVITO
    page.goto(ESEMPIO)
    with nav.controllo(ESEMPIO, nome, "QR Link spento: la pagina dice perché e non chiede dati", "visitatore", AZIENDE):
        page.get_by_role("link", name=nome, exact=True).click()
        expect(page).to_have_url(BASE + AZIENDE)
        expect(page.get_by_text(SPENTO)).to_be_visible()
        expect(page.locator("main form")).to_have_count(0)
    for voce, arrivo in (("Registrati come cantina", "/register-winery"), ("Registrati come studio grafico", "/register-studio"),
                         ("Scrivi all’assistenza", "/support")):
        with nav.controllo(AZIENDE, voce, f"si apre {arrivo}", "visitatore", arrivo):
            page.goto(AZIENDE)
            page.locator("main").get_by_role("link", name=voce, exact=True).click()
            expect(page).to_have_url(BASE + arrivo)
            controlla_contenuto(page, arrivo)


@pytest.mark.parametrize("ruolo, arrivo", [("business", "/app/start"), ("cantina", "/app/dashboard")])
def prova_spento_sessione_scaduta(nav, db, cantina, interruttore, ruolo, arrivo):
    interruttore(False)
    page, account = nav.page, account_di(db, ruolo, cantina)
    entra(nav, account)
    scade_la_sessione(db, account)
    page.goto("/app/link/new")
    expect(page).to_have_url(re.compile(r"/login\?next=/app/link/new&expired=1$"))
    with nav.controllo("/login", "Entra", f"tornava a una pagina di QR Link, ora spento: si apre {arrivo}", ruolo):
        rientra(page, account)
        expect(page).to_have_url(BASE + arrivo)
        expect(page.get_by_text(SPENTO)).to_have_count(1 if ruolo == "business" else 0)


def prova_spento_grafica_e_piano(nav, db, interruttore):
    interruttore(False)
    page, account = nav.page, persona(db, "business")
    scegli_grafica(db, account, "link")
    entra(nav, account)
    with nav.controllo(GRAFICA, "Crea una mini pagina →", "QR Link spento: al posto del pulsante c'è il motivo", "business"):
        page.goto(GRAFICA)
        expect(page.locator("#grafica")).to_contain_text(SPENTO)
        expect(page.locator('a[href^="/app/link"]')).to_have_count(0)
    with nav.controllo(PIANO, "Paga 4,90 € con PayPal", "QR Link spento: al posto del pagamento c'è il motivo", "business"):
        page.goto(PIANO)
        expect(page.locator("#riepilogo")).to_contain_text("Vendite Link non attive")
        expect(page.get_by_role("button", name=PAGA)).to_have_count(0)
        page.goto("/app/piani?sku=menu")
        expect(page.get_by_role("button", name=re.compile("^Paga 49,00 €"))).to_be_visible()


# ------------------------------------------------------------------ interruttore acceso


def prova_acceso_collegamenti(nav, db, cantina, interruttore):
    interruttore(True)
    with nav.controllo("pagine pubbliche", "tutti i collegamenti", "QR Link acceso: nessuna pagina inesistente", "visitatore"):
        assert rotti(nav.page, *PUBBLICHE) == []
    scegli_grafica(db, cantina, "link")
    entra(nav, cantina)
    with nav.controllo("pagine riservate", "tutti i collegamenti", "QR Link acceso: nessuna pagina inesistente"):
        assert rotti(nav.page, *RISERVATE, "/app/link") == []


@pytest.mark.parametrize("pagina, nome", [
    ("/", "Registrati gratis"), (ESEMPIO, INVITO),
    ("/login", "Registrati come Azienda o Professionista")])
def prova_acceso_registrazione(nav, interruttore, pagina, nome):
    interruttore(True)
    page = nav.page
    page.goto(pagina)
    with nav.controllo(pagina, nome, "QR Link acceso: si apre il modulo di registrazione", "visitatore", AZIENDE):
        page.get_by_role("link", name=nome, exact=True).click()
        expect(page).to_have_url(BASE + AZIENDE)
        expect(page.get_by_label("Nome dell'attività o tuo nome")).to_be_visible()


def prova_acceso_rientro_grafica_e_piano(nav, db, interruttore):
    interruttore(True)
    page, account = nav.page, persona(db, "business")
    scegli_grafica(db, account, "link")
    with nav.controllo("/login", "Entra", "QR Link acceso: si torna alla pagina chiesta", "business"):
        page.goto("/app/link")
        rientra(page, account)
        expect(page).to_have_url(f"{BASE}/app/link")
    page.goto(CREDITI)
    expect(page.locator(PACCHETTO)).to_have_count(0)
    with nav.controllo(CREDITI, APRI, "si aprono le condizioni da accettare prima dell'acquisto", "business", "/app/link"):
        page.locator("main").get_by_role("link", name=APRI, exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/link")
        expect(page.locator("#link-accept")).to_be_visible()
    page.goto(PIANO)
    expect(page.get_by_role("button", name=PAGA)).to_have_count(0)
    with nav.controllo(PIANO, "Apri QRFacile Link →", "si aprono le condizioni da accettare prima dell'acquisto", "business", "/app/link"):
        page.locator("#riepilogo").get_by_role("link", name="Apri QRFacile Link →", exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/link")
        page.locator("#link-accept").check()
        page.get_by_role("button", name="Accetto e continuo", exact=True).click()
        expect(page.get_by_text("Condizioni accettate")).to_be_visible()
    page.goto(PIANO)
    expect(page.get_by_role("button", name=PAGA)).to_be_visible()
    page.goto(CREDITI)
    expect(page.locator(PACCHETTO).get_by_role("button")).to_be_visible()
    with nav.controllo(GRAFICA, "Crea una mini pagina →", "QR Link acceso: si apre il nuovo QR con la mini pagina scelta", "business"):
        page.goto(GRAFICA)
        page.get_by_role("link", name="Crea una mini pagina →", exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/link/new?kind=minipage")
        expect(page.locator("#kind-minipage")).to_be_checked()


def prova_vendite_spente(nav, db, interruttore):
    interruttore(True, vendite=False)
    page, account = nav.page, persona(db, "business")
    entra(nav, account)
    with nav.controllo(PIANO, "Paga 4,90 € con PayPal", "QR Link acceso ma vendite spente: c'è il motivo", "business"):
        page.goto(PIANO)
        expect(page.locator("#riepilogo")).to_contain_text("Vendite Link non attive")
        expect(page.get_by_role("button", name=PAGA)).to_have_count(0)
        expect(page.locator('#riepilogo a[href="/app/link"]')).to_have_count(0)


@pytest.mark.parametrize("ruolo", ["business", "cantina", "studio", "admin"])
def prova_vendite_spente_nei_crediti(nav, db, cantina, interruttore, ruolo):
    interruttore(True, vendite=False)
    page, account = nav.page, account_di(db, ruolo, cantina)
    entra(nav, account)
    with nav.controllo(CREDITI, "Ordine con obbligo di pagare · 29€", "vendite Link spente: c'è il motivo, il vino si acquista ancora", ruolo):
        page.goto(CREDITI)
        expect(page.locator("main .billingPack").filter(has_text="Vendite Link non attive")).to_have_count(1)
        expect(page.locator(PACCHETTO)).to_have_count(0)
        expect(page.locator("main form[data-paypal-checkout]")).to_have_count({"cantina": 3}.get(ruolo, 0))
        # I servizi di assistenza, che qui il server rifiuterebbe, portano all'assistenza.
        expect(page.locator("main .billingPack").get_by_role("link", name="Chiedi all’assistenza")).to_have_count(0 if ruolo == "business" else 3)
