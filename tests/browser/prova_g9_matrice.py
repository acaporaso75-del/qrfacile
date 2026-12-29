"""Voci nuove del giro 9 che nessun'altra prova preme per tutti i ruoli: accesso con un invito aperto, retroetichetta, dati dell'etichetta."""
from __future__ import annotations

import pytest
from aiuti_etichette import SCHEDA, entra, prepara, testo_pagina  # noqa: F401 - prepara e' una fixture
from ambiente import BASE
from passi_comuni2 import INTERNI, RUOLI, da_lavoro, persona, tabella_commissioni
from playwright.sync_api import expect
from prova_accesso import link_recupero
from prova_g8_accesso import entrato, nello_schermo  # noqa: F401 - entrato e' una fixture
from prova_g8_invito import ACCESSO, INVITO, stato_invito
from prova_link import modulo_link  # noqa: F401 - accende QR Link e la registrazione delle aziende
from prova_ruoli import invito_diretto
from prova_stampa_gs1 import app  # noqa: F401 - app con la stampa GS1 accesa

pytestmark = pytest.mark.area("g9_matrice")
LOGIN = f"/login?next={INVITO}"


@pytest.fixture(scope="session", autouse=True)
def commissioni(dsn):
    tabella_commissioni(dsn)


@pytest.mark.parametrize("ruolo", ["visitatore", *RUOLI])
def prova_g9_dal_recupero_si_ritrova_l_invito(nav, dsn, db, posta, cantina, nuovo_studio, entrato, ruolo):  # noqa: F811
    """«Accedi» in testata e «Torna all'accesso» nella pagina: il visitatore va all'accesso, chi e' entrato direttamente all'invito."""
    page, dentro = nav.page, ruolo != "visitatore"
    account = entrato(ruolo) if dentro else nuovo_studio()
    numero, link = invito_diretto(dsn, cantina, account, {"can_view": True})

    def arriva():
        if dentro:
            expect(page).to_have_url(BASE + INVITO)
            expect(page.locator("main")).to_contain_text("Sei stato invitato")
        else:
            expect(page).to_have_url(ACCESSO)
            expect(page.get_by_role("button", name="Entra", exact=True)).to_be_visible()
        assert stato_invito(db, numero) == "pending"

    page.goto(link)
    expect(page.locator("main")).to_contain_text("Sei stato invitato")
    page.goto("/forgot-password")
    nello_schermo(page)
    with nav.controllo("/forgot-password", "Accedi", "dalla testata si ritrova l'invito aperto", ruolo, destinazione=LOGIN):
        page.locator(".topbar-actions").get_by_role("link", name="Accedi", exact=True).click()
        arriva()
    page.goto("/forgot-password")
    with nav.controllo("/forgot-password", "Torna all'accesso", "dalla pagina si ritrova l'invito aperto", ruolo, destinazione=LOGIN):
        page.locator("main").get_by_role("link", name="Torna all'accesso", exact=True).click()
        arriva()
    page.goto("/forgot-password")
    page.get_by_label("Email", exact=True).fill(account["email"])
    page.get_by_role("button", name="Invia link di recupero", exact=True).click()
    expect(page.get_by_role("status")).to_contain_text("Se l’email è registrata, riceverai un link")
    (messaggio,) = posta.attendi(account["email"])
    nuova = link_recupero(messaggio)
    page.goto(nuova)
    nello_schermo(page)
    with nav.controllo("/reset-password", "Accedi", "dalla testata si ritrova l'invito aperto", ruolo, destinazione=LOGIN):
        page.locator(".topbar-actions").get_by_role("link", name="Accedi", exact=True).click()
        arriva()
    page.goto(nuova)
    with nav.controllo("/reset-password", "Torna all'accesso", "dalla pagina si ritrova l'invito aperto", ruolo, destinazione=LOGIN):
        page.locator("main").get_by_role("link", name="Torna all'accesso", exact=True).click()
        arriva()


@pytest.mark.parametrize("ruolo", ["cantina", *INTERNI])
def prova_g9_dalla_retroetichetta_al_lotto(nav, db, cantina, prepara, ruolo):  # noqa: F811
    page, dati = nav.page, prepara("pubblicato")
    account, vino = cantina if ruolo == "cantina" else persona(db, ruolo), f"/app/wine/{dati['w']}"
    if ruolo != "cantina":
        da_lavoro(db, account, cantina, dati["l"])
    entra(nav, account)
    nav.ammetti("409")
    assert page.goto(f"{vino}/retro").status == 409
    nello_schermo(page)
    with nav.controllo("/app/wine/…/retro", "Torna al lotto", "senza EAN si riapre la scheda del lotto", ruolo):
        page.locator("main").get_by_role("link", name="Torna al lotto", exact=True).click()
        expect(page).to_have_url(BASE + vino)
        expect(testo_pagina(page)).to_contain_text(SCHEDA)


def prova_g9_dati_dell_etichetta_per_l_amministratore(nav, db, cantina, prepara):  # noqa: F811
    page, dati, account = nav.page, prepara("pubblicato"), persona(db, "admin")
    da_lavoro(db, account, cantina, dati["l"])
    entra(nav, account)
    page.goto(f"/app/label/{dati['l']}/compliance")
    nello_schermo(page)
    with nav.controllo("/app/label/…/compliance", "Apri i dati obbligatori", "si aprono i dati del lotto", "admin"):
        page.get_by_role("link", name="Apri i dati obbligatori", exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/wine/{dati['w']}/compliance")
        expect(page.get_by_text("Solfiti").first).to_be_visible()
