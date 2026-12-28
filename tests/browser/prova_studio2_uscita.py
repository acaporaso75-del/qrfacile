"""Pagine dello studio: Menu e Logout della testata nei casi difficili, doppio clic, altra scheda e sessione scaduta."""
from __future__ import annotations

import re

import pytest
from aiuti_etichette import crea_etichetta
from passi_admin_studio import entra, scade_la_sessione
from passi_comuni2 import ACCESSO, da_lavoro, menu_in_alto, persona, sessioni, tabella_commissioni, uscita
from playwright.sync_api import expect

pytestmark = pytest.mark.area("studio2_uscita")
PAGINE = ("/studio", "/studio/commissions", "/studio/settings", "/studio/winery/…")


@pytest.fixture(scope="session", autouse=True)
def commissioni(dsn):
    tabella_commissioni(dsn)


@pytest.fixture(params=["studio", "collaboratore"])
def account(request, db, cantina, bozza):
    grafico = persona(db, request.param)
    da_lavoro(db, grafico, cantina, crea_etichetta(db, cantina, bozza))
    return grafico


@pytest.mark.parametrize("pagina", PAGINE)
def prova_uscita_con_due_clic(nav, db, cantina, account, pagina):
    page, via = nav.page, pagina.replace("…", str(cantina["cantina_id"]))
    entra(nav, account)
    page.goto(via)
    altra = page.context.new_page()
    altra.goto("/studio")
    with nav.controllo(pagina, "Logout", "due clic: sessione chiusa e nessuna pagina dello studio si riapre", account["ruolo"]):
        uscita(page, ".topbar-actions").dblclick()
        expect(page).to_have_url(ACCESSO)
        assert sessioni(db, account) == 0
        page.go_back()
        expect(page).to_have_url(re.compile(r"/login\?next=" + re.escape(via)))
        expect(page.get_by_text(cantina["nome"])).to_have_count(0)
    with nav.controllo("/studio", "Apri cantina", "da un'altra scheda rimasta aperta chiede di accedere", account["ruolo"]):
        altra.get_by_role("link", name="Apri cantina", exact=True).click()
        expect(altra).to_have_url(re.compile(r"/login\?next=/studio/winery/"))


@pytest.mark.parametrize("pagina", PAGINE[:3])
def prova_menu_con_la_sessione_scaduta(nav, db, account, pagina):
    page = nav.page
    entra(nav, account)
    page.goto(pagina)
    menu = menu_in_alto(page)
    scade_la_sessione(db, account)
    with nav.controllo(pagina, "Menu", "a sessione scaduta chiede di accedere", account["ruolo"]):
        menu.click()
        expect(page).to_have_url(re.compile(r"/login\?next=/app/start"))
        expect(page.get_by_text("La sessione è scaduta. Accedi di nuovo.")).to_be_visible()


@pytest.mark.parametrize("elemento, arrivo, scheda", [
    ("Registrati come Cantina", "/register-winery", False), ("Termini di servizio", "/terms", True),
])
def prova_registrazione_studio_gia_compilata(nav, db, elemento, arrivo, scheda):
    """I due link si premono a modulo gia' scritto: i Termini si leggono in un'altra scheda, senza perdere i dati."""
    page = nav.page
    page.goto("/register-studio")
    page.get_by_label("Ragione sociale", exact=True).fill("Studio in corso")
    with nav.controllo("/register-studio", elemento, f"apre {arrivo} e non crea nulla", "visitatore"):
        if scheda:
            with page.expect_popup() as attesa:
                page.locator('form[action="/register-studio"]').get_by_role("link", name=elemento, exact=True).click()
            expect(attesa.value).to_have_url(re.compile(arrivo + "$"))
            expect(page.get_by_label("Ragione sociale", exact=True)).to_have_value("Studio in corso")
        else:
            page.locator(".topbar-actions").get_by_role("link", name=elemento, exact=True).click()
            expect(page).to_have_url(re.compile(arrivo + "$"))
        assert db.execute("SELECT count(*) AS n FROM studios WHERE company_name='Studio in corso'").fetchone()["n"] == 0
