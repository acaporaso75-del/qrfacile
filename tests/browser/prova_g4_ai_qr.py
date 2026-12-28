"""Pagina della grafica scelta: QR da scaricare per ogni modulo e link per creare la prima pagina.

La grafica risulta gia' applicata perche' scritta nel database: il pulsante che la applica ha le sue prove altrove.
"""
from __future__ import annotations

from urllib.parse import urlsplit

import pytest
from ambiente import BASE
from grafica_comuni2 import scegli_grafica, tabelle_della_grafica
from playwright.sync_api import expect
from prova_comuni2_grafica import APERTURA, PAGINE, pagina_pubblicata
from prova_link import accetta
from prova_marketing import app_con_indirizzo_https, entra  # noqa: F401 - fixture: Marketing vuole un indirizzo https
from prova_moduli_comuni import MODULI
from strumenti import leggi_file, scarica
from strumenti_moduli import accendi

pytestmark = pytest.mark.area("g4_ai_qr")


@pytest.fixture(scope="session", autouse=True)
def pronto(dsn):
    tabelle_della_grafica(dsn)
    accendi(dsn, "link", "menu", "events", "quiz", "warehouse")


@pytest.mark.parametrize("modulo", [m for m in PAGINE if m != "wine"])
def prova_scarica_il_qr(nav, db, cantina, request, modulo):
    page, pagina = nav.page, f"/app/ai/{modulo}/prova"
    entra(nav, cantina)
    _, _, slug = pagina_pubblicata(nav, db, cantina, modulo, request)
    grafica = scegli_grafica(db, cantina, modulo)
    db.execute("INSERT INTO ai_page_bindings (module, slug, owner_id, design_id) VALUES (%s,%s,%s,%s)", (modulo, slug, cantina["id"], grafica))
    page.goto(pagina)
    elemento = "Scarica QR interno PNG" if modulo == "warehouse" else "Scarica QR PNG"
    with nav.controllo(pagina, elemento, f"{modulo}: file valido con il QR di questa pagina"):
        nome, dati = scarica(page, page.get_by_role("link", name=elemento, exact=True))
        assert nome.endswith(".png")
        assert urlsplit(leggi_file(nav, nome, dati)).path == f"{APERTURA[modulo]}{slug}"


# modulo: (testo del link, arrivo, campo che la pagina di arrivo deve mostrare)
CREA = {
    "wine": ("Crea il lotto Wine →", "/app/new-wine", None),
    "link": ("Crea una mini pagina →", "/app/link/new?kind=minipage", "#kind-minipage:checked"),
    "vcard": ("Crea il biglietto →", "/app/business-cards/new", '[name="first_name"]'),
    "marketing": ("Crea la campagna →", "/app/marketing/new", '[name="brand"]'),
    "menu": ("Crea il menù →", "/app/menu/new", None),
    "events": ("Crea l’evento →", "/app/events/new", None),
    "quiz": ("Crea il quiz →", "/app/quiz/new", None),
    "warehouse": ("Crea la scheda interna →", "/app/warehouse/new", None),
}


@pytest.mark.parametrize("modulo", CREA)
def prova_crea_la_prima_pagina(nav, db, cantina, modulo):
    page, pagina = nav.page, f"/app/ai/{modulo}/prova"
    elemento, arrivo, campo = CREA[modulo]
    entra(nav, cantina)
    if modulo == "link":
        accetta(page)
    scegli_grafica(db, cantina, modulo)
    page.goto(pagina)
    with nav.controllo(pagina, elemento, f"si apre {arrivo}"):
        page.get_by_role("link", name=elemento, exact=True).click()
        expect(page).to_have_url(BASE + arrivo)
        if modulo == "wine":
            expect(page).to_have_title("QRFACILE · Nuovo lotto")
        else:
            expect(page.locator(campo or f'[name="{MODULI[modulo]["titolo"]}"]')).to_have_count(1)


def prova_crea_la_prima_etichetta(nav, db, cantina):
    page = nav.page
    entra(nav, cantina)
    scegli_grafica(db, cantina, "wine")
    page.goto("/app/ai/wine/prova")
    with nav.controllo("/app/ai/wine/prova", "Crea la prima etichetta", "si apre la nuova etichetta"):
        page.get_by_role("link", name="Crea la prima etichetta", exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/new-wine-master")
        expect(page).to_have_title("QRFACILE · Nuova etichetta")
