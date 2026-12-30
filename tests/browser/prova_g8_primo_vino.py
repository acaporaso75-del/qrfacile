"""Primo vino, dal cruscotto al QR: il passo «Scarica il QR per la tipografia» e il percorso con la sola foto del fronte."""
from __future__ import annotations

import pytest
from aiuti_collaboratore import affida, collega_persona
from aiuti_etichette import CONTROLLO, CRUSCOTTO, EXPORT, FINE, PRIMO_VINO, crea_vino, entra, prepara, testo_pagina  # noqa: F401
from ambiente import BASE
from passi_comuni2 import persona
from playwright.sync_api import expect
from strumenti import leggi_file, scarica, vino

pytestmark = pytest.mark.area("g8_primo_vino")
CASA, FINALE, FATTO = "/app/dashboard", "/app/wine/…/review", "/app/wine/…/complete"
QR, PUBBLICA, PDF = "Scarica il QR per la tipografia", "Controlla e pubblica", "Scarica PDF per la tipografia"
PROPRI = ("cantina", "admin")


def al_cruscotto(nav, db, cantina, ruolo):
    account = cantina if ruolo == "cantina" else persona(db, ruolo)
    if ruolo == "admin":
        db.execute("UPDATE users SET admin_active_winery_id=%s WHERE id=%s", (cantina["cantina_id"], account["id"]))
    entra(nav, account)
    nav.page.goto(CASA)
    expect(testo_pagina(nav.page)).to_contain_text(PRIMO_VINO)


def nello_schermo(page):
    page.wait_for_load_state()  # senza lo stile la larghezza non vale
    larga, visibile = page.evaluate("[document.documentElement.scrollWidth, document.documentElement.clientWidth]")
    assert larga <= visibile, (larga, visibile)


def passo(page, nome):
    return page.locator(".firstWineStep", has_text=nome)


@pytest.mark.parametrize("stato", ["bozza", "completo", "foto"])
@pytest.mark.parametrize("ruolo", PROPRI)
def prova_g8_qr_dalla_guida(nav, db, cantina, prepara, ruolo, stato):  # noqa: F811
    dati, page = prepara(stato), nav.page
    al_cruscotto(nav, db, cantina, ruolo)
    export = f"/app/wine/{dati['w']}/export"
    with nav.controllo(CASA, QR, f"{stato}: si apre la pagina del QR e il PDF scaricato porta a questo vino", ruolo, "{href}"):
        expect(passo(page, QR)).to_contain_text("Puoi farlo già ora")
        nello_schermo(page)
        passo(page, QR).get_by_role("link", name=QR, exact=True).click()
        expect(page).to_have_url(BASE + export)
        expect(testo_pagina(page)).to_contain_text(EXPORT, use_inner_text=True, ignore_case=True)
        nome, contenuto = scarica(page, page.get_by_role("link", name=PDF))
        assert leggi_file(nav, nome, contenuto) == f"{BASE}/e/{dati['slug']}"
        assert vino(db, dati["w"])["status"] == "bozza"


@pytest.mark.parametrize("con_vino", [False, True], ids=["vuoto", "senza-lotto"])
@pytest.mark.parametrize("ruolo", PROPRI)
def prova_g8_senza_lotto_resta_testo(nav, db, cantina, ruolo, con_vino):
    if con_vino:
        crea_vino(db, cantina)
    al_cruscotto(nav, db, cantina, ruolo)
    with nav.controllo(CASA, QR, "senza un lotto il QR non esiste: il passo è solo testo", ruolo):
        expect(passo(nav.page, QR)).to_contain_text("Dopo")
        expect(passo(nav.page, QR).get_by_role("link")).to_have_count(0)


@pytest.mark.parametrize("ruolo", ["studio", "collaboratore"])
def prova_g8_la_guida_non_e_di_chi_collabora(nav, db, cantina, prepara, ruolo):  # noqa: F811
    dati, page, account = prepara("foto"), nav.page, persona(db, ruolo)
    collega_persona(db, cantina, account)
    affida(db, dati["l"], account)
    entra(nav, account)
    page.goto(CASA)
    with nav.controllo(CASA, QR, "la guida del primo vino non compare", ruolo):
        expect(testo_pagina(page)).to_contain_text(CRUSCOTTO, use_inner_text=True, ignore_case=True)
        expect(page.locator(".firstWine")).to_have_count(0)


@pytest.mark.parametrize("ruolo", PROPRI)
def prova_g8_con_il_solo_fronte_si_arriva_al_qr(nav, db, cantina, prepara, ruolo):  # noqa: F811
    """Il retro è facoltativo: la guida passa alla pubblicazione e da lì si scarica il QR."""
    dati, page = prepara("foto"), nav.page
    al_cruscotto(nav, db, cantina, ruolo)
    with nav.controllo(CASA, f"Continua: {PUBBLICA}", "con il solo fronte la guida porta al controllo finale", ruolo, "{cta_href}"):
        expect(passo(page, "Foto dell’etichetta")).to_contain_text("Fatto")
        page.get_by_role("link", name=f"Continua: {PUBBLICA}", exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/wine/{dati['w']}/review")
        expect(testo_pagina(page)).to_contain_text(CONTROLLO)
    with nav.controllo(FINALE, "Pubblica etichetta", "il vino si pubblica senza la foto del retro", ruolo):
        page.get_by_role("button", name="Pubblica etichetta", exact=True).first.click()
        expect(testo_pagina(page)).to_contain_text(FINE)
        assert vino(db, dati["w"])["status"] == "attiva"
    with nav.controllo(FATTO, PDF, "il PDF porta alla pagina pubblicata", ruolo):
        nome, contenuto = scarica(page, page.get_by_role("link", name=PDF))
        assert leggi_file(nav, nome, contenuto) == f"{BASE}/e/{dati['slug']}"
