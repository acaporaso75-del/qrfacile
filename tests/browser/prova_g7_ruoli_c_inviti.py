"""Inviti ricevuti da amministratore e cantina, e Centro inviti di chi li manda, per i ruoli che mancavano."""
from __future__ import annotations

import os
import re

import pytest
from aiuti_etichette import collegamento_a, entra, testo_pagina
from ambiente import crea_account
from passi_comuni2 import persona
from playwright.sync_api import expect
from prova_inviti import CENTRO, stato_invito
from prova_ruoli import collegamento, invito_diretto

pytestmark = pytest.mark.area("g7_ruoli_c_inviti")
INVITI, INVITO = "/app/invitations", "/app/invite/…/accept/…"
COLLEGATI = "SELECT count(*) AS n FROM studio_clients WHERE studio_user_id=%s AND winery_id=%s"


def invito_dello_studio(dsn, studio, email):
    """Invito a una cantina: lo crea la funzione dell'app, come fa l'Area Studio."""
    os.environ["DATABASE_URL"] = dsn
    from qrfacile_app.services.invitations import create_invitation

    invito = create_invitation(invite_type="winery", inviter={"id": studio["id"], "role": "studio"}, recipient_email=email,
                               winery_id=None, permissions={"can_view": True})
    return invito["id"], f"/app/invite/winery/accept/{invito['raw_token']}"


@pytest.fixture
def invitato(nav, dsn, db, cantina, nuovo_studio):
    """(numero, link, studio) di un invito per chi ha questo ruolo, che e' gia' entrato."""
    def fai(ruolo: str):
        if ruolo == "cantina":
            account, studio = cantina, nuovo_studio()
            numero, link = invito_dello_studio(dsn, studio, cantina["email"])
        else:
            account = studio = persona(db, ruolo)
            numero, link = invito_diretto(dsn, cantina, account, {"can_view": True, "can_edit": True})
        entra(nav, account)
        return numero, link, studio
    return fai


def prova_g7c_accetta(nav, db, cantina, invitato):
    page, (numero, link, admin) = nav.page, invitato("admin")
    page.goto(link)
    with nav.controllo(INVITO, "Accetta invito", "collegato alla cantina con i permessi dell'invito", "admin"):
        page.get_by_role("button", name="Accetta invito", exact=True).click()
        expect(page).to_have_url(re.compile(INVITI))
        expect(page.get_by_text("Invito accettato correttamente")).to_be_visible()
        riga = collegamento(db, cantina, admin)
        assert (riga["can_view"], riga["can_edit"], riga["can_create"], stato_invito(db, numero)) == (True, True, False, "accepted")


@pytest.mark.parametrize("ruolo", ["cantina", "admin"])
def prova_g7c_rifiuta(nav, db, cantina, invitato, ruolo):
    page, (numero, link, studio) = nav.page, invitato(ruolo)
    page.goto(link)
    with nav.controllo(INVITO, "Rifiuta", "invito rifiutato, nessun collegamento e conferma a schermo", ruolo):
        page.get_by_role("button", name="Rifiuta", exact=True).click()
        expect(page).to_have_url(re.compile(INVITI))
        expect(page.get_by_text("Invito rifiutato")).to_be_visible()
        assert stato_invito(db, numero) == "rejected" and collegamento(db, cantina, studio) is None


@pytest.mark.parametrize("ruolo", ["cantina", "admin"])
def prova_g7c_riapre_l_invito(nav, db, cantina, invitato, ruolo):
    page, (numero, link, _) = nav.page, invitato(ruolo)
    page.goto(link)
    expect(page.get_by_role("button", name="Accetta invito", exact=True)).to_be_visible()
    page.goto(INVITI)
    with nav.controllo(INVITI, "Apri", "si riapre l'invito già aperto dal collegamento ricevuto", ruolo):
        collegamento_a(page, "Apri", "/app/invite/resume").click()
        expect(page).to_have_url(re.compile("/app/invite/resume$"))
        expect(page.get_by_role("button", name="Accetta invito", exact=True)).to_be_visible()
        assert stato_invito(db, numero) == "pending"


def prova_g7c_copia_il_nuovo_link(nav, dsn, posta, cantina, nuovo_studio):
    page, studio = nav.page, nuovo_studio()
    invito_diretto(dsn, cantina, studio, {"can_view": True})
    entra(nav, cantina)
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    page.goto(INVITI)
    page.get_by_role("button", name="Reinvia", exact=True).click()
    link = page.get_by_label("Link di invito").input_value()
    assert link in posta.attendi(studio["email"])[0].get_content()
    with nav.controllo("/app/invitations/…/resend", "Copia link", "negli appunti c'è proprio il link mandato allo studio"):
        page.get_by_role("button", name="Copia link", exact=True).click()
        expect(page.get_by_role("button", name="Link copiato")).to_be_visible()
        assert page.evaluate("navigator.clipboard.readText()") == link
    with nav.controllo("/app/invitations/…/resend", "Centro inviti", "si torna all'elenco, con l'invito nuovo in attesa"):
        page.locator("main .row").get_by_role("link", name="Centro inviti", exact=True).click()
        expect(page).to_have_url(re.compile(f"{INVITI}$"))
        expect(testo_pagina(page)).to_contain_text(CENTRO)
        expect(page.locator("article.card", has_text=studio["email"])).to_have_count(2)


@pytest.mark.parametrize("ruolo", ["studio", "collaboratore"])
def prova_g7c_revoca_gia_fatta(nav, dsn, db, ruolo):
    page, account, ospite = nav.page, persona(db, ruolo), crea_account(db, "winery")
    ospite["cantina_id"] = db.execute("INSERT INTO wineries (owner_user_id, name, created_at) VALUES (%s,%s,1) RETURNING id",
                                      (ospite["id"], f"Cantina Ospite {ospite['codice']}")).fetchone()["id"]
    _, link = invito_dello_studio(dsn, account, ospite["email"])
    altra = nav.altro_accesso(ospite)
    altra.goto(link)
    altra.get_by_role("button", name="Accetta invito", exact=True).click()
    expect(altra.get_by_text("Invito accettato correttamente")).to_be_visible()
    entra(nav, account)
    page.goto(INVITI)
    vecchia = nav.contesto.new_page()
    vecchia.goto(INVITI)
    page.get_by_role("button", name="Revoca accesso", exact=True).click()
    expect(page.get_by_text("Accesso revocato").first).to_be_visible()
    nav.ammetti("409")
    vecchia.get_by_role("button", name="Revoca accesso", exact=True).click()
    expect(testo_pagina(vecchia)).to_contain_text("Nessun accesso revocato")
    with nav.controllo("/app/invitations/…/access/revoke", "Centro inviti", "da una scheda vecchia si torna all'elenco aggiornato", ruolo):
        vecchia.locator("main").get_by_role("link", name="Centro inviti", exact=True).click()
        expect(vecchia).to_have_url(re.compile(f"{INVITI}$"))
        expect(testo_pagina(vecchia)).to_contain_text(CENTRO)
        expect(vecchia.get_by_role("button", name="Revoca accesso", exact=True)).to_have_count(0)
        assert db.execute(COLLEGATI, (account["id"], ospite["cantina_id"])).fetchone()["n"] == 0
