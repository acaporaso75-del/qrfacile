"""Pagine dell'amministratore e ricerca etichette: i pulsanti si vedono per intero e funzionano, le parole sono in italiano."""
from __future__ import annotations

import re

import pytest
from aiuti_etichette import entra, prepara  # noqa: F401 - prepara e' una fixture
from area_g8_aspetto_scatti import LARGHEZZE
from passi_comuni2 import persona, tabella_commissioni
from playwright.sync_api import expect
from prova_amministrazione import richiesta_studio, segnalazione  # noqa: F401 - sono fixture

pytestmark = pytest.mark.area("g8_vista_admin")

# Vero se l'elemento sta tutto nello schermo e in ogni riquadro che lo taglierebbe.
INTERO = """e => { const r = e.getBoundingClientRect(); if (r.width < 2 || r.left < 0 || r.right > document.documentElement.clientWidth) return false;
  for (let n = e.parentElement; n && n !== document.body; n = n.parentElement) {
    const q = n.getBoundingClientRect();
    if (getComputedStyle(n).overflowX !== 'visible' && (r.left < q.left - 1 || r.right > q.right + 1)) return false; }
  return true; }"""
NASCOSTI = """() => [...document.querySelectorAll('main *')].filter(e => ['auto', 'scroll', 'hidden'].includes(getComputedStyle(e).overflowX)
  && e.querySelector('table') && e.scrollWidth > e.clientWidth + 1).map(e => e.innerText.slice(0, 60))"""
DATA_GREZZA = re.compile(r"\d{4}-\d{2}-\d{2}[ T]\d|\b1[6-9]\d{8}\b")
DATA = re.compile(r"\d{2}/\d{2}/\d{4} \d{2}:\d{2}")


@pytest.fixture(scope="session", autouse=True)
def commissioni(dsn):
    tabella_commissioni(dsn)


def apri(nav, indirizzo):
    larghezza, altezza = LARGHEZZE[nav.vista]
    nav.page.set_viewport_size({"width": larghezza, "height": altezza})
    assert nav.page.goto(indirizzo).status == 200


def intero(elemento):
    expect(elemento).to_be_visible()
    assert elemento.evaluate(INTERO), f"fuori dallo schermo o tagliato: {elemento}"


@pytest.mark.parametrize("pulsante, azione, esito", [("Segna pagato", "mark-paid", ("paid", "paid")), ("Rifiuta", "reject", ("rejected", "available"))])
def prova_g8_pagamenti_agli_studi(nav, db, richiesta_studio, pulsante, azione, esito):  # noqa: F811
    page, pagina = nav.page, "/admin/payouts"
    entra(nav, persona(db, "admin"))
    apri(nav, pagina)
    with nav.controllo(pagina, pulsante, "campo e pulsante interi nello schermo; premuto, registra stato, nota e commissioni", "admin", destinazione=pagina):
        for quale in ("mark-paid", "reject"):
            modulo = page.locator(f'form[action="/admin/payouts/{richiesta_studio["id"]}/{quale}"]')
            intero(modulo.locator("input[name=note]"))
            intero(modulo.get_by_role("button"))
        modulo = page.locator(f'form[action="/admin/payouts/{richiesta_studio["id"]}/{azione}"]')
        modulo.locator("input[name=note]").fill("nota di prova")
        modulo.get_by_role("button", name=pulsante, exact=True).click()
        expect(page.get_by_text("Payout segnato pagato" if azione == "mark-paid" else "Payout rifiutato")).to_be_visible()
        assert richiesta_studio["stato"]() == (esito[0], "nota di prova", [esito[1]])
    with nav.controllo(pagina, "Tutte", "stato e date in italiano, importo invariato, niente fuori vista", "admin", destinazione=f"{pagina}?status=all"):
        page.get_by_role("link", name="Tutte", exact=True).click()
        expect(page).to_have_url(re.compile(r"status=all$"))
        scheda = page.get_by_role("article").filter(has_text=richiesta_studio["email"])
        expect(scheda).to_contain_text("Pagata" if azione == "mark-paid" else "Rifiutata")
        expect(scheda).to_contain_text("250.00€")
        expect(scheda).to_contain_text("IBAN-DI-PROVA")
        expect(scheda).to_contain_text(DATA)
        expect(page.locator("main")).not_to_contain_text(DATA_GREZZA)
        expect(page.locator("main")).not_to_contain_text(re.compile("requested|rejected"))


def prova_g8_scheda_cliente(nav, db, cantina, bozza):
    page, pagina = nav.page, f"/admin/customer/{cantina['cantina_id']}"
    studio = persona(db, "studio")
    db.execute("INSERT INTO studio_clients (studio_user_id, winery_id, can_edit, created_at) VALUES (%s,%s,TRUE,1798522191)",
               (studio["id"], cantina["cantina_id"]))
    entra(nav, persona(db, "admin"))
    apri(nav, pagina)
    with nav.controllo("/admin/customer/…", "tabelle", "nessuna colonna fuori vista, nomi e date leggibili", "admin"):
        assert page.evaluate(NASCOSTI) == []
        testo = page.locator("main")
        expect(testo).not_to_contain_text(re.compile("owner_user_id|created_at|credit_type|billing_|Slug"))
        expect(testo).not_to_contain_text(DATA_GREZZA)
        expect(testo).to_contain_text("Partita IVA")
        expect(testo).to_contain_text(studio["email"])
        intero(page.get_by_role("cell").filter(has_text=studio["email"]))


def prova_g8_moduli_e_segnalazioni(nav, db, segnalazione):  # noqa: F811
    page = nav.page
    entra(nav, persona(db, "admin"))
    for pagina, scheda in (("/admin/modules", "QRFacile Link"), ("/admin/abuse-reports", segnalazione["slug"])):
        apri(nav, pagina)
        with nav.controllo(pagina, scheda, "la data si legge come giorno/mese/anno e ora", "admin"):
            expect(page.locator("article", has_text=scheda).first).to_contain_text(DATA)
            expect(page.locator("main")).not_to_contain_text(DATA_GREZZA)


def prova_g8_ricerca_etichette(nav, cantina, prepara):  # noqa: F811
    prepara("pubblicato")
    page, pagina = nav.page, "/app/labels/search"
    entra(nav, cantina)
    for nome, arrivo in (("Apri vino", r"/app/wine/\d+"), ("Apri etichetta", r"/app/label/\d+"), ("Cambia gestione", r"/app/label/\d+/acl")):
        apri(nav, pagina)
        link = page.get_by_role("link", name=nome, exact=True).first
        with nav.controllo(pagina, nome, "intero nello schermo, non copre il nome del vino, apre la sua pagina", destinazione=arrivo):
            intero(link)
            titolo, tasto = page.locator("main .card .title").first.bounding_box(), link.bounding_box()
            assert titolo["y"] + titolo["height"] <= tasto["y"] + 1 or titolo["x"] + titolo["width"] <= tasto["x"] + 1, "il pulsante copre il nome"
            expect(page.locator("main .card .meta").first).to_contain_text("Etichetta: fronte")
            link.click()
            expect(page).to_have_url(re.compile(arrivo + "$"))
