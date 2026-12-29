"""Chi lavora e chi è invitato: ricerca, cruscotto, scheda del lotto e scheda dell'etichetta dicono la stessa cosa."""
from __future__ import annotations

import os

import pytest
from aiuti_etichette import assegna, collega, entra, prepara, testo_pagina  # noqa: F401 - prepara e' una fixture
from area_g8_vista_altre import misura_vista
from playwright.sync_api import expect
from prova_g11_affidi import revoca
from prova_g5_admin_cantina import nello_schermo

pytestmark = pytest.mark.area("g12_gestione")
CASA, CERCA, NOTA = "/app/dashboard", "/app/labels/search", "C’è un invito in attesa"


@pytest.fixture(autouse=True)
def misura(nav):
    misura_vista(nav)


@pytest.fixture
def lotto(dsn, db, cantina, nuovo_studio, prepara):  # noqa: F811
    """Un'etichetta affidata a uno studio e un altro studio invitato per tutto il vino."""
    dati, primo, invitato = prepara("bozza"), nuovo_studio(), nuovo_studio()
    collega(db, cantina, primo)
    assegna(db, dati["l"], primo)
    os.environ["DATABASE_URL"] = dsn
    from qrfacile_app.services.invitations import create_invitation

    invito = create_invitation(invite_type="wine", inviter={"id": cantina["id"], "role": "winery"}, recipient_email=invitato["email"],
                               winery_id=cantina["cantina_id"], wine_id=dati["w"], permissions={"can_view": True})
    return {**dati, "invito": invito["id"], "studio": primo}


def apri_gestione(page):
    """Nella scheda del lotto il riquadro sta sotto «Altre opzioni»."""
    if not page.locator("#gestione-grafica").is_visible():
        page.locator("#altre-opzioni > summary").click()
    expect(page.locator("#gestione-grafica")).to_be_visible()


def stati(page, lotto):
    """Apre le quattro pagine e restituisce, una per volta, il riquadro che dice chi lavora."""
    for indirizzo, riquadro in ((f"{CASA}?view=full", f"#wine-{lotto['w']} .dashboardManagementText"), (CERCA, ".labelManagement"),
                                (f"/app/wine/{lotto['w']}", "#gestione-grafica .wineHubCardHead"), (f"/app/label/{lotto['l']}", "main")):
        page.goto(indirizzo)
        if riquadro.startswith("#gestione-grafica"):
            apri_gestione(page)
        expect(page.locator(riquadro)).to_be_visible()
        yield page.locator(riquadro)
        nello_schermo(page)


def prova_g12_la_cantina_legge_lo_stesso(nav, cantina, lotto):
    page = nav.page
    entra(nav, cantina)
    with nav.controllo(CASA, "gestione", "studio e invito in attesa si leggono insieme nelle quattro pagine"):
        for riquadro in stati(page, lotto):
            expect(riquadro).to_contain_text(lotto["studio"]["nome"])
            expect(riquadro).to_contain_text(NOTA)
    page.goto(CERCA)
    with nav.controllo(CERCA, "Cerca", "il filtro «Invito in attesa» trova l'etichetta e la riga dice anche di chi è"):
        page.get_by_label("Chi lavora").select_option("pending")
        page.get_by_role("button", name="Cerca", exact=True).click()
        expect(page.locator(".labelManagement")).to_contain_text(lotto["studio"]["nome"])
        expect(page.locator(".labelManagement")).to_contain_text(NOTA)
    page.goto(f"/app/wine/{lotto['w']}")
    with nav.controllo("/app/wine/…", "Salva", "«Gestisco io» toglie lo studio: resta l'invito, uguale nelle quattro pagine"):
        apri_gestione(page)
        page.locator("#gestione-grafica select").select_option("self")
        page.locator("#gestione-grafica").get_by_role("button", name="Salva", exact=True).click()
        expect(page.locator("#gestione-grafica")).to_contain_text("Invito in attesa")
        for riquadro in stati(page, lotto):
            expect(riquadro).to_contain_text("Invito in attesa")
            expect(riquadro).not_to_contain_text(lotto["studio"]["nome"])
        expect(testo_pagina(page)).to_contain_text("un invito per tutto il vino")
    with nav.controllo("/app/invitations", "Revoca", "revocato l'invito, le quattro pagine non ne parlano più"):
        revoca(page, lotto["invito"])
        for riquadro in stati(page, lotto):
            expect(riquadro).not_to_contain_text("nvito in attesa")


def prova_g12_lo_studio_non_sa_degli_altri(nav, lotto):
    page = nav.page
    entra(nav, lotto["studio"])
    with nav.controllo(CASA, "gestione", "lo studio legge solo di sé, mai dell'invito", "studio"):
        for riquadro in stati(page, lotto):
            expect(riquadro).to_contain_text(lotto["studio"]["nome"])
            expect(testo_pagina(page)).not_to_contain_text("nvito in attesa")


def prova_g12_riciclabilita_nel_cruscotto(nav, cantina, lotto):
    page = nav.page
    entra(nav, cantina)
    page.goto(f"{CASA}?view=full")
    with nav.controllo(CASA, "Riciclabilità", "stessa parola di scheda e controllo finale"):
        expect(page.locator(f"#wine-{lotto['w']} .dashboardChecks")).to_contain_text("Riciclabilità")
        expect(testo_pagina(page)).not_to_contain_text("Riciclo")
        nello_schermo(page)
