"""QR Link acceso: collegamenti, anteprime delle bozze, Wi-Fi e pagine aperte da chi scansiona."""
from __future__ import annotations

import io
import re

import pytest
from ambiente import BASE, SITO_FINTO
from PIL import Image
from playwright.sync_api import expect
from prova_link import accetta, azienda, crea_qr, entra_nel_modulo, modulo_link, pubblica_link, qr  # noqa: F401 - fixture comprese
from strumenti import leggi_qr, scarica
from strumenti_moduli import attendi, immagine, larghezza_in_piu

pytestmark = pytest.mark.area("link_pagine")
PAGINE = {"Termini di servizio": ("/terms", "QRFACILE · Termini di servizio"),
          "informativa privacy": ("/privacy", "QRFACILE · Privacy Policy")}


def prova_registrazione_collegamenti(nav):
    page = nav.page
    for nome, (percorso, titolo) in PAGINE.items():
        with nav.controllo("/register-business", nome, f"si apre {percorso} in un'altra scheda", "visitatore"):
            page.goto("/register-business")
            with nav.contesto.expect_page() as nuova:
                page.locator("#main-content").get_by_role("link", name=nome, exact=True).click()
            expect(nuova.value).to_have_url(f"{BASE}{percorso}")
            expect(nuova.value).to_have_title(titolo)
            nuova.value.close()
    for nome, percorso, titolo in (("Registrati come cantina", "/register-winery", "QRFACILE · Registrazione Cantina"),
                                   ("Accedi", "/login", "QRFACILE · Accedi")):
        with nav.controllo("/register-business", nome, f"si apre {percorso}", "visitatore"):
            page.goto("/register-business")
            page.get_by_role("link", name=nome, exact=True).click()
            expect(page).to_have_url(f"{BASE}{percorso}")
            expect(page).to_have_title(titolo)


def prova_condizioni_ed_elenco(nav, db, azienda):  # noqa: F811
    page = nav.page
    nav.entra(azienda["email"], azienda["parola"])
    page.wait_for_url(re.compile("/app/"))
    for nome, (percorso, titolo) in PAGINE.items():
        with nav.controllo("/app/link", nome, f"si apre {percorso} in un'altra scheda", "business"):
            page.goto("/app/link")
            with nav.contesto.expect_page() as nuova:
                page.locator("#main-content").get_by_role("link", name=nome, exact=True).click()
            expect(nuova.value).to_have_url(f"{BASE}{percorso}")
            expect(nuova.value).to_have_title(titolo)
            nuova.value.close()
    accetta(page)
    with nav.controllo("/app/link", "Crea un QR", "si apre il modulo del nuovo QR", "business"):
        page.get_by_role("link", name="Crea un QR", exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/link/new")
        expect(page.get_by_label("Nome del QR (lo vedi solo tu)")).to_be_visible()
    numero = crea_qr(page, f"{SITO_FINTO}/estate")
    with nav.controllo("/app/link/…", "Torna ai miei QR", "elenco con il QR creato", "business"):
        page.get_by_role("link", name="Torna ai miei QR", exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/link")
        expect(page.get_by_role("link", name="Listino del bar", exact=True)).to_be_visible()
    with nav.controllo("/app/link", "Listino del bar", "si apre quel QR", "business"):
        page.get_by_role("link", name="Listino del bar", exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/link/{numero}")
        expect(page.get_by_label("Indirizzo a cui porta il QR")).to_have_value(f"{SITO_FINTO}/estate")
    db.execute("UPDATE qr_items SET title='' WHERE id=%s", (numero,))
    with nav.controllo("/app/link", "QR senza nome", "un QR senza nome si apre lo stesso", "business"):
        page.goto("/app/link")
        page.get_by_role("link", name="QR senza nome", exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/link/{numero}")
        expect(page.get_by_role("heading", name="QR senza nome", exact=True)).to_be_visible()


def nuovo(page, tipo):
    page.goto("/app/link/new")
    page.get_by_label("Nome del QR (lo vedi solo tu)").fill(f"Prova {tipo}")
    page.locator(f"#kind-{tipo}").check()
    page.get_by_role("button", name="Crea il QR").click()
    expect(page).to_have_url(re.compile(r"/app/link/\d+$"))
    return int(page.url.rsplit("/", 1)[1])


@pytest.mark.parametrize("tipo", ["link", "minipage", "pdf"])
def prova_compila_il_contenuto(nav, azienda, tipo):  # noqa: F811
    page = nav.page
    entra_nel_modulo(nav, azienda)
    nuovo(page, tipo)
    with nav.controllo("/app/link/…", "Compila il contenuto", f"{tipo}: la pagina scorre fino al contenuto da compilare", "business"):
        page.get_by_role("link", name="Compila il contenuto", exact=True).click()
        expect(page).to_have_url(re.compile(f"#link-edit-{tipo}$"))
        expect(page.locator(f"#link-edit-{tipo}")).to_be_in_viewport()


def pdf():
    dati = io.BytesIO()
    Image.new("RGB", (300, 400), "white").save(dati, "PDF")
    return dati.getvalue()


def prova_anteprime_delle_bozze(nav, db, azienda):  # noqa: F811
    page = nav.page
    entra_nel_modulo(nav, azienda)
    crea_qr(page, f"{SITO_FINTO}/estate")
    with nav.controllo("/app/link/…", "Apri il link salvato", "si apre la destinazione senza contare una scansione", "business"):
        with nav.contesto.expect_page() as nuova:
            page.get_by_role("link", name="Apri il link salvato", exact=True).click()
        expect(nuova.value.get_by_role("heading", level=1)).to_have_text("Listino /estate")
        nuova.value.close()
    numero = nuovo(page, "minipage")
    page.locator("#mp-title").fill("Bar <Centrale>")
    page.locator("#mp-text").fill("Aperti tutti i giorni")
    page.get_by_role("button", name="Usa Mini-pagina e salva").click()
    with nav.controllo("/app/link/…", "Anteprima della mini-pagina", "pagina privata con i testi salvati", "business"):
        with nav.contesto.expect_page() as nuova:
            page.get_by_role("link", name="Anteprima della mini-pagina", exact=True).click()
        expect(nuova.value.get_by_role("heading", level=1)).to_have_text("Bar <Centrale>")
        assert larghezza_in_piu(nav, nuova.value) == 0
    with nav.controllo("/app/link/…/preview", "Torna alla bozza", "dall'anteprima si torna al QR", "business"):
        nuova.value.get_by_role("link", name="Torna alla bozza", exact=True).click()
        expect(nuova.value).to_have_url(f"{BASE}/app/link/{numero}")
        expect(nuova.value.locator("#mp-title")).to_have_value("Bar <Centrale>")
        nuova.value.close()
    nuovo(page, "gallery")
    page.locator('[name="gallery_title"]').fill("La sala")
    page.locator("#gl-image-1").set_input_files({"name": "sala.jpg", "mimeType": "image/jpeg", "buffer": immagine("JPEG")})
    page.get_by_role("button", name="Usa Galleria foto e video e salva").click()
    with nav.controllo("/app/link/…", "Anteprima della galleria", "pagina privata con la foto caricata", "business"):
        with nav.contesto.expect_page() as nuova:
            page.get_by_role("link", name="Anteprima della galleria", exact=True).click()
        expect(nuova.value.get_by_role("heading", level=1)).to_have_text("La sala")
        attendi(nuova.value, lambda: nuova.value.locator("img").evaluate_all("i => i.length === 1 && i[0].naturalWidth > 0"), "foto non visibile")
        expect(nuova.value.locator("img")).to_have_count(1)
        nuova.value.close()


def prova_anteprima_del_pdf(nav, azienda):  # noqa: F811
    page = nav.page
    entra_nel_modulo(nav, azienda)
    numero, documento = nuovo(page, "pdf"), pdf()
    page.locator("#pdf-file").set_input_files({"name": "listino.pdf", "mimeType": "application/pdf", "buffer": documento})
    page.get_by_role("button", name="Usa PDF e salva").click()
    with nav.controllo("/app/link/…", "Anteprima del PDF", "si apre il PDF caricato", "business"):
        with nav.contesto.expect_event("response", lambda r: r.url.endswith("/preview.pdf")) as risposta:
            page.get_by_role("link", name="Anteprima del PDF", exact=True).click()
        assert risposta.value.headers["content-type"].startswith("application/pdf")
        corpo = nav.contesto.request.get(f"{BASE}/app/link/{numero}/preview.pdf").body()
        assert corpo == documento


def prova_wifi_e_scansione(nav, db, azienda):  # noqa: F811
    page = nav.page
    entra_nel_modulo(nav, azienda)
    numero = nuovo(page, "wifi")
    page.locator('[name="wifi_ssid"]').fill("Bar;Ospiti")
    page.locator('[name="wifi_password"]').fill("benvenuti2027")
    page.get_by_role("button", name="Usa Wi-Fi e salva").click()
    with nav.controllo("/app/link/…", "QR Wi-Fi diretto (si collega da solo, non modificabile)", "QR con rete e password scritte", "business"):
        nome, dati = scarica(page, page.get_by_role("link", name="QR Wi-Fi diretto (si collega da solo, non modificabile)", exact=True))
        letto = leggi_qr(Image.open(io.BytesIO(dati)))
        assert nome.endswith(".png") and letto.startswith("WIFI:")
        assert r"S:Bar\;Ospiti;" in letto and "P:benvenuti2027;" in letto
    pubblica_link(page)
    slug = qr(db, numero)["slug"]
    with nav.controllo("/app/link/…", "Prova il QR", "si apre la pagina del QR", "business"):
        with nav.contesto.expect_page() as nuova:
            page.get_by_role("link", name="Prova il QR", exact=True).click()
        expect(nuova.value).to_have_url(f"{BASE}/d/{slug}")
        expect(nuova.value.get_by_text("benvenuti2027")).to_be_visible()
        nuova.value.close()
    telefono = nav.nuovo_contesto().new_page()
    for stato, codice in (("attivo", slug), ("inesistente", "NESSUNQR")):
        with nav.controllo("/d/…", "Segnala contenuto", f"QR {stato}: si apre la segnalazione di quel QR", "visitatore"):
            nav.ammetti("status of 404")
            telefono.goto(f"/d/{codice}")
            telefono.get_by_role("link", name="Segnala contenuto", exact=True).click()
            expect(telefono).to_have_url(f"{BASE}/segnala/{codice}")
            expect(telefono.get_by_role("heading", level=1)).to_have_text("Segnala un contenuto")
            expect(telefono.get_by_text(codice)).to_be_visible()
