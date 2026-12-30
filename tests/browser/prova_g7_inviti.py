"""Invito aperto con l'account sbagliato, conferme del centro accessi e strada per invitare un collaboratore."""
from __future__ import annotations

import re

import pytest
from aiuti_etichette import (  # noqa: F401 - prepara e' una fixture
    assegnato,
    collega,
    entra,
    prepara,
    testo_pagina,
)
from ambiente import BASE, crea_account
from passi_comuni2 import RUOLI, persona, rientra, sessioni
from playwright.sync_api import expect
from prova_ruoli import collegamento, invito_diretto

pytestmark = pytest.mark.area("g7_inviti")
CAMBIA = "Esci da questo account"
ASSEGNATO = "Studio o collaboratore assegnato all'etichetta"
DIRETTA = "Fatto: ora se ne occupa direttamente la cantina."


def nello_schermo(page):
    page.wait_for_load_state()  # senza lo stile la larghezza non vale
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


@pytest.mark.parametrize("ruolo", list(RUOLI))
def prova_g7_account_sbagliato(nav, dsn, db, cantina, nuovo_studio, ruolo):
    page, invitato, altro = nav.page, nuovo_studio(), persona(db, ruolo)
    numero, link = invito_diretto(dsn, cantina, invitato, {"can_view": True})
    entra(nav, altro)
    page.goto(link)
    with nav.controllo("/app/invite/studio/accept/…", CAMBIA, "sessione chiusa, si accede con l'account giusto e si torna all'invito", ruolo, "/logout"):
        expect(testo_pagina(page)).to_contain_text("Questo invito è destinato a un altro indirizzo email.")
        expect(page.get_by_role("button", name="Accetta invito")).to_have_count(0)
        assert invitato["email"] not in page.content()
        nello_schermo(page)
        page.get_by_role("button", name=CAMBIA, exact=True).click()
        expect(page).to_have_url(f"{BASE}/login?next=/app/invite/resume")
        assert sessioni(db, altro) == 0
        rientra(page, invitato)
        expect(page).to_have_url(f"{BASE}/app/invite/resume")
        expect(testo_pagina(page)).to_contain_text(cantina["nome"])
        assert db.execute("SELECT status FROM invites WHERE id=%s", (numero,)).fetchone()["status"] == "pending"
    with nav.controllo("/app/invite/resume", "Accetta invito", "dopo il cambio di account l'invito si accetta", "studio"):
        page.get_by_role("button", name="Accetta invito", exact=True).click()
        expect(page.get_by_text("Invito accettato correttamente")).to_be_visible()
        assert collegamento(db, cantina, invitato) and collegamento(db, cantina, altro) is None


@pytest.mark.parametrize("ruolo", ["cantina", "admin"])
def prova_g7_conferme_del_centro_accessi(nav, db, cantina, nuovo_studio, prepara, ruolo):  # noqa: F811
    dati, primo, secondo, page = prepara("bozza"), nuovo_studio(), nuovo_studio(), nav.page
    collega(db, cantina, primo)
    collega(db, cantina, secondo)
    chi = cantina
    if ruolo == "admin":
        chi = crea_account(db, "admin")
        db.execute("UPDATE users SET admin_active_winery_id=%s WHERE id=%s", (cantina["cantina_id"], chi["id"]))
    entra(nav, chi)
    centro, conferma = f"/app/wine/{dati['w']}/access-center", page.locator(".note-ok[role=status]")
    page.goto(centro)
    expect(conferma).to_have_count(0)
    for pulsante, studio in (("Assegna a studio o collaboratore", primo), ("Cambia studio o collaboratore", secondo)):
        with nav.controllo("/app/wine/…/access-center", pulsante, "assegnato, e la pagina lo conferma", ruolo):
            page.get_by_label(pulsante, exact=True).select_option(str(studio["id"]))
            page.get_by_role("button", name=pulsante, exact=True).click()
            expect(page.locator(".accessWho")).to_contain_text(f"Assegnata a: {studio['nome']}")
            expect(conferma).to_contain_text(ASSEGNATO)
            nello_schermo(page)
            assert assegnato(db, dati["l"])[0] == studio["id"]
    with nav.controllo("/app/wine/…/access-center", "Rimuovi assegnazione · Gestisco io", "tolto, e la pagina lo conferma", ruolo):
        page.get_by_role("button", name="Rimuovi assegnazione · Gestisco io").click()
        expect(conferma).to_contain_text(DIRETTA)
        assert assegnato(db, dati["l"]) is None
    page.goto(f"{centro}?msg=Testo%20scritto%20da%20altri")
    with nav.controllo("/app/wine/…/access-center", "messaggio", "un testo messo nell'indirizzo non compare", ruolo):
        expect(page.locator(".accessWho")).to_be_visible()
        expect(conferma).to_have_count(0)
        expect(testo_pagina(page)).not_to_contain_text("Testo scritto da altri")


def prova_g7_invitare_un_collaboratore(nav, cantina, prepara):  # noqa: F811
    dati, page = prepara("bozza"), nav.page
    entra(nav, cantina)
    page.goto(f"/app/wine/{dati['w']}/access-center")
    with nav.controllo("/app/wine/…/access-center", "Centro inviti", "si apre il Centro inviti, dove si può scegliere «Collaboratore interno»"):
        expect(testo_pagina(page)).to_contain_text("Per invitare un collaboratore")
        nello_schermo(page)
        page.locator(".accessLabelCard").get_by_role("link", name="Centro inviti", exact=True).click()
        expect(page).to_have_url(re.compile("/app/invitations$"))
        page.get_by_label("Tipo di invito").select_option(label="Collaboratore interno")
        expect(page.get_by_role("button", name="Crea invito")).to_be_visible()


@pytest.mark.parametrize("pagina, partenza", [("/app/dashboard", "/app/dashboard"), ("/app/wine/…", "/app/wine/{w}#gestione-grafica")],
                         ids=["cruscotto", "scheda"])
def prova_g7_dal_modulo_per_studi_al_centro_inviti(nav, db, cantina, nuovo_studio, prepara, pagina, partenza):  # noqa: F811
    dati, page = prepara("bozza"), nav.page
    collega(db, cantina, nuovo_studio())
    entra(nav, cantina)
    page.goto(partenza.format(**dati))
    with nav.controllo(pagina, "Salva", "con «+ Invita nuovo Studio» si apre il modulo, che dice dove invitare un collaboratore"):
        scelta = page.get_by_label("Gestione grafica")
        if not scelta.is_visible():
            page.locator("#altre-opzioni > summary").click()
        scelta.select_option("invite")
        page.get_by_role("button", name="Salva", exact=True).click()
        expect(page).to_have_url(re.compile("/app/winery/settings.*#invite-studio$"))
        expect(page.locator("#invite-studio")).to_contain_text("Per invitare un collaboratore apri il Centro inviti.")
        expect(page.get_by_label("Email studio", exact=True)).to_be_in_viewport()
        nello_schermo(page)
    with nav.controllo("/app/winery/settings", "Centro inviti", "si apre il Centro inviti, dove si può scegliere «Collaboratore interno»"):
        page.locator("#invite-studio").get_by_role("link", name="Centro inviti", exact=True).click()
        expect(page).to_have_url(re.compile("/app/invitations$"))
        page.get_by_label("Tipo di invito").select_option(label="Collaboratore interno")
        expect(page.get_by_role("button", name="Crea invito")).to_be_visible()


def prova_g7_l_admin_non_trova_l_indicazione(nav, db):
    page = nav.page
    entra(nav, crea_account(db, "admin"))
    page.goto("/app/winery/settings")
    with nav.controllo("/app/winery/settings", "Centro inviti", "l'admin non ha né il modulo né l'indicazione", "admin"):
        expect(page.get_by_role("heading", name="Studi e collaboratori autorizzati")).to_be_visible()
        expect(page.locator("#invite-studio")).to_have_count(0)
        expect(testo_pagina(page)).not_to_contain_text("Per invitare un collaboratore")
