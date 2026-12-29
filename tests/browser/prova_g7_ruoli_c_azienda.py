"""Centro Moduli dell'azienda con tutto acceso: riquadri, grafiche, piani, crediti e uscita. PayPal finto e locale."""
from __future__ import annotations

import prova_cantina_moduli
import pytest
from ambiente import BASE
from area_g5_ruoli_app import db, nav, persona, ruoli, solo  # noqa: F401 - fixture comprese
from finto_paypal import chromium, ordini, paypal, su_paypal  # noqa: F401 - fixture comprese
from passi_comuni2 import sessioni
from playwright.sync_api import expect
from prova_acquisti_piani import attivi, tabelle_dei_piani  # noqa: F401 - fixture automatica
from prova_cantina_moduli import conferma, entrata, prova_grafiche_e_piani_dal_menu, prova_paga_un_piano, tutto_acceso  # noqa: F401
from sito import controlla_contenuto
from strumenti import pulsante_uscita
from strumenti_moduli import attendi

pytestmark = pytest.mark.area("g7_ruoli_c_azienda")
chi = ruoli("business")
CENTRO = "/app/start"

prova_riquadro_del_modulo = solo(prova_cantina_moduli.prova_riquadro_del_modulo, "modulo",
                                 ["link", "marketing", "vcard", "menu", "quiz", "warehouse", "events"])


@pytest.fixture
def cantina(persona):  # noqa: F811
    """Le prove sono scritte per la cantina: qui entra l'azienda, che non ne ha una."""
    return persona


def prova_g7c_attiva_wine_crediti_e_uscita(nav, db, entrata):  # noqa: F811
    page = nav.page
    page.goto(CENTRO)
    riquadro = page.locator("button[name=mode][value=wine_activate]")
    nome = " ".join(riquadro.inner_text().split())
    with nav.controllo(CENTRO, nome, "si apre la pagina che attiva Wine, con il nome della cantina da scrivere", destinazione="/app/start/select"):
        riquadro.click()
        expect(page).to_have_url(f"{BASE}/app/modules/wine/activate")
        expect(page.get_by_label("Nome della cantina")).to_be_editable()
    page.goto(CENTRO)
    with nav.controllo(CENTRO, "Crediti", "si aprono i crediti dell'azienda"):
        page.locator(".topbar-actions").get_by_role("link", name="Crediti", exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/billing")
        expect(page.get_by_role("heading", name="Crediti e acquisti", exact=True).first).to_be_visible()
    page.goto(CENTRO)
    voce = page.locator('.sidebar .navItem[href="/app/business-cards"]')
    nome = " ".join(voce.inner_text().split())
    with nav.controllo(CENTRO, nome, "si aprono i biglietti da visita", destinazione="/app/business-cards"):
        voce.click()
        expect(page).to_have_url(f"{BASE}/app/business-cards")
        expect(page.get_by_role("heading", name="Biglietti da visita digitali").first).to_be_visible()
    page.goto(CENTRO)
    with nav.controllo(CENTRO, "Logout", "sessione cancellata e si arriva all'accesso"):
        pulsante_uscita(page, "Logout", ".topbar-actions").click()
        expect(page).to_have_url(f"{BASE}/login")
        controlla_contenuto(page, "/login")
        assert sessioni(db, entrata) == 0


@pytest.mark.parametrize("sku, prezzo", [("menu", "49,00"), ("warehouse", "99,00"), ("professional", "24,90"), ("business", "9,90")])
def prova_g7c_paga_gli_altri_prezzi(nav, db, paypal, entrata, sku, prezzo):  # noqa: F811
    page, paga = nav.page, f"Paga {prezzo} € con PayPal"
    page.goto(f"/app/piani?sku={sku}")
    with nav.controllo("/app/piani", paga, f"PayPal chiede {prezzo} € e si attiva un solo piano"):
        conferma(page)
        page.get_by_role("button", name=paga, exact=True).click()
        su_paypal(page, prezzo)
        page.get_by_role("link", name="Paga ora").click()
        attendi(page, lambda: attivi(db, entrata), "piano non attivato")
        piano, = attivi(db, entrata)
        ordine, = ordini(db, entrata)
        assert (piano["sku"], ordine["status"]) == (sku, "paid") and piano["amount_cents"] == ordine["amount_cents"] == int(prezzo.replace(",", ""))
