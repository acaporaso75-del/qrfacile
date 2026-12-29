"""Ricerca etichette, PDF e ZIP di stampa per lo studio; copia dei lotti sospesa per chi lavora per la cantina."""
from __future__ import annotations

import re

import prova_g5_export
import pytest
from aiuti_collaboratore import altra_cantina, collega_persona  # noqa: F401 - altra_cantina e' una fixture
from aiuti_etichette import NUOVO_LOTTO, collegamento_a, prepara, testo_pagina  # noqa: F401 - prepara e' una fixture
from ambiente import BASE
from area_g5_ruoli_app import solo
from area_g5_ruoli_sito import copia
from area_g7_ruoli_b_comuni import INTERNI, al_lavoro  # noqa: F401 - al_lavoro e' una fixture
from passi_comuni2 import assegna, da_lavoro
from playwright.sync_api import expect

pytestmark = pytest.mark.area("g7_ruoli_b_stampa")
CERCA, COPIA = "/app/labels/search", "/app/bulk/clone"


def da_lavoro_su_tutte(db, account, cantina, etichetta):
    """Le prove originali affidano la seconda etichetta solo al collaboratore: qui lo studio le riceve tutte."""
    da_lavoro(db, account, cantina, etichetta)
    for riga in db.execute("SELECT id FROM wine_labels WHERE winery_id=%s AND id<>%s", (cantina["cantina_id"], etichetta)).fetchall():
        assegna(db, riga["id"], account, export=True)


def dello_studio(prova):
    return solo(copia(prova, da_lavoro=da_lavoro_su_tutte), "ruolo", ["studio"])


prova_file_dei_risultati = dello_studio(prova_g5_export.prova_file_dei_risultati)
prova_avviso_del_pdf = dello_studio(prova_g5_export.prova_avviso_del_pdf)
prova_prepara_il_pdf = dello_studio(prova_g5_export.prova_prepara_il_pdf)


@pytest.mark.parametrize("ruolo", ["studio", "collaboratore"])
def prova_g7_torna_all_elenco(nav, db, al_lavoro, altra_cantina, ruolo):  # noqa: F811
    """Una cantina ha tolto l'accesso: la pagina lo spiega e riporta alle etichette su cui si lavora ancora."""
    dati, page = al_lavoro(ruolo, "bozza"), nav.page
    collega_persona(db, altra_cantina, dati["account"])
    db.execute("UPDATE studio_clients SET can_view=FALSE WHERE winery_id=%s", (altra_cantina["cantina_id"],))
    nav.ammetti("403")
    with nav.controllo(CERCA, "Torna all'elenco etichette", "si torna alle proprie etichette, senza dati dell'altra cantina", ruolo):
        assert page.goto(f"{CERCA}?winery_id={altra_cantina['cantina_id']}").status == 403
        expect(testo_pagina(page)).not_to_contain_text(altra_cantina["nome"])
        collegamento_a(page, "Torna all'elenco etichette", CERCA).click()
        expect(page).to_have_url(BASE + CERCA)
        expect(page.get_by_role("link", name="Apri etichetta", exact=True)).to_have_count(1)
        expect(page.locator(f'main a[href="/app/label/{dati["l"]}"]').first).to_be_visible()


@pytest.mark.parametrize("ruolo", INTERNI)
def prova_g7_copia_sospesa(nav, cantina, al_lavoro, ruolo):  # noqa: F811
    """I due percorsi indicati dalla pagina. Che il lotto si crei davvero lo verifica prova_tipografia."""
    dati, page = al_lavoro(ruolo, "bozza"), nav.page
    copia_di = f"{COPIA}?label_id={dati['l']}"
    with nav.controllo(COPIA, "Nuovo lotto", "si apre il nuovo lotto della cantina di questa etichetta", ruolo):
        page.goto(copia_di)
        collegamento_a(page, "Nuovo lotto", f"/app/new-wine?winery_id={cantina['cantina_id']}").click()
        expect(page).to_have_url(re.compile(rf"/app/new-wine\?winery_id={cantina['cantina_id']}$"))
        expect(testo_pagina(page)).to_contain_text(NUOVO_LOTTO)
        expect(page.get_by_label("Cantina", exact=True)).to_have_value(str(cantina["cantina_id"]))
    with nav.controllo(COPIA, "Torna alla dashboard", "si apre il cruscotto con il vino della cantina", ruolo):
        page.goto(copia_di)
        collegamento_a(page, "Torna alla dashboard", "/app/dashboard").click()
        expect(page).to_have_url(f"{BASE}/app/dashboard")
        expect(page.locator(f'main a[href^="/app/wine/{dati["w"]}"]').first).to_be_attached()
