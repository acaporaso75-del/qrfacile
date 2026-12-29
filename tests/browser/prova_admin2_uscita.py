"""Pagine di amministrazione: Menu e uscita della testata nei casi difficili, doppio clic, altra scheda e sessione scaduta."""
from __future__ import annotations

import re

import pytest
from passi_admin_studio import entra, scade_la_sessione
from passi_comuni2 import ACCESSO, menu_in_alto, persona, sessioni, tabella_commissioni
from playwright.sync_api import expect
from strumenti import pulsante_uscita

pytestmark = pytest.mark.area("admin2_uscita")
PAGINE = ("/admin", "/admin/credits", "/admin/customer/…", "/admin/legacy", "/admin/override-requests", "/admin/payouts")
CON_ESCI = {"/admin", "/admin/credits", "/admin/override-requests"}


def scritta_uscita(pagina: str) -> str:
    return "Esci" if pagina in CON_ESCI else "Logout"


@pytest.fixture(scope="session", autouse=True)
def commissioni(dsn):
    tabella_commissioni(dsn)


@pytest.fixture
def admin(db):
    return persona(db, "admin")


@pytest.mark.parametrize("pagina", PAGINE)
def prova_uscita_con_due_clic(nav, db, cantina, admin, pagina):
    page, via = nav.page, pagina.replace("…", str(cantina["cantina_id"]))
    entra(nav, admin)
    page.goto(via)
    altra = page.context.new_page()
    altra.goto("/admin")
    with nav.controllo(pagina, scritta_uscita(pagina), "due clic: sessione chiusa e nessuna pagina di amministrazione si riapre", "admin"):
        pulsante_uscita(page, scritta_uscita(pagina), ".topbar-actions").dblclick()
        expect(page).to_have_url(ACCESSO)
        assert sessioni(db, admin) == 0
        page.go_back()
        expect(page).to_have_url(re.compile(r"/login\?next=" + re.escape(via)))
        expect(page.locator(".sidebar")).to_have_count(0)
    with nav.controllo("/admin", "Segnalazioni", "da un'altra scheda rimasta aperta chiede di accedere", "admin"):
        altra.locator(".topbar-actions").get_by_role("link", name="Segnalazioni", exact=True).click()
        expect(altra).to_have_url(re.compile(r"/login\?next=/admin/abuse-reports"))


@pytest.mark.parametrize("pagina", ["/admin", "/admin/legacy"])
def prova_menu_con_la_sessione_scaduta(nav, db, admin, pagina):
    page = nav.page
    entra(nav, admin)
    page.goto(pagina)
    menu = menu_in_alto(page)
    scade_la_sessione(db, admin)
    with nav.controllo(pagina, "Menu", "a sessione scaduta chiede di accedere", "admin"):
        menu.click()
        expect(page).to_have_url(re.compile(r"/login\?next=/app/start"))
        expect(page.get_by_text("La sessione è scaduta. Accedi di nuovo.")).to_be_visible()


@pytest.mark.parametrize("pagina", PAGINE)
def prova_accesso_tolto_mentre_lavora(nav, db, cantina, admin, pagina):
    """Tolto il ruolo di amministratore, la pagina gia' aperta non si ricarica."""
    page = nav.page
    nav.ammetti("403")
    entra(nav, admin)
    page.goto(pagina.replace("…", str(cantina["cantina_id"])))
    db.execute("UPDATE users SET role='studio' WHERE id=%s", (admin["id"],))
    with nav.controllo(pagina, "ricarica della pagina", "accesso negato con un messaggio", "studio"):
        assert page.reload().status == 403
        expect(page.get_by_role("heading", name="Accesso non consentito")).to_be_visible()
        expect(page.locator(".sidebar")).to_have_count(0)
