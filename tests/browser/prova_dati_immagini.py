"""Area dati e immagini: niente lavoro perso, errori visibili accanto a ciò che va corretto."""
from __future__ import annotations

import re

import pytest
from playwright.sync_api import expect
from prova_primo_qr import bozza, carica, compila_nutrizione, entra, figura, sezione  # noqa: F401

pytestmark = pytest.mark.area("dati_immagini")
FINTA = b"questo non e' un file immagine " * 10


def scegli(page, lato, dati):
    page.locator(f"#image-upload-{lato}").set_input_files({"name": f"{lato}.png", "mimeType": "image/png", "buffer": dati})


def lati(db, wine_id):
    return [r["kind"] for r in db.execute("SELECT kind FROM wine_assets WHERE wine_id=%s ORDER BY kind", (wine_id,))]


def prova_modifiche_in_corso_restano_dopo_un_ingrediente_libero(nav, db, cantina, bozza):  # noqa: F811
    page = nav.page
    entra(nav, cantina)
    page.goto(f"/app/wine/{bozza}/compliance")
    with nav.controllo("/app/wine/…/compliance", "Aggiungi ingrediente", "il testo non ancora salvato e l'ingrediente nuovo restano entrambi"):
        page.locator("#f-extra_ingredients").press_sequentially("Uva")
        page.get_by_role("textbox", name="Aggiungi ingrediente").fill("Tannino di castagno")
        page.get_by_role("button", name="Aggiungi ingrediente").click()
        expect(page.get_by_text("Ingrediente aggiunto")).to_be_visible()
        expect(page.locator("#f-extra_ingredients")).to_have_value("Uva, Tannino di castagno")
        expect(page.locator("#f-ingredient-name")).to_have_value("")
        expect(page.get_by_text("Abbiamo recuperato modifiche non ancora salvate")).to_be_visible()
        page.reload()
        expect(page.locator("#f-extra_ingredients")).to_have_value("Uva, Tannino di castagno")
        nav.finestre.clear()
        page.get_by_role("button", name="Salva", exact=True).click()
        expect(page.get_by_text("Abbiamo recuperato modifiche non ancora salvate")).to_have_count(0)
        meta = db.execute("SELECT extra_ingredients FROM wine_meta WHERE wine_id=%s", (bozza,)).fetchone()
        assert meta["extra_ingredients"] == "Uva, Tannino di castagno"
        assert nav.finestre == []


def prova_dopo_salva_e_controllo_non_torna_una_vecchia_bozza(nav, db, cantina, bozza):  # noqa: F811
    page = nav.page
    entra(nav, cantina)
    page.goto(f"/app/wine/{bozza}/compliance")
    with nav.controllo("/app/wine/…/compliance", "Salva e vai al controllo", "tornando si vedono i dati del server"):
        page.locator("#f-extra_ingredients").fill("Uva")
        compila_nutrizione(page)
        sezione(page, "more")
        page.locator(".complianceSaveBtn").click()
        expect(page).to_have_url(re.compile("/review"))
        db.execute("UPDATE wine_meta SET extra_ingredients='' WHERE wine_id=%s", (bozza,))
        page.goto(f"/app/wine/{bozza}/compliance")
        expect(page.get_by_text("Tutte le modifiche sono salvate.")).to_be_visible()
        expect(page.locator("#f-extra_ingredients")).to_have_value("")


def prova_errore_nutrizione_visibile_e_valori_conservati(nav, db, cantina, bozza):  # noqa: F811
    page = nav.page
    entra(nav, cantina)
    page.goto(f"/app/wine/{bozza}/compliance")
    page.locator("#f-extra_ingredients").fill("Uva")
    with nav.controllo("/app/wine/…/compliance", "Salva", "avviso in vista, cursore sul campo mancante, resto salvato"):
        compila_nutrizione(page)
        page.locator("#nutrition-sugars").fill("")
        page.get_by_role("button", name="Salva", exact=True).click()
        avviso = page.locator(".note-err[role=alert]")
        expect(avviso).to_contain_text("Zuccheri")
        expect(avviso).to_be_in_viewport()
        expect(page.locator("#nutrition-sugars")).to_be_focused()
        expect(page.locator("#nutrition-energy-kj")).to_have_value("312")
        assert db.execute("SELECT 1 FROM wine_nutrition WHERE wine_id=%s", (bozza,)).fetchone() is None
        assert db.execute("SELECT extra_ingredients AS e FROM wine_meta WHERE wine_id=%s", (bozza,)).fetchone()["e"] == "Uva"


def prova_errore_imballaggio_porta_al_campo(nav, cantina, bozza):  # noqa: F811
    page = nav.page
    entra(nav, cantina)
    page.goto(f"/app/wine/{bozza}/compliance")
    with nav.controllo("/app/wine/…/compliance", "Salva", "l'errore sugli imballaggi si vede e il cursore va sul codice"):
        sezione(page, "recycling")
        page.locator("input[name=rec_bottle_product]").fill("Materiale di prova")
        sezione(page, "ingredients")
        page.get_by_role("button", name="Salva", exact=True).click()
        expect(page.locator("#qrf-recycling-alert")).to_contain_text("Bottiglia")
        expect(page.locator("#qrf-recycling-alert")).to_be_in_viewport()
        expect(page.locator("input[name=rec_bottle_code]")).to_be_focused()


def prova_continua_salva_la_foto_scelta(nav, db, cantina, bozza):  # noqa: F811
    page = nav.page
    entra(nav, cantina)
    page.goto(f"/app/wine/{bozza}/images")
    with nav.controllo("/app/wine/…/images", "Salva e continua", "la foto scelta viene salvata e si va avanti"):
        scegli(page, "front", figura("PNG", "#7a1230"))
        page.locator(".imagesWrap a.btn-primary").click()
        expect(page).not_to_have_url(re.compile("/images"))
        assert lati(db, bozza) == ["front"]
        expect(page).to_have_url(re.compile(f"/app/wine/{bozza}/review"))
        assert nav.finestre == []


def prova_due_foto_scelte_un_solo_clic(nav, db, cantina, bozza):  # noqa: F811
    page = nav.page
    entra(nav, cantina)
    page.goto(f"/app/wine/{bozza}/images")
    with nav.controllo("/app/wine/…/images", "Carica la foto", "fronte e retro scelti insieme vengono salvati entrambi"):
        scegli(page, "back", figura("PNG", "#1f4d3a"))
        carica(page, "front", "fronte.png", "image/png", figura("PNG", "#7a1230"))
        expect(page.locator(".imagesPreviewBox img")).to_have_count(2)
        assert lati(db, bozza) == ["back", "front"]


def prova_continua_con_foto_sbagliata_si_ferma(nav, db, cantina, bozza):  # noqa: F811
    page = nav.page
    entra(nav, cantina)
    page.goto(f"/app/wine/{bozza}/images")
    with nav.controllo("/app/wine/…/images", "Salva e continua", "con un file non valido si resta qui con un errore"):
        scegli(page, "front", FINTA)
        page.locator(".imagesWrap a.btn-primary").click()
        expect(page.locator(".note-err[role=alert]")).to_contain_text("Immagine non valida")
        expect(page).to_have_url(re.compile("/images"))
        assert lati(db, bozza) == []


def prova_uscire_con_una_foto_non_caricata_avvisa(nav, cantina, bozza):  # noqa: F811
    page = nav.page
    entra(nav, cantina)
    page.goto(f"/app/wine/{bozza}/images")
    with nav.controllo("/app/wine/…/images", "Riepilogo", "il browser avvisa che la foto non è stata caricata"):
        page.locator(".imagesTab.active").click()
        scegli(page, "front", figura("PNG", "#7a1230"))
        page.locator(".imagesTab").first.click()
        expect(page).to_have_url(re.compile(f"/app/wine/{bozza}$"))
        assert [f[0] for f in nav.finestre] == ["beforeunload"]


def prova_una_sola_azione_principale_e_nessuno_scorrimento_laterale(nav, cantina, bozza):  # noqa: F811
    page = nav.page
    entra(nav, cantina)
    for pagina in ("compliance", "images"):
        page.goto(f"/app/wine/{bozza}/{pagina}")
        with nav.controllo(f"/app/wine/…/{pagina}", "pagina intera", "una azione principale, niente scorrimento orizzontale"):
            for chiave in ("ingredients", "nutrition", "recycling", "more") if pagina == "compliance" else (None,):
                if chiave:
                    sezione(page, chiave)
                assert page.locator("main .btn-primary:visible").count() == 1, chiave
                larghezza = page.evaluate("[document.documentElement.scrollWidth, document.documentElement.clientWidth]")
                assert larghezza[0] <= larghezza[1], (chiave, larghezza)
