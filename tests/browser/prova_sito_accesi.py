"""Area sito, quinta parte: il sito pubblico con tutti i moduli accesi, la galleria e i collegamenti rotti."""
from __future__ import annotations

import re
from html import unescape
from urllib.parse import urljoin, urlsplit

import psycopg
import pytest
from ambiente import BASE
from playwright.sync_api import expect
from sito import ARRIVI, CORNICE, LINGUE, assoluto, collegamenti, controlla_contenuto, nomi, premi

pytestmark = pytest.mark.area("sito_accesi")


@pytest.fixture(scope="session", autouse=True)
def moduli_accesi(dsn):
    with psycopg.connect(dsn, autocommit=True) as db:
        db.execute("UPDATE module_switches SET enabled=TRUE")


ARRIVI_QUI = {
    **ARRIVI,
    "/": (ARRIVI["/"][0], "La tua foto profilo diventa il tuo biglietto da visita."),
    "/pricing": ("Prezzi QRFacile Wine e Link | Crediti per QR dinamici", ARRIVI["/pricing"][1]),
}
REGISTRA_LINK = "/register-business"
APRI_WINE = "/login?next=/app/modules/wine/activate"
VOCI = {
    "/": {**CORNICE, **LINGUE, "Prezzi": "/pricing", "Accedi": "/login", "Scegli il tuo QR": "#scegli",
          "Prova gratis per 90 giorni →": "/login?next=/app/business-cards", "Registrati gratis": REGISTRA_LINK,
          "Prova Marketing gratis →": "/login?next=/app/marketing",
          "QRFacile Wine": "/wine", "Tutti i moduli": "#mktModules", "Apri QRFacile Wine": APRI_WINE,
          "Registra una cantina": "/register-winery", "Scopri Wine": "/wine",
          "Inizia": REGISTRA_LINK, "Apri Menu": "/login?next=/app/menu", "Apri Quiz e formazione": "/login?next=/app/quiz",
          "Apri Magazzino": "/login?next=/app/warehouse", "Apri Eventi": "/login?next=/app/events",
          "Scopri gli otto moduli QRFacile": "/static/scopri/index.html"},
    "/link": {**CORNICE, "Accedi": "/login", "Registrati": REGISTRA_LINK, "Crea il tuo account gratuito": REGISTRA_LINK,
              "Prezzi": "/pricing"},
    "/pricing": {**CORNICE, "Accedi": "/login", "Registrati come Cantina": "/register-winery",
                 "Registrati come Studio Grafico": "/register-studio", "Inizia gratis": "/register-winery",
                 "condizioni di acquisto": "/terms", "richiedi preventivo": "/support", "richiedi un preventivo": "/support",
                 "Crea un account QRFacile Link": REGISTRA_LINK, "Scopri di più": "/register-winery"},
}


def controlla(page, arrivo):
    if arrivo == REGISTRA_LINK:
        expect(page).to_have_title("QRFACILE · Registrazione aziende")
        expect(page.get_by_label("Nome dell'attività o tuo nome")).to_be_visible()
    else:
        controlla_contenuto(page, arrivo, ARRIVI_QUI)


@pytest.mark.parametrize("pagina", VOCI)
def prova_collegamenti(nav, pagina):
    page, voci = nav.page, VOCI[pagina]
    page.goto(pagina)
    trovati = nomi(page)
    assert set(trovati) == set(voci), f"collegamenti diversi: {set(trovati) ^ set(voci)}"
    for indice, nome in enumerate(trovati):
        arrivo = voci[nome]
        with nav.controllo(pagina, nome, f"apre {arrivo}", "visitatore"):
            page.goto(pagina)
            premi(page, collegamenti(page).nth(indice))
            if arrivo == "/login?next=/app/business-cards":  # il punto della pagina resta nell'indirizzo del browser
                expect(page).to_have_url(re.compile(re.escape(BASE + arrivo) + "(#smartcard)?$"))
            else:
                expect(page).to_have_url(assoluto(pagina, arrivo))
            controlla(page, arrivo)


DOPO_ACCESSO = {
    "Prova gratis per 90 giorni →": ("/app/business-cards", "Biglietti da visita digitali"),
    "Prova Marketing gratis →": ("/app/marketing", "QRFacile Marketing"),
    "Apri Menu": ("/app/menu", "Centro moduli"),
}


@pytest.mark.parametrize("nome", DOPO_ACCESSO)
def prova_dal_sito_al_modulo(nav, cantina, nome):
    page, (arrivo, testo) = nav.page, DOPO_ACCESSO[nome]
    with nav.controllo("/", nome, f"dopo l'accesso si arriva a {arrivo}", "visitatore"):
        page.goto("/")
        page.get_by_role("link", name=nome, exact=True).click()
        page.get_by_label("Email", exact=True).fill(cantina["email"])
        page.get_by_label("Password", exact=True).fill(cantina["parola"])
        page.get_by_role("button", name="Entra", exact=True).click()
        expect(page).to_have_url(re.compile(re.escape(BASE + arrivo) + "(#smartcard)?$"))
        expect(page.locator("body")).to_contain_text(testo)


@pytest.mark.parametrize("modulo", ["menu", "quiz", "warehouse", "events"])
def prova_vetrina_di_un_modulo_acceso(nav, modulo):
    page = nav.page
    with nav.controllo(f"/{modulo}", "indirizzo diretto", "porta al modulo, che chiede di accedere", "visitatore"):
        page.goto(f"/{modulo}")
        expect(page).to_have_url(f"{BASE}/login?next=/app/{modulo}")
        controlla(page, "/login")


# --- galleria degli otto moduli ---------------------------------------------------------------
# In questo ambiente la home non la mostra: serve APP_ENV di staging o di produzione, che le prove non possono usare.
# Qui la pagina e' costruita dalla funzione vera dell'app e servita dalla prova; i collegamenti aprono l'app vera.
GALLERIA = {
    "wine": ("Wine", "Dalla bottiglia alla scheda del vino", {
        "Apri QRFacile Wine →": APRI_WINE, "Registra una cantina": "/register-winery", "Prezzi e crediti": "/pricing"}),
    "link": ("Link", "Il catalogo cambia, il QR resta", {"Crea un QR Link →": REGISTRA_LINK, "Prezzi e crediti": "/pricing"}),
    "marketing": ("Marketing", "Un buono per tornare in cantina", {"Apri Marketing →": "/login?next=/app/marketing"}),
    "vcard": ("Biglietti", "Dal biglietto alla rubrica", {
        "Apri Biglietti →": "/login?next=/app/business-cards", "Registrati come azienda o professionista": REGISTRA_LINK,
        "Registrati come cantina": "/register-winery", "come studio": "/register-studio"}),
    "menu": ("Menù", "Il piatto del giorno è già in tavola", {"Apri Menù →": "/login?next=/app/menu"}),
    "events": ("Eventi", "Tutto il programma in tasca", {"Apri Eventi →": "/login?next=/app/events"}),
    "quiz": ("Quiz", "Una sfida tra i calici", {"Apri Quiz →": "/login?next=/app/quiz"}),
    "warehouse": ("Magazzino", "Dove sono i tappi?", {"Apri Magazzino →": "/login?next=/app/warehouse"}),
}
AZIENDALI = {"Crea un account aziendale": REGISTRA_LINK, "Centro Moduli": "/login?next=/app/start"}


@pytest.mark.parametrize("chiave", GALLERIA)
def prova_galleria(nav, chiave):
    from qrfacile_app.showcase import gallery
    from qrfacile_app.ui_shell import page_public

    page, (etichetta, titolo, voci) = nav.page, GALLERIA[chiave]
    if chiave in ("marketing", "menu", "events", "quiz", "warehouse"):
        voci = {**voci, **AZIENDALI}
    altra = "link" if chiave == "wine" else "wine"
    html = page_public(title="Galleria", subtitle="Home", body_html=gallery(altra, "28/03/2027 alle 10:00"), wide_layout=True)
    page.route(f"{BASE}/?galleria", lambda r: r.fulfill(status=200, content_type="text/html; charset=utf-8", body=html))
    pannello = page.locator(f"#sample-{chiave}")

    def scegli():
        page.goto("/?galleria")
        expect(page.locator(f"#sample-{altra}")).to_be_visible()
        expect(pannello).to_be_hidden()
        page.locator(".q8pick label", has=page.locator(f"input[value={chiave}]")).click()
        expect(pannello).to_be_visible()
        expect(page.locator(f"#sample-{altra}")).to_be_hidden()

    scegli()
    expect(pannello.get_by_role("heading", level=2)).to_have_text(titolo)
    expect(page.locator(f"input[value={chiave}]")).to_be_checked()
    trovati = nomi(page, f"#sample-{chiave}")
    assert set(trovati) == set(voci), f"{etichetta}: {set(trovati) ^ set(voci)}"
    for nome in trovati:
        arrivo = voci[nome]
        with nav.controllo("/", nome, f"galleria servita dalla prova, modulo {chiave}: apre {arrivo}", "visitatore"):
            scegli()
            pannello.get_by_role("link", name=nome, exact=True).click()
            expect(page).to_have_url(BASE + arrivo)
            controlla(page, arrivo)


# --- collegamenti interni ---------------------------------------------------------------------
PARTENZE = ("/", "/wine", "/pricing", "/link", "/menu", "/guide", "/demo/public-label", "/register-interest", "/login",
            "/forgot-password", "/register-winery", "/register-studio", "/register-business", "/robots.txt")


def prova_nessun_collegamento_interno_rotto(nav):
    """Segue tutti i collegamenti, le immagini e i fogli di stile interni a partire dalle pagine pubbliche."""
    page = nav.page
    with nav.controllo("tutte le pagine pubbliche", "collegamenti interni", "nessun indirizzo rotto e nessuna ancora mancante", "visitatore"):
        mappa = re.findall("<loc>https://www.qrfacile.it(.*?)</loc>", page.request.get("/sitemap.xml").text())
        da_aprire, chi, punti, ancore, rotti = [*PARTENZE, *mappa], {}, {}, [], []
        viste = set()
        while da_aprire:
            indirizzo = da_aprire.pop()
            if indirizzo in viste:
                continue
            viste.add(indirizzo)
            risposta = page.request.get(indirizzo)
            if risposta.status != 200:
                rotti.append(f"{risposta.status} {indirizzo} (da {chi.get(indirizzo, 'partenza')})")
                continue
            if "text/html" not in risposta.headers.get("content-type", ""):
                continue
            testo = risposta.text()
            punti[indirizzo] = set(re.findall(r"""\sid=["']([^"']+)["']""", testo))
            for valore in re.findall(r"""<(?:a|img|link|script|source|iframe|form)\b[^>]*?\s(?:href|src|action)=["']([^"']+)["']""", testo):
                parti = urlsplit(urljoin(BASE + indirizzo, unescape(valore)))
                if f"{parti.scheme}://{parti.netloc}" != BASE or parti.path.startswith("/paypal/"):
                    continue
                arrivo = parti.path + (f"?{parti.query}" if parti.query else "")
                chi.setdefault(arrivo, indirizzo)
                da_aprire.append(arrivo)
                if parti.fragment:
                    ancore.append((indirizzo, arrivo, parti.fragment))
        mancanti = [a for a in ancore if a[1] in punti and a[2] not in punti[a[1]] and a[1] != "/app/business-cards"]
        assert len(punti) > 80, f"pagine lette: {len(punti)}"
        assert not rotti and not mancanti, f"rotti: {rotti}; ancore mancanti: {mancanti}"
