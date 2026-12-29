"""Mini-pagina: il logo si carica, si ricarica uguale e si cambia; nella cartella resta solo quello in uso."""
from __future__ import annotations

import pytest
from area_g8_vista_altre import misura_vista
from PIL import Image
from playwright.sync_api import expect
from prova_link import azienda, entra_nel_modulo, modulo_link  # noqa: F401 - fixture comprese
from prova_link_pagine import nuovo
from prova_primo_qr import figura
from strumenti_moduli import attendi

pytestmark = pytest.mark.area("g14_immagini")


def prova_g14_logo_della_minipagina(nav, db, app, azienda):  # noqa: F811
    page = nav.page
    misura_vista(nav)
    entra_nel_modulo(nav, azienda)
    numero = nuovo(page, "minipage")
    loghi = []
    for caso, colore in (("primo logo", "#1f4d3a"), ("stesso logo", "#1f4d3a"), ("logo diverso", "#7a1f3d")):
        with nav.controllo("/app/link/…", "Usa Mini-pagina e salva", f"{caso}: salvato e visibile nell'anteprima", "business"):
            page.locator("#mp-title").fill("Bar Centrale")
            page.locator("#mp-logo").set_input_files({"name": "logo.png", "mimeType": "image/png", "buffer": figura("PNG", colore)})
            page.get_by_role("button", name="Usa Mini-pagina e salva").click()
            expect(page.get_by_text("Contenuto salvato")).to_be_visible()
            payload = db.execute("SELECT payload FROM qr_items WHERE id=%s", (numero,)).fetchone()["payload"]
            loghi.append(payload["content"]["minipage"]["logo"])
            assert [f.name for f in (app / "modules/link" / str(numero)).iterdir()] == [loghi[-1].rsplit("/", 1)[1]]
            with Image.open(app / loghi[-1]) as salvato:
                salvato.load()
                assert salvato.format == "PNG"
            with nav.contesto.expect_page() as nuova:
                page.get_by_role("link", name="Anteprima della mini-pagina", exact=True).click()
            attendi(nuova.value, lambda: nuova.value.locator("img").evaluate_all("i => i.length === 1 && i[0].naturalWidth > 0"), "logo non visibile")
            nuova.value.close()
    assert loghi[0] == loghi[1] != loghi[2]
