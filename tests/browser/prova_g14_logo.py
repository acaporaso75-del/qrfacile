"""Logo della cantina: caricamento riuscito, poi file sbagliati con un messaggio che dice cosa fare e il logo che resta."""
from __future__ import annotations

import pytest
from aiuti_etichette import entra
from area_g8_vista_altre import misura_vista
from PIL import Image
from playwright.sync_api import expect
from prova_g5_admin_cantina import nello_schermo
from prova_primo_qr import figura

pytestmark = pytest.mark.area("g14_logo")
PAGINA = "/app/winery/logo"


def prova_g14_logo(nav, db, app, cantina):
    page = nav.page
    misura_vista(nav)
    entra(nav, cantina)
    page.goto(PAGINA)

    def nel_database():
        return db.execute("SELECT logo_path FROM wineries WHERE id=%s", (cantina["cantina_id"],)).fetchone()["logo_path"]

    def file_del_logo():
        return {f.name: f.read_bytes() for f in app.glob(f"logo_winery_{cantina['cantina_id']}_*")}

    def carica_logo(nome, tipo, contenuto):
        page.get_by_label("File logo").set_input_files({"name": nome, "mimeType": tipo, "buffer": contenuto})
        page.get_by_role("button", name="Salva logo").click()

    def anteprima_logo(percorso):
        immagine = page.get_by_alt_text("Logo cantina")
        expect(immagine).to_have_attribute("src", f"/uploads/{percorso}")
        page.wait_for_function("e => e.complete && e.naturalWidth > 0", arg=immagine.element_handle())

    with nav.controllo(PAGINA, "Salva logo", "logo salvato con la miniatura e anteprima visibile"):
        carica_logo("logo.png", "image/png", figura("PNG", "#1f4d3a"))
        expect(page.get_by_text("Logo cantina aggiornato")).to_be_visible()
        primo = nel_database()
        anteprima_logo(primo)
        prima = file_del_logo()
        assert set(prima) == {primo, primo.removesuffix(".png") + "_thumb.webp"}
        with Image.open(app / primo) as salvato:
            assert salvato.format == "PNG"
        nello_schermo(page)
    for nome, tipo, contenuto, attesi in (
        ("logo.gif", "image/gif", figura("GIF", "#1f4d3a"), ("Logo non valido", "PNG, JPG o WebP")),
        ("pesante.png", "image/png", figura("PNG", "#1f4d3a") + b"0" * (5 * 1024 * 1024), ("troppo grande", "5 MB")),
    ):
        with nav.controllo(PAGINA, "Salva logo", f"{nome}: il messaggio dice cosa fare e il logo di prima resta"):
            carica_logo(nome, tipo, contenuto)
            for parole in attesi:
                expect(page.get_by_role("alert")).to_contain_text(parole)
            assert nel_database() == primo and file_del_logo() == prima
            anteprima_logo(primo)
            nello_schermo(page)
    with nav.controllo(PAGINA, "Salva logo", "il logo nuovo sostituisce quello di prima, i cui file restano"):
        carica_logo("nuovo.jpg", "image/jpeg", figura("JPEG", "#7a1f3d"))
        expect(page.get_by_text("Logo cantina aggiornato")).to_be_visible()
        secondo = nel_database()
        assert secondo != primo
        anteprima_logo(secondo)
        dopo = file_del_logo()
        assert len(dopo) == 4 and {nome: dopo[nome] for nome in prima} == prima
