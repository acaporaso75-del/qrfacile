"""Galleria degli otto moduli nella home servita dall'app, con le grafiche AI di esempio accese."""
from __future__ import annotations

import pytest
from ambiente import BASE
from area_g4_sito import con_tab
from area_g8_allinea import ATTIVA
from playwright.sync_api import expect
from prova_sito_accesi import ARRIVI_QUI, AZIENDALI, GALLERIA, controlla, moduli_accesi  # noqa: F401 - fixture compresa
from sito import nomi

pytestmark = pytest.mark.area("g4_galleria")
AI = "Prova le tre grafiche AI →"
NOMI_AI = {"wine": "Wine", "link": "Link", "marketing": "Marketing", "vcard": "Biglietti", "menu": "Menù", "events": "Eventi",
           "quiz": "Quiz", "warehouse": "Magazzino"}
ESEMPI_AI = {"wine": "Falanghina del Sannio", "link": "Collezione Casa", "marketing": "Benvenuta in boutique", "vcard": "Luca Ferri",
             "menu": "Coppa due gusti", "events": "Jazz sotto le stelle", "quiz": "Qual è il pianeta rosso?", "warehouse": "Dischi freno"}


def voci(chiave):
    aziendali = AZIENDALI if chiave in ("marketing", "menu", "events", "quiz", "warehouse") else {}
    return {AI: f"/ai-demo/{chiave}", **GALLERIA[chiave][2], **aziendali}


def controlla_arrivo(page, chiave, arrivo):
    if not arrivo.startswith("/ai-demo/"):
        controlla(page, arrivo)
        return
    expect(page).to_have_title(f"QRFacile AI · {NOMI_AI[chiave]}")
    expect(page.get_by_role("heading", level=1)).to_have_text(f"{NOMI_AI[chiave]} su misura")
    if chiave == "wine":  # nel menu Wine porta ai vini, non a questo esempio: nessuna voce indica la pagina aperta
        expect(page.locator("nav [aria-current]")).to_have_count(0)
        expect(page.locator("nav").get_by_role("link", name="Wine", exact=True)).to_have_attribute("href", ATTIVA)
    else:
        expect(page.locator('nav [aria-current="page"]')).to_have_attribute("href", arrivo)
    expect(page.locator(".concept h3")).to_have_text([ESEMPI_AI[chiave]] * 3)


def scegli(page, chiave):
    page.goto("/")
    page.locator(".q8pick label", has=page.locator(f"input[value={chiave}]")).click()
    expect(page.locator(".q8 article:visible")).to_have_count(1)
    expect(page.locator(f"#sample-{chiave}")).to_be_visible()


@pytest.mark.parametrize("chiave", GALLERIA)
def prova_collegamenti(nav, chiave):
    page, attese = nav.page, voci(chiave)
    pannello = page.locator(f"#sample-{chiave}")
    scegli(page, chiave)
    expect(pannello.get_by_role("heading", level=2)).to_have_text(GALLERIA[chiave][1])
    trovati = nomi(page, f"#sample-{chiave}")
    assert set(trovati) == set(attese), f"collegamenti diversi: {set(trovati) ^ set(attese)}"
    for nome in trovati:
        arrivo = attese[nome]
        with nav.controllo("/", nome, f"modulo {chiave}: apre {arrivo}", "visitatore", arrivo.removeprefix("/login?next=")):
            scegli(page, chiave)
            pannello.get_by_role("link", name=nome, exact=True).click()
            expect(page).to_have_url(BASE + arrivo)
            controlla_arrivo(page, chiave, arrivo)


def prova_da_tastiera(nav):
    """Con Tab si entra nella scelta, con le frecce si cambia modulo, con Tab e Invio si apre l'esempio."""
    page = nav.page
    for passi, chiave in enumerate(GALLERIA_IN_ORDINE):
        with nav.controllo("/", AI, f"da sola tastiera, modulo {chiave}: apre l'esempio", "visitatore", f"/ai-demo/{chiave}"):
            page.goto("/")
            scelta = page.locator("input[name=qrGallery]:checked")
            for _ in range(20):
                page.keyboard.press("Tab")
                if scelta.evaluate("e => e === document.activeElement"):
                    break
            for _ in range(passi):
                page.keyboard.press("ArrowRight")
            scelto = page.locator(f"input[name=qrGallery][value={chiave}]")
            expect(scelto).to_be_focused()
            expect(scelto).to_be_checked()
            assert scelto.evaluate("e => getComputedStyle(e.nextElementSibling).outlineStyle") == "solid"
            con_tab(page, page.locator(f"#sample-{chiave}").get_by_role("link", name=AI, exact=True),
                    4 if chiave == "wine" else 1)  # Wine mette prima i vini, la registrazione e i prezzi
            page.keyboard.press("Enter")
            expect(page).to_have_url(f"{BASE}/ai-demo/{chiave}")
            controlla_arrivo(page, chiave, f"/ai-demo/{chiave}")


GALLERIA_IN_ORDINE = ("wine", "link", "marketing", "vcard", "menu", "events", "quiz", "warehouse")
