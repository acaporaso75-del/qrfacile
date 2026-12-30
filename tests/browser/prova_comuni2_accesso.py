"""Registrazione con email gia' usata, etichetta non pubblicata, condizioni e preventivo nei prezzi, per ogni ruolo."""
from __future__ import annotations

import re

import pytest
from aiuti_etichette import crea_etichetta
from ambiente import BASE, VINO
from passi_admin_studio import entra
from passi_comuni2 import INTERNI, da_lavoro, persona, rientra
from playwright.sync_api import expect
from sito import controlla_contenuto
from strumenti import vino

pytestmark = pytest.mark.area("comuni2_accesso")
CAMPI = {
    "/register-studio": {"Ragione sociale": "Studio Doppio", "Partita IVA": "12345678903", "Codice SDI": "ABC1234",
                         "Nome del referente": "Ada Prova", "Telefono del referente": "+39 333 0000000"},
    "/register-winery": {"Nome cantina": "Cantina Doppia"},
}
CREA = {"/register-studio": "Crea account Studio", "/register-winery": "Crea account Cantina"}


def registra(page, pagina, account):
    """Chi ha gia' un account prova a crearne un altro con la stessa email."""
    page.goto(f"{pagina}?next=/app/invitations")
    email = "Email di accesso" if pagina == "/register-studio" else "Email"
    for nome, valore in {email: account["email"], "Password": account["parola"], "Conferma password": account["parola"], **CAMPI[pagina]}.items():
        page.get_by_label(nome, exact=True).fill(valore)
    for casella in ("terms_accepted", "privacy_acknowledged"):
        page.locator(f"input[name={casella}]").check()
    page.get_by_role("button", name=CREA[pagina]).click()
    expect(page.locator("#email-error")).to_contain_text("Email già registrata.")


@pytest.mark.parametrize("pagina", CAMPI)
@pytest.mark.parametrize("ruolo", ["visitatore", *INTERNI])
def prova_email_gia_registrata(nav, db, ruolo, pagina):
    page = nav.page
    nav.ammetti("422")  # la risposta con l'errore, letta senza ricaricare la pagina
    account = persona(db, "cantina" if ruolo == "visitatore" else ruolo)
    if ruolo != "visitatore":
        entra(nav, account)
    quanti = db.execute("SELECT count(*) AS n FROM users").fetchone()["n"]
    registra(page, pagina, account)
    with nav.controllo(pagina, "Password dimenticata?", "si apre il recupero; nessun secondo account", ruolo):
        page.locator("#email-error").get_by_role("link", name="Password dimenticata?", exact=True).click()
        expect(page).to_have_url(f"{BASE}/forgot-password")
        controlla_contenuto(page, "/forgot-password")
        assert db.execute("SELECT count(*) AS n FROM users").fetchone()["n"] == quanti
    registra(page, pagina, account)
    with nav.controllo(pagina, "Accedi", "si accede e si arriva dove si voleva andare", ruolo, "/login?next={form.login_next}"):
        page.locator("#email-error").get_by_role("link", name="Accedi", exact=True).click()
        if ruolo == "visitatore":  # chi e' gia' entrato ci arriva senza rifare l'accesso
            expect(page).to_have_url(f"{BASE}/login?next=/app/invitations")
            rientra(page, account)
        expect(page).to_have_url(f"{BASE}/app/invitations")
        expect(page.locator(".sidebarUserEmail")).to_have_text(account["email"])


@pytest.mark.parametrize("ruolo", INTERNI)
def prova_etichetta_non_pubblicata(nav, db, cantina, bozza, ruolo):
    page, slug, account = nav.page, vino(db, bozza)["slug"], persona(db, ruolo)
    da_lavoro(db, account, cantina, crea_etichetta(db, cantina, bozza))
    entra(nav, account)
    page.goto(f"/e/{slug}")
    with nav.controllo("/e/…", "Accedi per completare o vedere l’anteprima", "chi e' entrato apre subito l'anteprima di questo vino", ruolo):
        page.get_by_role("link", name="Accedi per completare o vedere l’anteprima").click()
        expect(page).to_have_url(f"{BASE}/preview/{slug}")
        expect(page.get_by_text(VINO).first).to_be_visible()


def prova_etichetta_di_altri(nav, db, bozza):
    page, slug, estraneo = nav.page, vino(db, bozza)["slug"], persona(db, "studio")
    nav.ammetti("403")
    entra(nav, estraneo)
    page.goto(f"/e/{slug}")
    with nav.controllo("/e/…", "Accedi per completare o vedere l’anteprima", "uno studio estraneo non vede il vino, anche se e' entrato", "studio"):
        page.get_by_role("link", name="Accedi per completare o vedere l’anteprima").click()
        expect(page.get_by_role("heading", name="Accesso non consentito")).to_be_visible()
        expect(page.get_by_text(VINO)).to_have_count(0)


CONDIZIONI = {"condizioni di acquisto": "/terms", "richiedi preventivo": "/support"}


@pytest.mark.parametrize("ruolo", ["cantina", *INTERNI])
def prova_condizioni_nei_prezzi(nav, db, ruolo):
    """Le condizioni stanno accanto al pagamento: chi non paga qui trova al loro posto la richiesta di preventivo."""
    page, account = nav.page, persona(db, ruolo)
    entra(nav, account)
    page.goto("/pricing")
    if ruolo == "cantina":
        voci = CONDIZIONI
    else:
        voci = {"Chiedi un preventivo all’assistenza": "/support?subject=Pacchetto%20Studio%20multi-cantina", "richiedi un preventivo": "/support"}
        for nome in CONDIZIONI:
            expect(page.get_by_role("link", name=nome, exact=True)).to_have_count(0)
    for nome, arrivo in voci.items():
        with nav.controllo("/pricing", nome, f"apre {arrivo}, senza ordini", ruolo, arrivo):
            page.goto("/pricing")
            page.get_by_role("link", name=nome, exact=True).first.click()
            expect(page).to_have_url(BASE + arrivo)
            controlla_contenuto(page, arrivo)
            page.go_back()
            expect(page).to_have_url(re.compile("/pricing$"))
            assert db.execute("SELECT count(*) AS n FROM orders WHERE user_id=%s", (account["id"],)).fetchone()["n"] == 0
