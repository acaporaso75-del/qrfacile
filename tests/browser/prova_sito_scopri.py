"""Area sito, terza parte: le nove pagine di esempio in static/scopri."""
from __future__ import annotations

import psycopg
import pytest
from ambiente import BASE
from playwright.sync_api import expect
from sito import ARRIVI, collegamenti, controlla_contenuto, nomi, premi

pytestmark = pytest.mark.area("sito_scopri")


@pytest.fixture(scope="session", autouse=True)
def registrazione_aziende_accesa(dsn):
    with psycopg.connect(dsn, autocommit=True) as db:
        db.execute("UPDATE module_switches SET enabled=TRUE WHERE key='link'")


RADICE = "/static/scopri/"
ORDINE = ("wine", "link", "marketing", "vcard", "menu", "events", "quiz", "warehouse")
# Il foglio di stile mette in maiuscolo la prima parola: qui il testo e' quello che si vede.
SCHEDE = {
    "wine": "DEMO Wine ↗ Cosa c’è nella bottiglia? La risposta è sul retro.",
    "link": "ESEMPIO Link ↗ Il catalogo cambia. Il cartellino resta.",
    "marketing": "BETA Marketing ↗ Il volantino è già in giro. Cambia l’offerta.",
    "vcard": "BETA Biglietti ↗ Una stretta di mano. Un contatto in rubrica.",
    "menu": "ESEMPIO Menù ↗ Il piatto del giorno? Cambia ogni giorno.",
    "events": "ESEMPIO Eventi ↗ Cambio di sala? Avvisa dal programma.",
    "quiz": "ESEMPIO Quiz ↗ Lo sai o lo indovini? Prova una domanda.",
    "warehouse": "ESEMPIO Magazzino ↗ Dove sono i ricambi? Scaffale B, ripiano 3.",
}
GUIDA = {"index": "/guides/it", "wine": "/guides/it/etichette-vino", "link": "/guides/it/catalogo", "marketing": "/guides/it/coupon",
         "vcard": "/guides/it/biglietti", "menu": "/guides/it/menu", "events": "/guides/it/eventi",
         "quiz": "/guides/it/quiz", "warehouse": "/guides/it/magazzino"}
TITOLI_GUIDE = {
    "/guides/it/etichette-vino": "Etichette digitali per il vino", "/guides/it/catalogo": "QR dinamico per cataloghi",
    "/guides/it/coupon": "Coupon e promozioni con QR", "/guides/it/biglietti": "SmartCard, biglietto da visita digitale",
    "/guides/it/menu": "Menù digitale con QR per ristoranti", "/guides/it/eventi": "Programma eventi tramite QR",
    "/guides/it/quiz": "Quiz interattivi con QR", "/guides/it/magazzino": "QR per scaffali e magazzino",
}
APRI_WINE = "/login?next=/app/modules/wine/activate"
PRINCIPALE = {"wine": ("Vedi la demo Wine →", "/demo/public-label"), "vcard": ("Accedi ai Biglietti →", "/login?next=/app/business-cards"),
              "marketing": ("Accedi a Marketing →", "/login?next=/app/marketing")}
# Con Marketing acceso la home si apre con la sua presentazione.
ARRIVI_QUI = {**ARRIVI, "/": (ARRIVI["/"][0], "Un solo QR.Cambia offerta quando vuoi."),
              **{p: (f"{t} | QRFacile", t) for p, t in TITOLI_GUIDE.items()}}


def voci(nome):
    comuni = {"QRFacile": "/", "Tutti i moduli": f"{RADICE}index.html", "Accedi": "/login", "Guida in sei lingue →": GUIDA[nome],
              "Assistenza": "/support", "Privacy": "/privacy", "Condizioni": "/terms"}
    if nome == "index":
        return comuni | {SCHEDE[k]: f"{RADICE}{k}.html" for k in ORDINE}
    posto = ORDINE.index(nome)
    vicine = [ORDINE[(posto + n) % len(ORDINE)] for n in range(1, 5)]
    testo, arrivo = PRINCIPALE.get(nome, ("Chiedi informazioni →", "/support"))
    if nome == "wine":
        comuni |= {"Accedi": APRI_WINE, "Apri QRFacile Wine →": APRI_WINE}
    if nome == "vcard":
        comuni["Scopri come registrarti"] = "/register-business"
    return comuni | {testo: arrivo} | {SCHEDE[k]: f"{RADICE}{k}.html" for k in vicine}


@pytest.mark.parametrize("nome_pagina", ("index", *ORDINE))
def prova_collegamenti(nav, nome_pagina):
    page, attese, pagina = nav.page, voci(nome_pagina), f"{RADICE}{nome_pagina}.html"
    page.goto(pagina)
    trovati = nomi(page)
    assert set(trovati) == set(attese), f"collegamenti diversi: {set(trovati) ^ set(attese)}"
    for indice, nome in enumerate(trovati):
        arrivo = attese[nome]
        with nav.controllo(pagina, nome, f"apre {arrivo}", "visitatore"):
            page.goto(pagina)
            premi(page, collegamenti(page).nth(indice))
            expect(page).to_have_url(BASE + arrivo)
            if arrivo == "/register-business":
                expect(page).to_have_title("QRFACILE · Registrazione aziende")
                expect(page.get_by_label("Nome dell'attività o tuo nome")).to_be_visible()
            else:
                controlla_contenuto(page, arrivo, ARRIVI_QUI)


@pytest.mark.parametrize("nome_pagina", ORDINE)
def prova_domanda_e_immagini(nav, nome_pagina):
    page, pagina = nav.page, f"{RADICE}{nome_pagina}.html"
    page.goto(pagina)
    domanda = page.locator("details summary")
    testo = domanda.inner_text().strip()
    with nav.controllo(pagina, testo, "la domanda apre e richiude la risposta; tutte le immagini si vedono", "visitatore"):
        risposta = page.locator("details p")
        expect(risposta).to_be_hidden()
        domanda.click()
        expect(risposta).to_be_visible()
        assert len(risposta.inner_text()) > 40
        domanda.click()
        expect(risposta).to_be_hidden()
        page.wait_for_function("() => [...document.images].every(i => i.complete && i.naturalWidth > 0)")
