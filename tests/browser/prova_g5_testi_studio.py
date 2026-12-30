"""Testi: chi è collaboratore legge «collaboratore»; la cantina legge «studi e collaboratori» quando possono essere entrambi."""
from __future__ import annotations

import os
import re

import pytest
from aiuti_collaboratore import (  # noqa: F401 - collaboratore e incarico sono fixture
    RUOLO, collaboratore, collega_persona, incarico, nuovo_collaboratore,
)
from aiuti_etichette import ASSEGNA, assegnato, collegamento_a, entra, prepara, testo_pagina  # noqa: F401 - prepara e' una fixture
from ambiente import BASE, crea_account
from playwright.sync_api import expect

pytestmark = pytest.mark.area("g5_testi_studio")
SOLO_STUDIO = re.compile("studio grafico|tuo studio|questo studio|nessuno studio (?!o )", re.I)
IMPOSTAZIONI = "/app/winery/settings"


def nello_schermo(page):
    page.wait_for_load_state()  # senza lo stile la larghezza non vale
    larga, visibile = page.evaluate("[document.documentElement.scrollWidth, document.documentElement.clientWidth]")
    assert larga <= visibile, (larga, visibile)


def senza_studio(page):
    expect(page.locator("main")).not_to_contain_text(SOLO_STUDIO, use_inner_text=True)
    nello_schermo(page)


def prova_g5_il_collaboratore_legge_collaboratore(nav, cantina, incarico, collaboratore):  # noqa: F811
    dati, page = incarico("bozza"), nav.page
    entra(nav, collaboratore)
    page.goto("/app/start")
    with nav.controllo("/app/start", "ruolo", "il Centro Moduli dice Collaboratore", RUOLO):
        expect(page.locator(".start-summary strong")).to_have_text("Collaboratore")
        senza_studio(page)
    page.goto("/studio")
    with nav.controllo("/studio", "Apri cantina", "l'area parla al collaboratore e apre la cantina", RUOLO):
        expect(page.locator(".studioHero .studioKicker")).to_have_text("Collaboratore")
        senza_studio(page)
        page.get_by_role("link", name="Apri cantina", exact=True).click()
        expect(page.get_by_role("heading", level=1)).to_have_text(cantina["nome"])
        senza_studio(page)
    with nav.controllo("/studio/winery/…", "Apri etichetta", "la scheda dice che lavora come collaboratore", RUOLO):
        page.get_by_role("link", name="Apri etichetta", exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/label/{dati['l']}")
        expect(testo_pagina(page)).to_contain_text("Stai lavorando come collaboratore")
        expect(testo_pagina(page)).to_contain_text("Questa etichetta è assegnata a te.")
        senza_studio(page)
    page.goto(f"/app/label/{dati['l']}/acl")
    with nav.controllo("/app/label/…/acl", "Il tuo accesso", "il ruolo scritto è quello vero", RUOLO):
        expect(testo_pagina(page)).to_contain_text("ruolo: collaboratore")
        senza_studio(page)


@pytest.mark.parametrize("persone, titolo", [
    ("", "Nessuno studio o collaboratore collegato"), ("c", "Collaboratore collegato"), ("sc", "Studi e collaboratori collegati"),
], ids=["nessuno", "collaboratore", "entrambi"])
def prova_g5_impostazioni_dicono_chi_e_collegato(nav, db, cantina, nuovo_studio, persone, titolo):
    page = nav.page
    collegati = [nuovo_studio() if p == "s" else nuovo_collaboratore(db) for p in persone]
    for persona in collegati:
        collega_persona(db, cantina, persona)
    entra(nav, cantina)
    page.goto(IMPOSTAZIONI)
    with nav.controllo(IMPOSTAZIONI, "Studi e collaboratori", "scorre alla sezione e il titolo dice chi è collegato"):
        collegamento_a(page, "Studi e collaboratori", "#studi-grafici").click()
        expect(page.locator("#studi-grafici .h2")).to_be_in_viewport()
        expect(page.locator("#studios-collegati .h2")).to_have_text(titolo)
        nello_schermo(page)
    for persona, lettera in zip(collegati, persone):
        scheda = page.locator("article.wineryStudioCard", has_text=persona["email"])
        expect(scheda.locator(".wineryStudioKicker")).to_have_text("Studio collegato" if lettera == "s" else "Collaboratore collegato")


def prova_g5_studio_invitato_come_collaboratore(nav, db, dsn, cantina, nuovo_studio):
    """Chi si registra dall'invito ha un account Studio: per la cantina che l'ha invitato resta un collaboratore."""
    os.environ["DATABASE_URL"] = dsn
    from qrfacile_app.services.invitations import create_invitation

    persona = nuovo_studio()
    invito = create_invitation(
        invite_type="collaborator", inviter={"id": cantina["id"], "role": "winery"}, recipient_email=persona["email"],
        winery_id=cantina["cantina_id"], permissions={"can_view": True})
    lavoro = nav.altro_accesso(persona)
    lavoro.goto(f"/app/invite/collaborator/accept/{invito['raw_token']}")
    with nav.controllo("/app/invite/collaborator/accept/…", "Accetta invito", "collegamento creato", "studio"):
        lavoro.get_by_role("button", name="Accetta invito", exact=True).click()
        expect(lavoro.get_by_text("Invito accettato correttamente")).to_be_visible()
    entra(nav, cantina)
    with nav.controllo(IMPOSTAZIONI, "scheda della persona", "la cantina legge Collaboratore collegato"):
        nav.page.goto(IMPOSTAZIONI)
        scheda = nav.page.locator("article.wineryStudioCard", has_text=persona["email"])
        expect(scheda.locator(".wineryStudioKicker")).to_have_text("Collaboratore collegato")


def prova_g5_la_cantina_affida_a_un_collaboratore(nav, db, cantina, prepara, collaboratore):  # noqa: F811
    dati, page = prepara("bozza"), nav.page
    collega_persona(db, cantina, collaboratore)
    entra(nav, cantina)
    page.goto(f"/app/label/{dati['l']}")
    with nav.controllo("/app/label/…", "Assegna a studio o collaboratore", "si apre la scelta di chi lavora"):
        collegamento_a(page, "Assegna a studio o collaboratore", f"/app/label/{dati['l']}/acl").click()
        expect(testo_pagina(page)).to_contain_text(ASSEGNA)
        senza_studio(page)
    page.goto(f"/app/wine/{dati['w']}/access-center")
    pagina, nome = "/app/wine/…/access-center", "Assegna a studio o collaboratore"
    with nav.controllo(pagina, nome, "etichetta affidata al collaboratore, senza chiamarlo studio"):
        senza_studio(page)
        page.get_by_label(nome, exact=True).select_option(str(collaboratore["id"]))
        page.get_by_role("button", name=nome, exact=True).click()
        expect(page.locator(".accessWho")).to_contain_text("Assegnata a: ")
        assert assegnato(db, dati["l"])[0] == collaboratore["id"]
        senza_studio(page)
    with nav.controllo(pagina, "Rimuovi assegnazione · Gestisco io", "la conferma parla di studio o collaboratore e toglie l'assegnazione"):
        nav.finestre.clear()
        page.get_by_role("button", name="Rimuovi assegnazione · Gestisco io", exact=True).click()
        expect(page.locator(".accessWho")).to_contain_text("Gestione diretta della cantina")
        assert "Lo studio o il collaboratore" in str(nav.finestre) and assegnato(db, dati["l"]) is None


def prova_g5_dove_invitare_un_collaboratore(nav, cantina, prepara):  # noqa: F811
    dati, page = prepara("bozza"), nav.page
    entra(nav, cantina)
    page.goto(f"/app/label/{dati['l']}/acl")
    with nav.controllo("/app/label/…/acl", "Centro inviti", "si arriva dove si invita un collaboratore interno"):
        nello_schermo(page)
        collegamento_a(page, "Centro inviti", "/app/invitations").click()
        expect(page).to_have_url(f"{BASE}/app/invitations")
        page.get_by_label("Tipo di invito").select_option("collaborator")
        expect(page.get_by_role("button", name="Crea invito", exact=True)).to_be_visible()


def prova_g5_amministratore_sceglie_la_cantina(nav, db, cantina, prepara):  # noqa: F811
    dati, page = prepara("bozza"), nav.page
    admin = crea_account(db, "admin")
    entra(nav, admin)
    nav.ammetti("403")
    with nav.controllo("/app/label/…", "cantina non scelta", "la pagina dice dove andare e che cosa premere", "admin"):
        assert page.goto(f"/app/label/{dati['l']}").status == 403
        expect(testo_pagina(page)).to_contain_text("/admin")
        expect(testo_pagina(page)).to_contain_text("«Imposta contesto»")
