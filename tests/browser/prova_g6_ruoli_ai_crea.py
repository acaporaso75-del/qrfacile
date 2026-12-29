"""Dalla grafica AI alla prima pagina di ogni modulo, elenco da aggiornare e «Prova tre grafiche», per i ruoli mancanti."""
from __future__ import annotations

import pytest
from aiuti_collaboratore import collega_persona
from ambiente import BASE
from area_g6_ruoli_ai import entrato, pronto  # noqa: F401 - pronto e' una fixture automatica
from biglietti_comuni import crea_biglietto
from grafica_comuni2 import scegli_grafica
from passi_admin_studio import entra
from playwright.sync_api import expect
from prova_comuni2_grafica import PAGINE, PROVA, voce
from prova_g4_ai_qr import CREA
from prova_link import accetta
from prova_marketing import app_con_indirizzo_https  # noqa: F401 - fixture automatica
from prova_marketing import prepara as indirizzi_finti
from prova_moduli_comuni import MODULI

pytestmark = pytest.mark.area("g6_ruoli_ai_crea")


@pytest.mark.parametrize("ruolo", ["studio", "collaboratore", "admin", "business"])
def prova_crea_la_prima_pagina(nav, db, cantina, ruolo):
    page, account = nav.page, entrato(nav, db, ruolo)
    if ruolo == "admin":
        db.execute("UPDATE users SET admin_active_winery_id=%s WHERE id=%s", (cantina["cantina_id"], account["id"]))
    else:
        accetta(page)
    if ruolo in ("studio", "collaboratore"):
        collega_persona(db, cantina, account, crea=True)
    for modulo, (elemento, arrivo, campo) in CREA.items():
        if modulo == "wine" and ruolo == "business":
            continue  # l'azienda non gestisce vini: il rifiuto e' provato in g6_ruoli_ai_vino
        pagina = f"/app/ai/{modulo}/prova"
        scegli_grafica(db, account, modulo)
        page.goto(pagina)
        with nav.controllo(pagina, elemento, f"si apre {arrivo}", ruolo):
            page.get_by_role("link", name=elemento, exact=True).click()
            expect(page).to_have_url(BASE + arrivo)
            if modulo == "wine":
                expect(page).to_have_title("QRFACILE · Nuovo lotto")
            else:
                expect(page.locator(campo or f'[name="{MODULI[modulo]["titolo"]}"]')).to_have_count(1)


@pytest.mark.parametrize("ruolo", ["studio", "collaboratore", "admin"])
def prova_crea_la_prima_etichetta(nav, db, cantina, ruolo):
    page, account, pagina = nav.page, entrato(nav, db, ruolo), "/app/ai/wine/prova"
    if ruolo == "admin":
        db.execute("UPDATE users SET admin_active_winery_id=%s WHERE id=%s", (cantina["cantina_id"], account["id"]))
    else:
        collega_persona(db, cantina, account, crea=True)
    scegli_grafica(db, account, "wine")
    page.goto(pagina)
    with nav.controllo(pagina, "Crea la prima etichetta", "si apre la nuova etichetta, gia' sulla cantina con cui lavora", ruolo):
        page.get_by_role("link", name="Crea la prima etichetta", exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/new-wine-master")
        expect(page).to_have_title("QRFACILE · Nuova etichetta")
        expect(page.locator('select[name="winery_id"]')).to_have_value(str(cantina["cantina_id"]))


@pytest.mark.parametrize("ruolo", ["collaboratore", "business", "admin"])
def prova_aggiorna_elenco(nav, db, ruolo):
    page, account, pagina = nav.page, entrato(nav, db, ruolo), "/app/ai/vcard/prova"
    scegli_grafica(db, account, "vcard")
    page.goto(pagina)
    slug = crea_biglietto(db, account)
    expect(page.locator("#grafica")).not_to_contain_text(slug)
    with nav.controllo(pagina, "Aggiorna elenco QR", "compare il biglietto appena pubblicato", ruolo):
        page.get_by_role("link", name="Aggiorna elenco QR", exact=True).click()
        expect(page.locator("#grafica")).to_contain_text(slug)


@pytest.mark.parametrize("ruolo", ["cantina", "business"])
def prova_tre_grafiche(nav, db, cantina, ruolo):
    page = nav.page
    if ruolo == "cantina":
        indirizzi_finti(nav.contesto)
        entra(nav, cantina)
    else:
        entrato(nav, db, ruolo)
    for modulo, pagina in PAGINE.items():
        if modulo == "wine" and ruolo == "business":
            continue  # l'azienda non ha la bacheca dei vini: il rifiuto e' provato in g6_ruoli_ai_vino
        page.goto(pagina)
        with nav.controllo(pagina, PROVA, f"apre la grafica del modulo {modulo}, ancora da descrivere", ruolo, voce(modulo)):
            page.get_by_role("link", name=PROVA, exact=True).click()
            expect(page).to_have_url(f"{BASE}/app/ai/{modulo}")
            expect(page.locator('nav [aria-current="page"]')).to_have_count(0 if modulo == "wine" else 1)  # Wine nel menu porta ai vini
            expect(page.locator(f'form[action="/app/ai/{modulo}/generate"]')).to_be_visible()
            if modulo != "wine":
                expect(page.locator('nav [aria-current="page"]')).to_have_attribute("href", f"/app/ai/{modulo}")
            expect(page.get_by_role("link", name="Guarda le tre proposte di esempio")).to_be_visible()
