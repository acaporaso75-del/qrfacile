"""Nuova etichetta: l'amministratore sceglie prima la cantina; studio nel menu e scelta di chi lavora vanno insieme."""
from __future__ import annotations

import re

import pytest
from aiuti_etichette import assegnato, collega, entra
from passi_comuni2 import persona
from playwright.sync_api import expect
from prova_g5_admin_cantina import nello_schermo

pytestmark = pytest.mark.area("g8_nuova_etichetta")
ETICHETTA, CREATA = "/app/new-label", re.compile(r"/app/label/\d+$")


def etichette(db, lotto):
    return [r["id"] for r in db.execute("SELECT id FROM wine_labels WHERE wine_id=%s ORDER BY id", (lotto,))]


def crea(page):
    return page.get_by_role("button", name="Crea etichetta", exact=True)


def scegli_la_cantina(page, cantina):
    page.goto(f"/admin/customer/{cantina['cantina_id']}")
    page.get_by_role("button", name="Imposta contesto").click()
    expect(page).to_have_url(re.compile("/admin$"))


def prova_g8_admin_sceglie_prima_la_cantina(nav, db, cantina, bozza):
    page, admin = nav.page, persona(db, "admin")
    entra(nav, admin)
    page.goto(f"{ETICHETTA}?wine_id={bozza}")
    with nav.controllo(ETICHETTA, "Crea etichetta", "senza la cantina il pulsante è spento e la pagina dice cosa fare", "admin"):
        expect(page.get_by_text(f"Prima scegli la cantina {cantina['nome']}")).to_be_visible()
        expect(crea(page)).to_be_disabled()
        nello_schermo(page)
    scegli_la_cantina(page, cantina)
    page.goto(f"{ETICHETTA}?wine_id={bozza}")
    with nav.controllo(ETICHETTA, "Crea etichetta", "scelta la cantina, l'etichetta nasce e la sua pagina si apre", "admin"):
        crea(page).click()
        expect(page).to_have_url(CREATA)
        assert len(etichette(db, bozza)) == 1


def prova_g8_admin_cambia_cantina_a_modulo_aperto(nav, db, cantina, bozza):
    page, admin = nav.page, persona(db, "admin")
    db.execute("UPDATE users SET admin_active_winery_id=%s WHERE id=%s", (cantina["cantina_id"], admin["id"]))
    entra(nav, admin)
    page.goto(f"{ETICHETTA}?wine_id={bozza}")
    db.execute("UPDATE users SET admin_active_winery_id=NULL WHERE id=%s", (admin["id"],))
    nav.ammetti("422")
    with nav.controllo(ETICHETTA, "Crea etichetta", "senza più la cantina: messaggio chiaro, dati conservati, niente creato", "admin"):
        page.get_by_label("Nome interno opzionale").fill("Retro export")
        page.get_by_label("Tipo etichetta").select_option("back")
        crea(page).click()
        expect(page.get_by_role("alert")).to_contain_text(f"Prima scegli la cantina {cantina['nome']}")
        expect(page.get_by_label("Nome interno opzionale")).to_have_value("Retro export")
        expect(page.get_by_label("Tipo etichetta")).to_have_value("back")
        assert etichette(db, bozza) == []
        nello_schermo(page)
    db.execute("UPDATE users SET admin_active_winery_id=%s WHERE id=%s", (cantina["cantina_id"], admin["id"]))
    with nav.controllo(ETICHETTA, "Crea etichetta", "scelta di nuovo la cantina, basta premere ancora", "admin"):
        crea(page).click()
        expect(page).to_have_url(CREATA)
        assert len(etichette(db, bozza)) == 1


def prova_g8_studio_e_scelta_vanno_insieme(nav, db, cantina, nuovo_studio, bozza):
    page, studio = nav.page, nuovo_studio()
    collega(db, cantina, studio)
    entra(nav, cantina)
    page.goto(f"{ETICHETTA}?wine_id={bozza}")
    scelta = page.get_by_label("Studio collegato", exact=True)
    alla_cantina, allo_studio = (page.locator(f"input[name=studio_work_mode][value={v}]") for v in ("self", "connected"))
    page.locator("details.newWineStudioDetails > summary").click()
    with nav.controllo(ETICHETTA, "Studio collegato", "scegliere lo studio seleziona anche «Affida il lavoro»"):
        scelta.select_option(str(studio["id"]))
        expect(allo_studio).to_be_checked()
        nello_schermo(page)
    with nav.controllo(ETICHETTA, "La cantina gestisce direttamente il lavoro", "il menu torna senza studio"):
        alla_cantina.check()
        expect(scelta).to_have_value("0")
    with nav.controllo(ETICHETTA, "Crea etichetta", "l'etichetta nasce affidata allo studio scelto nel menu"):
        scelta.select_option(str(studio["id"]))
        crea(page).click()
        expect(page).to_have_url(CREATA)
        nata, = etichette(db, bozza)
        assert assegnato(db, nata)[0] == studio["id"]


def prova_g8_scelta_ambigua(nav, db, cantina, nuovo_studio, bozza):
    """Come in un browser che non collega menu e scelta: risponde il server."""
    page, studio = nav.page, nuovo_studio()
    collega(db, cantina, studio)
    entra(nav, cantina)
    page.goto(f"{ETICHETTA}?wine_id={bozza}")
    nav.ammetti("422")
    scelta, allo_studio = page.get_by_label("Studio collegato", exact=True), page.locator("input[name=studio_work_mode][value=connected]")
    with nav.controllo(ETICHETTA, "Crea etichetta", "studio nel menu ma lavoro alla cantina: chiede quale vale e tiene i dati"):
        page.get_by_label("Nome interno opzionale").fill("Retro export")
        scelta.evaluate("(e, v) => { e.value = v; }", str(studio["id"]))
        crea(page).click()
        expect(page.get_by_role("alert")).to_contain_text("Hai scelto uno studio nel menu, ma il lavoro è rimasto alla cantina.")
        expect(scelta).to_be_visible()
        expect(scelta).to_have_value(str(studio["id"]))
        expect(page.get_by_label("Nome interno opzionale")).to_have_value("Retro export")
        assert etichette(db, bozza) == []
        nello_schermo(page)
    with nav.controllo(ETICHETTA, "Crea etichetta", "scelto «Affida il lavoro», l'etichetta va allo studio"):
        allo_studio.check()
        crea(page).click()
        expect(page).to_have_url(CREATA)
        nata, = etichette(db, bozza)
        assert assegnato(db, nata)[0] == studio["id"]
