"""Prezzi: ogni ruolo sa prima di premere che cosa succede, e chi è già entrato trova «La tua area». PayPal finto e locale."""
from __future__ import annotations

import pytest
from ambiente import BASE
from area_g7_prezzi_testi import A_PREVENTIVO, ARRIVO_PREVENTIVO, ASSISTENZA, AZIENDA, PACCHETTI, PREVENTIVO
from finto_paypal import chromium, dai_profilo_fiscale, ordini, paypal, su_paypal  # noqa: F401 - fixture comprese
from passi_admin_studio import entra
from passi_comuni2 import persona
from playwright.sync_api import expect
from prova_acquisti import START_PREZZI, prepara
from prova_g6_sito_accesso import AREA, in_testata, nella_sua_area
from sito import controlla_contenuto
from strumenti_moduli import larghezza_in_piu

pytestmark = pytest.mark.area("g7_prezzi")
RUOLI = ("cantina", "studio", "collaboratore", "business", "admin")


def account_di(db, ruolo, cantina):
    return {**cantina, "ruolo": ruolo} if ruolo == "cantina" else persona(db, ruolo)


@pytest.mark.parametrize("ruolo", A_PREVENTIVO)
def prova_g7_a_preventivo(nav, db, cantina, ruolo):
    page, account = nav.page, account_di(db, ruolo, cantina)
    entra(nav, account)
    page.goto("/pricing")
    schede = page.locator(".priceCard")
    expect(schede.get_by_role("link", name=PREVENTIVO, exact=True)).to_have_count(3)
    expect(schede.locator("form, button")).to_have_count(0)
    assert larghezza_in_piu(nav, page) == 0
    for numero in range(3):
        with nav.controllo("/pricing", PREVENTIVO, f"scheda {numero + 1}: si apre l'assistenza con la richiesta già scritta", ruolo, ARRIVO_PREVENTIVO):
            page.goto("/pricing")
            schede.nth(numero).get_by_role("link", name=PREVENTIVO, exact=True).click()
            expect(page).to_have_url(BASE + ARRIVO_PREVENTIVO)
            controlla_contenuto(page, "/support")
            expect(page.get_by_text("Richiesta: Pacchetto Studio multi-cantina")).to_be_visible()
    assert ordini(db, account) == []


def prova_g7_azienda(nav, db, cantina):
    page, account = nav.page, account_di(db, "business", cantina)
    entra(nav, account)
    page.goto("/pricing")
    schede = page.locator(".priceCard")
    expect(schede.filter(has_text=AZIENDA)).to_have_count(3)
    expect(schede.locator("form, button")).to_have_count(0)
    assert larghezza_in_piu(nav, page) == 0
    for numero, pacchetto in enumerate(PACCHETTI):
        arrivo = f"/support?subject={pacchetto}"
        with nav.controllo("/pricing", ASSISTENZA, f"scheda {pacchetto}: il motivo è scritto e si apre l'assistenza", "business", arrivo):
            page.goto("/pricing")
            schede.nth(numero).get_by_role("link", name=ASSISTENZA, exact=True).click()
            expect(page).to_have_url(BASE + arrivo)
            controlla_contenuto(page, "/support")
    assert ordini(db, account) == []


def prova_g7_cantina_compra(nav, db, cantina, paypal):  # noqa: F811
    page = nav.page
    dai_profilo_fiscale(db, cantina)
    entra(nav, cantina)
    page.goto("/pricing")
    expect(page.locator(".priceCard [data-paypal-submit]")).to_have_text(["Acquista"] * 3)
    expect(page.locator(".priceCard .note")).to_have_count(0)
    assert larghezza_in_piu(nav, page) == 0
    with nav.controllo("/pricing", START_PREZZI, "la cantina arriva a PayPal come sempre", "cantina"):
        prepara(page, START_PREZZI, "/pricing").click()
        su_paypal(page, "29,00")
        assert len(ordini(db, cantina)) == 1


def prova_g7_visitatore(nav):
    page = nav.page
    risposta = page.goto("/pricing")
    assert "no-store" not in risposta.headers.get("cache-control", "") and "cookie" in risposta.headers["vary"].lower()
    expect(page.locator(".priceCard [data-paypal-submit]")).to_have_text(["Acquista"] * 3)
    expect(page.get_by_role("link", name=AREA, exact=True)).to_have_count(0)
    assert larghezza_in_piu(nav, page) == 0
    with nav.controllo("/pricing", START_PREZZI, "il visitatore passa dall'accesso come sempre", "visitatore", "/login"):
        prepara(page, START_PREZZI, "/pricing").click()
        page.wait_for_url("**/login?**")
        controlla_contenuto(page, "/login")
    with nav.controllo("/pricing", "Accedi", "il visitatore trova «Accedi» e il modulo", "visitatore", "/login"):
        page.goto("/pricing")
        in_testata(page, "Accedi").click()
        expect(page).to_have_url(f"{BASE}/login")
        controlla_contenuto(page, "/login")


@pytest.mark.parametrize("ruolo", RUOLI)
def prova_g7_la_tua_area(nav, db, cantina, ruolo):
    page, account = nav.page, account_di(db, ruolo, cantina)
    entra(nav, account)
    with nav.controllo("/pricing", AREA, "in testata al posto di «Accedi»: apre l'area di chi è entrato", ruolo):
        risposta = page.goto("/pricing")
        assert risposta.headers["cache-control"] == "private, no-store" and "cookie" in risposta.headers["vary"].lower()
        expect(page.locator('a[href="/login"]')).to_have_count(0)
        assert larghezza_in_piu(nav, page) == 0
        in_testata(page, AREA).click()
        nella_sua_area(page, account)
