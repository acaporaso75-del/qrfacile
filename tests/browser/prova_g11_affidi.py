"""«Gestisco io» su una sola etichetta e dal cruscotto, con un invito in attesa; parole semplici nel cruscotto."""
from __future__ import annotations

import os
import re

import pytest
from aiuti_etichette import (  # noqa: F401 - prepara e' una fixture
    CRUSCOTTO, NUOVO_VINO, assegna, assegnato, collega, entra, prepara, testo_pagina,
)
from area_g8_vista_altre import misura_vista
from playwright.sync_api import expect
from prova_g5_admin_cantina import nello_schermo
from strumenti import pulsante_uscita

pytestmark = pytest.mark.area("g11_affidi")
CASA, FATTO = "/app/dashboard", "Fatto: ora se ne occupa direttamente la cantina."
INVITO = "un invito in attesa: chi lo accetta avrà accesso a questo lotto"


@pytest.fixture(autouse=True)
def misura(nav):
    misura_vista(nav)


@pytest.fixture
def lotto(dsn, db, cantina, nuovo_studio, prepara):  # noqa: F811
    """Un'etichetta affidata a uno studio e un secondo studio invitato, che non ha ancora risposto."""
    dati, primo, invitato = prepara("bozza"), nuovo_studio(), nuovo_studio()
    collega(db, cantina, primo)
    assegna(db, dati["l"], primo)
    os.environ["DATABASE_URL"] = dsn
    from qrfacile_app.services.invitations import create_invitation

    invito = create_invitation(invite_type="label", inviter={"id": cantina["id"], "role": "winery"}, recipient_email=invitato["email"],
                               winery_id=cantina["cantina_id"], label_id=dati["l"], permissions={"can_view": True})
    return {**dati, "invito": invito["id"], "studio": primo}


def revoca(page, invito):
    page.goto("/app/invitations")
    page.locator(f'form[action="/app/invitations/{invito}/revoke"]').get_by_role("button", name="Revoca", exact=True).click()
    expect(page.locator(f'form[action="/app/invitations/{invito}/revoke"]')).to_have_count(0)


def prova_g11_una_sola_etichetta(nav, db, cantina, lotto):
    page, conferma = nav.page, nav.page.locator(".note-ok[role=status]")
    entra(nav, cantina)
    page.goto(f"/app/wine/{lotto['w']}/access-center")
    with nav.controllo("/app/wine/…/access-center", "Rimuovi assegnazione · Gestisco io", "tolto lo studio, avvisa dell'invito in attesa"):
        page.get_by_role("button", name="Rimuovi assegnazione · Gestisco io").click()
        expect(conferma).to_contain_text(FATTO)
        expect(conferma).to_contain_text(INVITO)
        expect(conferma).to_be_in_viewport()
        nello_schermo(page)
        assert assegnato(db, lotto["l"]) is None
    page.goto(f"/app/label/{lotto['l']}/acl")
    with nav.controllo("/app/label/…/acl", "Gestisco io", "anche da qui avvisa dell'invito in attesa"):
        page.get_by_role("button", name="Gestisco io", exact=True).click()
        expect(conferma).to_contain_text(INVITO)
    revoca(page, lotto["invito"])
    page.goto(f"/app/label/{lotto['l']}/acl")
    with nav.controllo("/app/label/…/acl", "Gestisco io", "revocato l'invito, l'avviso non torna"):
        page.get_by_role("button", name="Gestisco io", exact=True).click()
        expect(page).to_have_url(re.compile(f"/app/wine/{lotto['w']}/access-center"))
        expect(conferma).to_contain_text(FATTO)
        expect(conferma).not_to_contain_text("invito")


def prova_g11_dal_cruscotto(nav, db, cantina, lotto):
    page = nav.page
    entra(nav, cantina)
    page.goto(f"{CASA}?view=full")
    with nav.controllo(CASA, "riquadro del consiglio", "parole italiane"):
        expect(page.locator(".dashboardNextStep")).to_contain_text("Passo consigliato")
        expect(testo_pagina(page)).not_to_contain_text("Step consigliato")
    conferma = page.locator(f"#wine-{lotto['w']} .note-ok[role=status]")

    def salva(valore):
        page.get_by_label("Gestione grafica").select_option(valore)
        page.get_by_role("button", name="Salva", exact=True).click()

    with nav.controllo(CASA, "Salva", "«Gestisco io» toglie lo studio e avvisa dell'invito, accanto al vino"):
        expect(conferma).to_have_count(0)
        salva("self")
        expect(conferma).to_contain_text(FATTO)
        expect(conferma).to_contain_text(INVITO)
        expect(conferma).to_be_in_viewport()
        nello_schermo(page)
        assert assegnato(db, lotto["l"]) is None
    with nav.controllo(CASA, "Salva", "lo studio scelto riceve il lotto e la pagina lo dice"):
        salva(f"studio:{lotto['studio']['id']}")
        expect(conferma).to_contain_text("Studio o collaboratore assegnato al lotto")
        expect(conferma).to_be_in_viewport()
        assert assegnato(db, lotto["l"])[0] == lotto["studio"]["id"]
    revoca(page, lotto["invito"])
    page.goto(CASA)
    with nav.controllo(CASA, "Salva", "revocato l'invito, l'avviso non torna"):
        salva("self")
        expect(conferma).to_contain_text(FATTO)
        expect(conferma).not_to_contain_text("invito")
    page.goto(f"{CASA}?wine={lotto['w']}&msg=Testo%20scritto%20da%20altri")
    with nav.controllo(CASA, "messaggio", "un testo messo nell'indirizzo non compare"):
        expect(page.locator(f"#wine-{lotto['w']}")).to_be_visible()
        expect(page.locator(".note-ok[role=status]")).to_have_count(0)
        expect(testo_pagina(page)).not_to_contain_text("Testo scritto da altri")


def prova_g11_parole_del_cruscotto(nav, cantina, lotto):
    page = nav.page
    entra(nav, cantina)
    page.goto(CASA)
    with nav.controllo(CASA, "Vedi la pagina completa", "si apre l'elenco completo"):
        page.get_by_role("link", name="Vedi la pagina completa", exact=True).click()
        expect(testo_pagina(page)).to_contain_text(CRUSCOTTO)
    with nav.controllo(CASA, "Nuovo vino", "si apre la creazione del vino"):
        page.locator(".dashboardHeroActions").get_by_role("link", name="Nuovo vino", exact=True).click()
        expect(testo_pagina(page)).to_contain_text(NUOVO_VINO)
    page.goto(f"/app/wine/{lotto['w']}")
    with nav.controllo("/app/wine/…", "Esci", "sessione chiusa: la pagina non si riapre"):
        pulsante_uscita(page, "Esci", ".topbar-actions").click()
        expect(page).to_have_url(re.compile("/login"))
        page.goto(f"/app/wine/{lotto['w']}")
        expect(page).to_have_url(re.compile("/login"))
