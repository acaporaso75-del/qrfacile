"""Il visitatore preme «Accedi» in ogni vetrina e, con la sessione scaduta, «Acquista» nei prezzi. PayPal finto e locale."""
from __future__ import annotations

import re

import pytest
from ambiente import BASE
from finto_paypal import chromium, dai_profilo_fiscale, ordini, paypal, su_paypal  # noqa: F401 - fixture comprese
from passi_admin_studio import entra, scade_la_sessione
from passi_comuni2 import rientra
from playwright.sync_api import expect
from prova_acquisti import START_PREZZI, prepara
from prova_g6_sito_accesso import AREA, in_testata
from sito import controlla_contenuto
from strumenti_moduli import larghezza_in_piu

pytestmark = pytest.mark.area("g8_vetrine")
IN_ARRIVO = ("/menu", "/quiz", "/warehouse", "/events")


def al_modulo(page):
    expect(page).to_have_url(f"{BASE}/login")
    controlla_contenuto(page, "/login")
    expect(page.get_by_label("Email", exact=True)).to_be_editable()


@pytest.mark.parametrize("pagina", ["/", "/wine", "/link", *IN_ARRIVO, "/pricing"])
def prova_g8_accedi_in_testata(nav, pagina):
    page = nav.page
    page.goto(pagina)
    assert larghezza_in_piu(nav, page) == 0
    with nav.controllo(pagina, "Accedi", "in testata: si apre il modulo di accesso", "visitatore", "/login"):
        in_testata(page, "Accedi").click()
        al_modulo(page)


@pytest.mark.parametrize("pagina", IN_ARRIVO)
def prova_g8_accedi_nel_riquadro(nav, pagina):
    page = nav.page
    page.goto(pagina)
    with nav.controllo(pagina, "Accedi", "nel riquadro del modulo in arrivo: si apre il modulo di accesso", "visitatore", "/login"):
        page.locator(".futureActions").get_by_role("link", name="Accedi", exact=True).click()
        al_modulo(page)


def prova_g8_acquista_con_la_sessione_scaduta(nav, db, cantina, paypal):  # noqa: F811
    page = nav.page
    dai_profilo_fiscale(db, cantina)
    entra(nav, cantina)
    scade_la_sessione(db, cantina)
    pulsante = prepara(page, START_PREZZI, "/pricing")
    in_testata(page, "Accedi").wait_for()
    expect(page.get_by_role("link", name=AREA, exact=True)).to_have_count(0)
    with nav.controllo("/pricing", START_PREZZI, "sessione scaduta: chiede di entrare, senza creare ordini", "visitatore"):
        pulsante.click()
        expect(page).to_have_url(re.compile(r"/login\?next=/pricing&expired=1$"))
        expect(page.get_by_text("La sessione è scaduta. Accedi di nuovo.")).to_be_visible()
        assert ordini(db, cantina) == []
    rientra(page, cantina)
    expect(page).to_have_url(f"{BASE}/pricing")
    with nav.controllo("/pricing", START_PREZZI, "dopo il nuovo accesso si torna ai prezzi e l'acquisto arriva a PayPal", "cantina"):
        prepara(page, START_PREZZI, "/pricing").click()
        su_paypal(page, "29,00")
        assert len(ordini(db, cantina)) == 1
