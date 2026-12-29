"""Ultime voci mai premute, o non da tutti i ruoli: «Home» nella pagina dell'invito non ricordato, «Accedi» nei Prezzi, accesso dalla registrazione dello studio."""
from __future__ import annotations

import pytest
from ambiente import BASE
from passi_admin_studio import entra
from passi_comuni2 import RUOLI, persona, rientra
from playwright.sync_api import expect
from prova_g6_sito_accesso import in_testata, nella_sua_area
from prova_g7_ruoli_c_inviti import invito_dello_studio
from prova_g8_accesso import entrato, nello_schermo  # noqa: F401 - entrato e' una fixture
from prova_g8_centro_inviti import invito
from prova_g8_invito import INVITO, stato_invito
from prova_ruoli import invito_diretto
from sito import controlla_contenuto

pytestmark = pytest.mark.area("g11_voci")
DECIDI, REGISTRA = "/app/invite/decide", "/register-studio"


@pytest.mark.parametrize("ruolo", ["visitatore", *RUOLI])
def prova_g11_home_dall_invito_non_ricordato(nav, db, ruolo):
    page = nav.page
    if ruolo != "visitatore":
        entra(nav, persona(db, ruolo))
    nav.ammetti("404")
    # La pagina si apre dentro il controllo: lo stesso indirizzo mostra anche l'invito, e le distingue il codice 404.
    with nav.controllo(INVITO, "Home", "dalla testata si apre la pagina iniziale", ruolo, "/"):
        assert page.goto(INVITO).status == 404
        expect(page.get_by_role("heading", level=1)).to_have_text("Riapri il link dell’invito")
        expect(page.get_by_role("link", name="Riapri l’invito", exact=True)).to_have_count(0)  # solo dopo una risposta inviata
        nello_schermo(page)
        in_testata(page, "Home").click()
        expect(page).to_have_url(f"{BASE}/")
        controlla_contenuto(page, "/")


@pytest.mark.parametrize("ruolo", [r for r in RUOLI if r != "business"])  # l'azienda e il visitatore non possono rispondere
def prova_g11_home_dopo_una_risposta_arrivata_tardi(nav, dsn, db, cantina, nuovo_studio, ruolo):
    page, account = nav.page, cantina if ruolo == "cantina" else persona(db, ruolo)
    if ruolo == "cantina":
        link = invito_dello_studio(dsn, nuovo_studio(), account["email"])[1]
    else:  # ogni account risponde solo all'invito del suo tipo
        link = invito(dsn, "collaborator" if ruolo == "collaboratore" else "studio", {**cantina, "role": "winery"}, account["email"], cantina["cantina_id"])
    numero = db.execute("SELECT id FROM invites WHERE invitee_email=%s", (account["email"],)).fetchone()["id"]
    entra(nav, account)
    page.goto(link)
    page.context.clear_cookies(name="invite_resume")  # passano piu' di 30 minuti
    nav.ammetti("404")
    page.get_by_role("button", name="Accetta invito", exact=True).click()
    expect(page.get_by_role("heading", level=1)).to_have_text("Riapri l’invito")
    nello_schermo(page)
    with nav.controllo(DECIDI, "Home", "dalla testata si apre la pagina iniziale", ruolo, "/"):
        in_testata(page, "Home").click()
        expect(page).to_have_url(f"{BASE}/")
        controlla_contenuto(page, "/")
    assert stato_invito(db, numero) == "pending"


def prova_g11_accedi_dai_prezzi(nav, db):
    page, account = nav.page, persona(db, "studio")
    page.goto("/pricing")
    nello_schermo(page)
    with nav.controllo("/pricing", "Accedi", "si apre il modulo di accesso", "visitatore", "/login"):
        in_testata(page, "Accedi").click()
        expect(page).to_have_url(f"{BASE}/login")
        controlla_contenuto(page, "/login")
    rientra(page, account)
    nella_sua_area(page, account)


@pytest.mark.parametrize("ruolo", list(RUOLI))
def prova_g11_dalla_registrazione_studio_chi_e_entrato_ritrova_l_invito(nav, dsn, db, cantina, entrato, ruolo):  # noqa: F811
    """Chi e' gia' entrato non deve rifare l'accesso: «Accedi» e «Ho già un account» lo riportano all'invito aperto."""
    page, account = nav.page, entrato(ruolo)
    numero, link = invito_diretto(dsn, cantina, account, {"can_view": True})
    page.goto(link)
    for nome, zona in (("Accedi", ".topbar-actions"), ("Ho già un account", f'form[action="{REGISTRA}"]')):
        page.goto(f"{REGISTRA}?next={INVITO}")
        nello_schermo(page)
        with nav.controllo(REGISTRA, nome, "si ritrova l'invito aperto, senza rifare l'accesso", ruolo, f"/login?next={INVITO}"):
            page.locator(zona).get_by_role("link", name=nome, exact=True).click()
            expect(page).to_have_url(BASE + INVITO)
            expect(page.locator("main")).to_contain_text("Sei stato invitato")
    assert stato_invito(db, numero) == "pending"
