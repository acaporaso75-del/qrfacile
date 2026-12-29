"""Retroetichetta senza EAN e pagamenti agli studi: i pulsanti con le parole nuove si vedono, si premono e funzionano."""
from __future__ import annotations

import re

import pytest
from aiuti_etichette import CONTROLLO, SCHEDA, entra, prepara, testo_pagina  # noqa: F401 - prepara e' una fixture
from ambiente import BASE
from area_g8_aspetto_scatti import LARGHEZZE
from passi_comuni2 import INTERNI, da_lavoro, persona, tabella_commissioni
from playwright.sync_api import expect
from prova_amministrazione import richiesta_studio  # noqa: F401 - fixture
from prova_g5_admin_cantina import nello_schermo
from prova_stampa_gs1 import app, ean  # noqa: F401 - app con la stampa GS1 accesa

pytestmark = pytest.mark.area("g9_testi")
RETRO, FORMATI, LOTTO, FINALE = "/app/wine/…/retro", "Apri Formati ed EAN", "Torna al lotto", "Vai al controllo finale"
PAGAMENTI = "/admin/payouts"
INGLESE = re.compile(r"payout|approve|legacy|export qr", re.I)


@pytest.fixture(scope="session", autouse=True)
def commissioni(dsn):
    tabella_commissioni(dsn)


@pytest.fixture(autouse=True)
def misura(nav):
    larghezza, altezza = LARGHEZZE[nav.vista]
    nav.page.set_viewport_size({"width": larghezza, "height": altezza})


def apri_retro(nav, vino, detto):
    nav.ammetti("409")
    assert nav.page.goto(f"{vino}/retro").status == 409
    expect(nav.page.get_by_role("heading", name="Retroetichetta", exact=True)).to_be_visible()
    expect(nav.page.locator("main")).to_contain_text(detto)
    nello_schermo(nav.page)


def torna_al_lotto(nav, vino, ruolo, caso):
    with nav.controllo(RETRO, LOTTO, f"{caso}: si riapre la scheda del lotto", ruolo):
        nav.page.locator("main").get_by_role("link", name=LOTTO, exact=True).click()
        expect(nav.page).to_have_url(BASE + vino)
        expect(testo_pagina(nav.page)).to_contain_text(SCHEDA)


@pytest.mark.parametrize("ruolo", ["cantina", *INTERNI])
def prova_g9_retro_senza_ean(nav, db, cantina, prepara, ruolo):  # noqa: F811
    page, dati = nav.page, prepara("pubblicato")
    account, vino = cantina if ruolo == "cantina" else persona(db, ruolo), f"/app/wine/{dati['w']}"
    if ruolo != "cantina":
        da_lavoro(db, account, cantina, dati["l"])
        db.execute("UPDATE studio_clients SET can_create=TRUE WHERE studio_user_id=%s", (account["id"],))
    entra(nav, account)
    apri_retro(nav, vino, "Questo lotto non ha un codice a barre (EAN)")
    with nav.controllo(RETRO, FORMATI, "senza EAN: si aprono i formati della cantina del lotto", ruolo):
        page.locator("main").get_by_role("link", name=FORMATI, exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/wine-formats?winery_id={cantina['cantina_id']}")
        expect(page.get_by_role("heading", name="Formati ed EAN", exact=True)).to_be_visible()
    apri_retro(nav, vino, "Questo lotto non ha un codice a barre (EAN)")
    torna_al_lotto(nav, vino, ruolo, "senza EAN")


@pytest.mark.parametrize("ruolo", ["studio", "collaboratore"])
def prova_g9_retro_senza_permesso_sui_formati(nav, db, cantina, prepara, ruolo):  # noqa: F811
    dati, account = prepara("pubblicato"), persona(db, ruolo)
    vino = f"/app/wine/{dati['w']}"
    da_lavoro(db, account, cantina, dati["l"])
    entra(nav, account)
    apri_retro(nav, vino, "Chiedi alla cantina")
    with nav.controllo(RETRO, FORMATI, "senza il permesso di creare lotti il pulsante non c'è e la pagina dice a chi chiederlo", ruolo):
        expect(nav.page.locator('main a[href*="wine-formats"]')).to_have_count(0)
        expect(nav.page.locator("main")).to_contain_text("permesso di creare lotti")
    torna_al_lotto(nav, vino, ruolo, "senza permesso sui formati")


@pytest.mark.parametrize("ruolo", ["cantina", *INTERNI])
def prova_g9_retro_prima_di_pubblicare(nav, db, cantina, prepara, ruolo):  # noqa: F811
    page, dati = nav.page, prepara("foto")
    account, vino = cantina if ruolo == "cantina" else persona(db, ruolo), f"/app/wine/{dati['w']}"
    db.execute("INSERT INTO wine_gs1_lots (wine_id, gtin, lot) VALUES (%s,%s,'L01')", (dati["w"], "0" + ean(cantina["id"])))
    if ruolo != "cantina":
        da_lavoro(db, account, cantina, dati["l"])
    entra(nav, account)
    apri_retro(nav, vino, "potrai stampare il codice")
    with nav.controllo(RETRO, FINALE, "lotto non pubblicato: si apre il controllo finale", ruolo):
        page.locator("main").get_by_role("link", name=FINALE, exact=True).click()
        expect(page).to_have_url(f"{BASE}{vino}/review")
        expect(testo_pagina(page)).to_contain_text(CONTROLLO)


@pytest.mark.parametrize("ruolo", ["cantina", *INTERNI])
def prova_g9_retro_con_codice_sbagliato(nav, db, cantina, prepara, ruolo):  # noqa: F811
    page, dati = nav.page, prepara("pubblicato")
    account, vino, giusto = cantina if ruolo == "cantina" else persona(db, ruolo), f"/app/wine/{dati['w']}", "0" + ean(cantina["id"])
    sbagliato = giusto[:-1] + str((int(giusto[-1]) + 1) % 10)
    db.execute("INSERT INTO wine_gs1_lots (wine_id, gtin, lot) VALUES (%s,%s,'L01')", (dati["w"], sbagliato))
    if ruolo != "cantina":
        da_lavoro(db, account, cantina, dati["l"])
    entra(nav, account)
    detto = f"Il codice a barre salvato per questo lotto ({sbagliato}) non è valido"
    apri_retro(nav, vino, detto)
    with nav.controllo(RETRO, "Scrivi all’assistenza", "codice sbagliato: si apre l'assistenza con l'argomento già scritto", ruolo):
        page.locator("main").get_by_role("link", name="Scrivi all’assistenza", exact=True).click()
        expect(page).to_have_url(f"{BASE}/support?subject=Codice+a+barre+da+correggere")
    apri_retro(nav, vino, detto)
    torna_al_lotto(nav, vino, ruolo, "codice sbagliato")


def prova_g9_pagamenti_dal_centro_moduli(nav, db):
    page = nav.page
    entra(nav, persona(db, "admin"))
    page.goto("/app/start")
    with nav.controllo("/app/start", "Admin · Pagamenti agli studi", "la scheda apre i pagamenti agli studi", "admin", destinazione=PAGAMENTI):
        scheda = page.locator("button[value=admin_payouts]")
        expect(scheda).to_contain_text("Admin · Pagamenti agli studi")
        expect(scheda).not_to_contain_text(INGLESE)
        scheda.click()
        expect(page).to_have_url(BASE + PAGAMENTI)


@pytest.mark.parametrize("pulsante, azione, detto, esito", [
    ("Segna pagato", "mark-paid", "Richiesta segnata come pagata", ("paid", "paid")),
    ("Rifiuta", "reject", "Richiesta rifiutata", ("rejected", "available")),
])
def prova_g9_pagamenti_agli_studi(nav, db, richiesta_studio, pulsante, azione, detto, esito):  # noqa: F811
    page, voce = nav.page, "🛠️ Pagamenti studi Approva o rifiuta"
    entra(nav, persona(db, "admin"))
    page.goto("/app/start")
    with nav.controllo("/app/start", voce, "dal menu si aprono i pagamenti agli studi", "admin", destinazione=PAGAMENTI):
        page.locator(".sidebar .nav a", has_text="Pagamenti studi").click()
        expect(page).to_have_url(BASE + PAGAMENTI)
        expect(page.locator("main")).to_contain_text("Admin · Pagamenti agli studi")
        expect(page.locator("body")).not_to_contain_text(INGLESE)
        nello_schermo(page)
    with nav.controllo(PAGAMENTI, pulsante, "registra stato, nota e commissioni e lo dice in italiano", "admin", destinazione=PAGAMENTI):
        modulo = page.locator(f'form[action="{PAGAMENTI}/{richiesta_studio["id"]}/{azione}"]')
        modulo.locator("input[name=note]").fill("nota di prova")
        modulo.get_by_role("button", name=pulsante, exact=True).click()
        expect(page.get_by_text(detto)).to_be_visible()
        assert richiesta_studio["stato"]() == (esito[0], "nota di prova", [esito[1]])
