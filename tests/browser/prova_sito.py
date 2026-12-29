"""Area sito: home, vetrine dei moduli, prezzi, guida e demo come le vede un visitatore, con i moduli spenti."""
from __future__ import annotations

import re

import pypdfium2
import pytest
from ambiente import BASE
from playwright.sync_api import expect
from sito import (ARRIVI, CORNICE, LINGUE, PIEDE, assoluto, attendi_file, collegamenti, controlla_contenuto, nomi, premi,
                  raccogli_file, siti_esterni)

pytestmark = pytest.mark.area("sito")

ACCOUNT = {"Accedi": "/login", "Registrati come Cantina": "/register-winery", "Registrati come Studio Grafico": "/register-studio"}
VETRINA = {**CORNICE, "Torna ai moduli": "/#moduli", "Accedi": "/login", "Richiedi informazioni": "/support"}
PDF = {"manuale_cantina.pdf": "Manuale Cantina", "manuale_studio.pdf": "Manuale Studio Grafico",
       "manuale_qr_stampa.pdf": "Guida QR e Stampa"}

APRI_WINE = "/login?next=/app/modules/wine/activate"  # al visitatore si chiede di entrare, poi si va ai vini

VOCI = {
    "/": {**CORNICE, **LINGUE, "Prezzi": "/pricing", "Accedi": "/login", "Scegli il tuo QR": "#scegli",
          "Apri QRFacile Wine": APRI_WINE, "Registra una cantina": "/register-winery", "Scopri Wine": "/wine", "Scopri Link": "/link", "Scopri Menu": "/menu",
          "Scopri Quiz e formazione": "/quiz", "Scopri Magazzino": "/warehouse", "Scopri Eventi": "/events",
          "Scopri gli otto moduli QRFacile": "/static/scopri/index.html"},
    "/wine": {**PIEDE, "Vai al contenuto principale": "#main-content", "QRFACILE": "/", "Demo Wine": "/demo/public-label",
              "Vedi demo": "/demo/public-label", "Apri QRFacile Wine": APRI_WINE, "Studi Grafici": "/register-studio",
              "Registrati come Cantina": "/register-winery", "Registrati come Studio": "/register-studio",
              "Vedi i prezzi di Wine": "/pricing"},
    "/pricing": {**CORNICE, **ACCOUNT, "Inizia gratis": "/register-winery", "condizioni di acquisto": "/terms",
                 "richiedi preventivo": "/support", "richiedi un preventivo": "/support", "Scopri di più": "/register-winery"},
    "/link": VETRINA, "/menu": VETRINA, "/quiz": VETRINA, "/warehouse": VETRINA, "/events": VETRINA,
    "/guide": {**CORNICE, "Home": "/", "Prezzi": "/pricing", "Supporto": "/support", "Accedi": "/login",
               "Inizia gratis": "/register-winery", "Scarica PDF": "pdf"},
    "/demo/public-label": {"QRFACILE Demo pagina QR": "/", "← Torna alla home": "/", "Inizia gratis": "/register-winery",
                           "Sono una Cantina": "/register-winery", "Sono uno Studio Grafico": "/register-studio",
                           "Prezzi": "/pricing"},
    "/register-interest": {"Scrivi all’assistenza": "/support", "Accedi": "/login", "Torna alla home": "/"},
}


@pytest.mark.parametrize("pagina", VOCI)
def prova_collegamenti(nav, pagina):
    """Ogni collegamento della pagina, uno per uno; un collegamento non previsto fa fallire la prova."""
    page, voci = nav.page, VOCI[pagina]
    siti_esterni(nav)
    page.goto(pagina)
    trovati = nomi(page)
    assert set(trovati) == set(voci), f"collegamenti diversi: {set(trovati) ^ set(voci)}"
    for indice, nome in enumerate(trovati):
        arrivo = voci[nome]
        if arrivo == "pdf":
            continue
        with nav.controllo(pagina, nome, f"apre {arrivo}", "visitatore"):
            page.goto(pagina)
            aperta = premi(page, collegamenti(page).nth(indice))
            expect(aperta).to_have_url(assoluto(pagina, arrivo))
            controlla_contenuto(aperta, arrivo)


@pytest.mark.parametrize("file", PDF)
def prova_manuali_pdf(nav, file):
    page, scaricati = nav.page, raccogli_file(nav)
    page.goto("/guide")
    with nav.controllo("/guide", "Scarica PDF", f"{file}: PDF valido con il manuale giusto", "visitatore"):
        page.locator(f'a[href="/static/manuali/{file}"]').click()
        dati = attendi_file(page, scaricati)
        documento = pypdfium2.PdfDocument(dati)
        assert len(documento) > 1
        assert PDF[file] in documento[0].get_textpage().get_text_range()
        documento.close()


def prova_richiesta_accesso_horeca(nav):
    page = nav.page
    with nav.controllo("/register-interest", "Torna alla home", "la variante HoReCa si apre e riporta alla home", "visitatore"):
        page.goto("/register-interest?type=horeca")
        expect(page.get_by_text("Richiesta accesso – HoReCa (ristorante/pub/hotel)")).to_be_visible()
        page.get_by_role("link", name="Torna alla home").click()
        expect(page).to_have_url(f"{BASE}/")
        controlla_contenuto(page, "/")


def prova_indietro_e_doppio_clic(nav):
    page = nav.page
    with nav.controllo("/", "Prezzi", "il tasto Indietro riporta alla home, Avanti di nuovo ai prezzi", "visitatore"):
        page.goto("/")
        page.get_by_role("link", name="Prezzi", exact=True).click()
        expect(page).to_have_url(f"{BASE}/pricing")
        page.go_back()
        controlla_contenuto(page, "/")
        page.go_forward()
        controlla_contenuto(page, "/pricing")
    with nav.controllo("/", "Scopri Wine", "il doppio clic apre una volta sola la pagina Wine", "visitatore"):
        page.goto("/")
        page.get_by_role("link", name="Scopri Wine", exact=True).dblclick()
        expect(page).to_have_url(f"{BASE}/wine")
        controlla_contenuto(page, "/wine")


def prova_pagina_inesistente(nav):
    page = nav.page
    nav.ammetti("404")
    with nav.controllo("/pagina-che-non-esiste", "Assistenza", "messaggio chiaro e collegamento al supporto", "visitatore"):
        page.goto("/")
        assert page.goto("/guides/it/non-esiste").status == 404
        expect(page.get_by_role("heading", level=1)).to_have_text("Pagina non trovata")
        page.get_by_role("link", name="Assistenza").click()
        expect(page).to_have_url(f"{BASE}/support")
        controlla_contenuto(page, "/support")
    with nav.controllo("/pagina-che-non-esiste", "Torna indietro", "torna alla pagina di prima", "visitatore"):
        page.goto("/wine")
        page.goto("/guides/it/non-esiste")
        page.get_by_role("link", name="Torna indietro").click()
        expect(page).to_have_url(f"{BASE}/wine")
        controlla_contenuto(page, "/wine")


def prova_acquisto_senza_conferma(nav, db):
    """Chi non spunta la conferma fiscale resta sulla pagina: nessun ordine, nessuna uscita verso PayPal."""
    page = nav.page
    with nav.controllo("/pricing", "Acquista", "senza la conferma obbligatoria non parte nulla", "visitatore"):
        prima = db.execute("SELECT count(*) AS n FROM orders").fetchone()["n"]
        page.goto("/pricing")
        page.locator("[data-paypal-submit]").first.click()
        casella = page.locator("input[name=fiscal_confirmation]").first
        assert casella.evaluate("e => e.validity.valueMissing")
        expect(page).to_have_url(f"{BASE}/pricing")
        assert db.execute("SELECT count(*) AS n FROM orders").fetchone()["n"] == prima


def prova_menu_qr_link_con_modulo_spento(nav, cantina):
    page = nav.page
    nav.entra(cantina["email"], cantina["parola"])
    expect(page).to_have_url(re.compile("/app/dashboard"))
    with nav.controllo("/app/dashboard", "🔗 QR Link 3 gratuiti", "con il modulo spento si apre la pagina QR Link di base",
                       destinazione="/app/new-external"):
        page.locator(".sidebar .nav a", has_text="QR Link").click()
        expect(page).to_have_url(f"{BASE}/app/new-external")
        expect(page.locator(".h1", has_text="QR Link")).to_be_visible()
        expect(page.get_by_label("Indirizzo a cui porta il QR")).to_be_visible()


def prova_mappa_del_sito(nav):
    """Le pagine dichiarate ai motori di ricerca esistono e hanno il titolo giusto."""
    page = nav.page
    with nav.controllo("/sitemap.xml", "indirizzi della mappa", "ogni pagina risponde e ha un titolo proprio", "visitatore"):
        indirizzi = re.findall("<loc>https://www.qrfacile.it(.*?)</loc>", page.request.get("/sitemap.xml").text())
        assert len(indirizzi) > 60 and len(set(indirizzi)) == len(indirizzi)
        rotti = [i for i in indirizzi if page.request.get(i).status != 200]
        assert not rotti, rotti
        assert set(ARRIVI) - set(indirizzi) == {"/link", "/menu", "/quiz", "/warehouse", "/events", "/guide", "/demo/public-label",
                                                "/login", "/forgot-password", "/register-winery", "/register-studio"}
