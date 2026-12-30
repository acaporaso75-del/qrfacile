"""QR Link: contenuti, anteprime e pagina del QR aperta da chi e' gia' entrato, per i ruoli che mancavano."""
from __future__ import annotations

import re

import prova_moduli2_link
import pytest
from ambiente import BASE, SITO_FINTO
from area_g7_ruoli_a import solo
from moduli2_comuni import RUOLI, entrato
from playwright.sync_api import expect
from prova_g4_comuni import PULSANTI, campi
from prova_link import modulo_link, pubblica_link  # noqa: F401 - modulo_link accende il modulo
from prova_link_pagine import nuovo, pdf
from prova_moduli2_link import SCHEDA, accetta_se_serve, contenuto, crea
from strumenti_moduli import attendi, compila, immagine, navigazioni_chieste, riga, siti_finti

pytestmark = pytest.mark.area("g7_ruoli_a_link")

prova_m2_link_anteprime = solo(prova_moduli2_link.prova_m2_link_anteprime, "ruolo", ["studio", "collaboratore"])
prova_m2_link_contenuto_non_piu_disponibile = solo(
    prova_moduli2_link.prova_m2_link_contenuto_non_piu_disponibile, "ruolo", ["studio", "collaboratore"])


@pytest.mark.parametrize("ruolo", ["cantina", "studio", "collaboratore"])
def prova_g7_compila_il_contenuto(nav, db, ruolo):
    page = nav.page
    entrato(nav, db, ruolo)
    accetta_se_serve(page, ruolo)
    for tipo in ("link", "minipage", "pdf"):
        nuovo(page, tipo)
        with nav.controllo(SCHEDA, "Compila il contenuto", f"{tipo}: la pagina scorre fino al contenuto da compilare", ruolo):
            page.get_by_role("link", name="Compila il contenuto", exact=True).click()
            expect(page).to_have_url(re.compile(f"#link-edit-{tipo}$"))
            expect(page.locator(f"#link-edit-{tipo}")).to_be_in_viewport()


# tipo: (nome sul pulsante, campi, file da caricare, valore atteso nel contenuto salvato)
CONTENUTI = {
    "vcard": ("Biglietto da visita", {"vcard_name": "Ada Prova"}, None, ("name", "Ada Prova")),
    "wifi": ("Wi-Fi", {"wifi_ssid": "Ospiti", "wifi_security": "nopass"}, None, ("ssid", "Ospiti")),
    "review": ("Recensioni", {"review_url": f"{SITO_FINTO}/recensioni"}, None, ("url", f"{SITO_FINTO}/recensioni")),
    "whatsapp": ("WhatsApp", {"whatsapp_number": "+39 333 0000001"}, None, ("number", "393330000001")),
    "event": ("Evento", {"event_title": "Cantine aperte", "event_start": "2027-05-01T10:00"}, None, ("title", "Cantine aperte")),
    "gallery": ("Galleria foto e video", {"gallery_title": "La sala"}, ("#gl-image-1", "sala.jpg", "image/jpeg"), ("title", "La sala")),
    "pdf": ("PDF", {}, ("#pdf-file", "listino.pdf", "application/pdf"), None),
}


@pytest.mark.parametrize("ruolo", RUOLI)
def prova_g7_ogni_contenuto(nav, db, ruolo):
    """Lo stesso QR in bozza passa da un contenuto all'altro: ogni pulsante salva il suo."""
    page = nav.page
    entrato(nav, db, ruolo)
    accetta_se_serve(page, ruolo)
    numero = crea(page)
    for tipo, (nome, valori, allegato, atteso) in CONTENUTI.items():
        page.goto(f"/app/link/{numero}")
        page.locator(f"#link-edit-{tipo}").click()
        compila(page, valori)
        if allegato:
            campo, file, mime = allegato
            page.locator(campo).set_input_files({"name": file, "mimeType": mime, "buffer": pdf() if tipo == "pdf" else immagine("JPEG")})
        with nav.controllo(SCHEDA, f"Usa {nome} e salva", f"{tipo}: contenuto salvato e scelto per il QR", ruolo):
            page.get_by_role("button", name=f"Usa {nome} e salva", exact=True).click()
            expect(page.get_by_text("Contenuto salvato")).to_be_visible()
            scelto, contenuti = contenuto(db, numero)
            assert scelto == tipo and contenuti[tipo]
            if atteso:
                assert contenuti[tipo][atteso[0]] == atteso[1]


def pubblicato(nav, db, ruolo, tipo, etichetta, valori):
    """Indirizzo del QR appena pubblicato da chi e' entrato: la pagina si apre poi nello stesso browser."""
    page = nav.page
    entrato(nav, db, ruolo)
    accetta_se_serve(page, ruolo)
    numero = nuovo(page, tipo)
    compila(page, valori)
    page.get_by_role("button", name=f"Usa {etichetta} e salva", exact=True).click()
    expect(page.get_by_text("Contenuto salvato")).to_be_visible()
    pubblica_link(page)
    return f"{BASE}/d/{riga(db, numero)['slug']}"


@pytest.mark.parametrize("ruolo", RUOLI)
def prova_g7_video_della_galleria(nav, db, ruolo):
    indirizzo = pubblicato(nav, db, ruolo, "gallery", "Galleria foto e video", {
        "gallery_title": "La sala", "gallery_video_1": f"{SITO_FINTO}/sala", "gallery_video_2": f"{SITO_FINTO}/cucina"})
    aperta = nav.contesto.new_page()
    for numero, arrivo in ((1, "/sala"), (2, "/cucina")):
        with nav.controllo("/d/…", f"Guarda il video {numero}", f"apre {SITO_FINTO}{arrivo}", ruolo):
            aperta.goto(indirizzo)
            aperta.get_by_role("link", name=f"Guarda il video {numero}", exact=True).click()
            expect(aperta).to_have_url(f"{SITO_FINTO}{arrivo}")
            expect(aperta.get_by_role("heading", level=1)).to_have_text(f"Listino {arrivo}")


@pytest.mark.parametrize("ruolo", RUOLI)
def prova_g7_pulsanti_della_mini_pagina(nav, db, ruolo):
    """La pagina accetta sei pulsanti: il settimo tipo prende poi il posto dell'ultimo, con lo stesso QR."""
    page, (*primi, ultimo) = nav.page, PULSANTI
    indirizzo = pubblicato(nav, db, ruolo, "minipage", "Mini-pagina", {
        "minipage_title": "Bar Centrale", "minipage_text": "Aperti tutti i giorni", **campi(*primi)})
    siti_finti(nav.contesto, "wa.me", "www.google.com", "www.instagram.com", "www.facebook.com")
    aperta = nav.contesto.new_page()
    chieste = navigazioni_chieste(aperta)
    for tipo, (nome, _, arrivo) in PULSANTI.items():
        if tipo == ultimo:
            compila(page, campi(*primi[:-1], ultimo))
            page.get_by_role("button", name="Usa Mini-pagina e salva", exact=True).click()
            expect(page.get_by_text("Contenuto salvato")).to_be_visible()
        aperta.goto(indirizzo)
        expect(aperta.locator(".buttons a")).to_have_count(6)
        chieste.clear()
        if not arrivo.startswith("http"):  # il computer della CI non ha un telefono ne' una posta: basta la richiesta
            nav.ammetti(f"richiesta esterna non riuscita: {arrivo}")
        with nav.controllo("/d/…", nome, f"apre {arrivo}", ruolo):
            aperta.get_by_role("link", name=nome, exact=True).click()
            assert attendi(aperta, lambda: list(chieste), "il browser non ha chiesto nulla") == [arrivo]
            expect(aperta).to_have_url(arrivo if arrivo.startswith("http") else indirizzo)
