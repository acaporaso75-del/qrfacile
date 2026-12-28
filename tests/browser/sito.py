"""Funzioni comuni alle aree del sito pubblico: premere un collegamento e riconoscere la pagina di arrivo."""
from __future__ import annotations

import re
import time

from ambiente import BASE
from playwright.sync_api import expect

# Testo come lo annota la spia dei clic; i collegamenti fatti di sola immagine prendono il testo alternativo.
NOMI = """els => els.map(e => (e.getAttribute('aria-label') || e.innerText || '').replace(/\\s+/g, ' ').trim()
                            || (e.querySelector('img') || {alt: ''}).alt)"""

# Pagina di arrivo: titolo della scheda e titolo principale, scritti qui a mano e non letti dall'app.
ARRIVI = {
    "/": ("QR dinamici per vino, imprese e ristoranti | QRFacile", "Cosa vuoi fare con il tuo QR?"),
    "/wine": ("QRFACILE Wine", "QRFACILE Wine"),
    "/pricing": ("Prezzi QRFacile Wine | Etichette digitali per il vino", "Il QR del vino che paghi una volta"),
    "/link": ("QRFACILE Link", "QRFACILE Link"),
    "/menu": ("QRFACILE Menu", "QRFACILE Menu"),
    "/quiz": ("QRFACILE Quiz", "QRFACILE Quiz"),
    "/warehouse": ("QRFACILE Magazzino", "QRFACILE Magazzino"),
    "/events": ("QRFACILE Eventi", "QRFACILE Eventi"),
    "/guide": ("QRFACILE · Manuali operativi", "Manuali operativi QRFACILE"),
    "/demo/public-label": ("Demo pagina QR · QRFACILE", re.compile("^Il QR del vino,")),
    "/login": ("QRFACILE · Login", "Accedi a QRFACILE"),
    "/forgot-password": ("QRFACILE · Recupero password", "Recupero password"),
    "/register-winery": ("QRFACILE · Registrazione Cantina", "Registrazione Cantina"),
    "/register-studio": ("QRFACILE · Registrazione Studio", "Registrazione Studio"),
    "/legal": ("QRFACILE · Note legali", "Note legali"),
    "/privacy": ("QRFACILE · Privacy Policy", "Privacy Policy"),
    "/cookies": ("QRFACILE · Cookie Policy", "Cookie Policy"),
    "/terms": ("QRFACILE · Termini di servizio", "Termini di servizio"),
    "/trust": ("QRFACILE · Affidabilità e continuità del servizio", "Affidabilità e continuità del servizio"),
    "/support": ("QRFACILE · Supporto e assistenza", "Supporto e assistenza"),
    "/static/scopri/index.html": ("Otto esempi di QR dinamici | QRFacile", "Un QR. Otto modi di usarlo."),
    "/static/scopri/wine.html": ("Etichette digitali per il vino | QRFacile", re.compile("^Cosa c’è nella bottiglia")),
    "/static/scopri/link.html": ("QR dinamico per cataloghi | QRFacile", re.compile("^Il catalogo cambia")),
    "/static/scopri/marketing.html": ("Coupon e promozioni con QR | QRFacile", re.compile("^Il volantino è già in giro")),
    "/static/scopri/vcard.html": ("SmartCard, biglietto da visita digitale | QRFacile", re.compile("^Una stretta di mano")),
    "/static/scopri/menu.html": ("Menù digitale con QR per ristoranti | QRFacile", re.compile("^Il piatto del giorno")),
    "/static/scopri/events.html": ("Programma eventi tramite QR | QRFacile", re.compile("^Cambio di sala")),
    "/static/scopri/quiz.html": ("Quiz interattivi con QR | QRFacile", re.compile("^Lo sai o lo indovini")),
    "/static/scopri/warehouse.html": ("QR per scaffali e magazzino | QRFacile", re.compile("^Dove sono i ricambi")),
    "/guides/it": ("QR dinamici per la tua attività | QRFacile", "QR dinamici per la tua attività"),
    "/guides/en": ("Dynamic QR codes for businesses | QRFacile", "Dynamic QR codes for businesses"),
    "/guides/fr": ("Codes QR dynamiques pour les professionnels | QRFacile", "Codes QR dynamiques pour les professionnels"),
    "/guides/de": ("Dynamische QR-Codes für Unternehmen | QRFacile", "Dynamische QR-Codes für Unternehmen"),
    "/guides/es": ("Códigos QR dinámicos para empresas | QRFacile", "Códigos QR dinámicos para empresas"),
    "/guides/pt": ("Códigos QR dinâmicos para empresas | QRFacile", "Códigos QR dinâmicos para empresas"),
}

SALTO = {"Vai al contenuto principale": "#main-content"}
PIEDE = {"Note legali": "/legal", "Privacy Policy": "/privacy", "Cookie Policy": "/cookies", "Termini di servizio": "/terms"}
CORNICE = {**SALTO, "QRFACILE": "/", **PIEDE}
LINGUE = {"Italiano": "/guides/it", "English": "/guides/en", "Français": "/guides/fr",
          "Deutsch": "/guides/de", "Español": "/guides/es", "Português": "/guides/pt"}

SITI_ESTERNI = re.compile(r"^https://(www\.enolab\.it|gs1it\.org|codifico\.gs1it\.org|www\.snapweb\.net|eur-lex\.europa\.eu)(/|$)")


def siti_esterni(nav):
    """I siti altrui non si raggiungono: al loro posto risponde una pagina finta con lo stesso indirizzo."""
    pagina = "<!doctype html><title>Sito esterno finto</title><link rel=icon href='data:,'><h1>Sito esterno finto</h1>"
    nav.contesto.route(SITI_ESTERNI, lambda r: r.fulfill(status=200, content_type="text/html; charset=utf-8", body=pagina))


def collegamenti(page, dentro=""):
    return page.locator(f"{dentro} a[href]".strip())


def nomi(page, dentro=""):
    return collegamenti(page, dentro).evaluate_all(NOMI)


def premi(page, collegamento):
    """Preme il collegamento e restituisce la pagina che si apre, anche se e' una scheda nuova."""
    if "skipLink" in (collegamento.get_attribute("class") or ""):
        collegamento.focus()  # e' visibile solo da tastiera
        expect(collegamento).to_be_in_viewport()
        page.keyboard.press("Enter")
        return page
    if collegamento.get_attribute("target") == "_blank":
        with page.expect_popup() as attesa:
            collegamento.click()
        return attesa.value
    collegamento.click()
    return page


def assoluto(pagina, arrivo):
    if arrivo.startswith("#"):
        return BASE + pagina.split("#")[0] + arrivo
    return BASE + arrivo if arrivo.startswith("/") else arrivo


def controlla_contenuto(page, arrivo, arrivi=ARRIVI):
    """La pagina aperta e' proprio quella: titolo della scheda, titolo principale, punto della pagina."""
    percorso, _, punto = arrivo.partition("#")
    if arrivo.startswith("https://"):
        expect(page).to_have_title("Sito esterno finto")
        return
    if percorso:
        titolo, intestazione = arrivi.get(percorso) or arrivi[percorso.split("?")[0]]
        expect(page).to_have_title(titolo)
        expect(page.get_by_role("heading", level=1)).to_have_text(intestazione)
    if punto == "main-content":
        expect(page.locator("#main-content")).to_be_focused()
    elif punto:
        # Il punto puo' essere un segnaposto alto zero, che per il browser non e' mai "visibile": conta dove si trova.
        page.wait_for_function("""id => { const r = document.getElementById(id).getBoundingClientRect();
                                          return r.top > -innerHeight / 2 && r.top < innerHeight; }""", arg=punto)
        assert page.evaluate("() => scrollY") > 0, "la pagina non si e' spostata"


def posta_ammessa(nav):
    """Premere un indirizzo di posta apre il programma di posta: nel browser delle prove non c'e'."""
    nav.ammetti("richiesta esterna non riuscita: mailto:info@enolab.it?subject=QRFacile%20")


def raccogli_file(nav):
    """File scaricati, anche dalle schede nuove che il browser chiude subito."""
    scaricati = []
    nav.contesto.on("page", lambda p: p.on("download", scaricati.append))
    nav.page.on("download", scaricati.append)
    return scaricati


def attendi_file(page, scaricati, quanti=1):
    fine = time.monotonic() + 15
    while len(scaricati) < quanti and time.monotonic() < fine:
        page.wait_for_timeout(100)
    assert len(scaricati) == quanti, f"file scaricati: {len(scaricati)}"
    assert scaricati[-1].failure() is None
    with open(scaricati[-1].path(), "rb") as file:
        return file.read()
