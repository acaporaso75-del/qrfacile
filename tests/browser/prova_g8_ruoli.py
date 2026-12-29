"""«Crea subito un lotto» senza una cantina scelta e «Accedi» premuto da chi e' gia' entrato."""
from __future__ import annotations

import re

import pytest
from aiuti_collaboratore import (  # noqa: F401 - altra_cantina e' una fixture
    altra_cantina,
    collega_persona,
)
from aiuti_etichette import NUOVO_LOTTO, entra, testo_pagina
from ambiente import BASE
from passi_comuni2 import INTERNI, RUOLI, persona, sessioni
from playwright.sync_api import expect
from prova_g5_admin_cantina import nello_schermo
from prova_g7_matrice_accesso import conferma
from prova_g7_ruoli_c_inviti import invito_dello_studio
from prova_inviti import stato_invito
from prova_ruoli import invito_diretto

pytestmark = pytest.mark.area("g8_ruoli")
MASTER, LOTTO, DA_VERIFICARE = "/app/new-wine-master", "/app/new-wine", "/verify-email-required"
VERIFICA, INVITO = "/verify-email/…", "/app/invite/…/accept/…"


@pytest.mark.parametrize("ruolo", INTERNI)
def prova_g8_lotto_senza_cantina_scelta(nav, db, cantina, altra_cantina, ruolo):  # noqa: F811
    page, account, due = nav.page, persona(db, ruolo), (cantina, altra_cantina)
    if ruolo != "admin":
        for una in due:
            collega_persona(db, una, account, crea=True)
    entra(nav, account)
    page.goto(MASTER)
    expect(page.get_by_label("Cantina", exact=True)).to_have_value("")
    with nav.controllo(MASTER, "Crea subito un lotto", "si apre il nuovo lotto e la cantina resta da scegliere", ruolo, destinazione=LOTTO):
        page.get_by_role("link", name="Crea subito un lotto", exact=True).click()
        expect(page).to_have_url(f"{BASE}{LOTTO}")
        expect(testo_pagina(page)).to_contain_text(NUOVO_LOTTO)
        scelta = page.get_by_label("Cantina", exact=True)
        expect(scelta).to_have_value("")
        assert {str(una["cantina_id"]) for una in due} <= {o.get_attribute("value") for o in scelta.locator("option").all()}
        nello_schermo(page)
    scelta.select_option(str(altra_cantina["cantina_id"]))
    expect(page).to_have_url(re.compile(rf"{LOTTO}\?winery_id={altra_cantina['cantina_id']}\b"))
    expect(page.get_by_label("Cantina", exact=True)).to_have_value(str(altra_cantina["cantina_id"]))


@pytest.fixture(params=list(RUOLI))
def account(request, nav, db):
    """Una persona di questo ruolo, gia' entrata."""
    account = persona(db, request.param)
    if request.param == "cantina":
        db.execute("INSERT INTO wineries (owner_user_id, name, created_at) VALUES (%s,%s,1)", (account["id"], f"Cantina Sole {account['codice']}"))
    entra(nav, account)
    return account


def accedi(page):
    nello_schermo(page)
    page.locator(".public-topbar .topbar-actions").get_by_role("link", name="Accedi", exact=True).click()


def gia_collegato(page, db, account):
    """L'accesso dice con quale account si e' dentro, senza chiedere la password e senza aprire un'altra sessione."""
    expect(page).to_have_url(f"{BASE}/login")
    expect(page.get_by_role("heading", level=1)).to_have_text("Sei già collegato")
    expect(page.locator("main")).to_contain_text(account["email"])
    expect(page.get_by_role("link", name="Vai alla tua area", exact=True)).to_be_visible()
    expect(page.get_by_label("Password", exact=True)).to_have_count(0)
    assert sessioni(db, account) == 1
    nello_schermo(page)


def prova_g8_accedi_dal_link_di_verifica_gia_aperto(nav, db, posta, account):
    page = nav.page
    conferma(page, db, posta, account, 1)
    nav.ammetti("404")
    page.goto(page.url)
    expect(page.get_by_role("heading", level=1)).to_have_text("Verifica non riuscita")
    with nav.controllo(VERIFICA, "Accedi", "chi è già entrato legge con quale account è collegato", account["ruolo"], destinazione="/login"):
        accedi(page)
        gia_collegato(page, db, account)


def prova_g8_accedi_da_un_invito_revocato(nav, dsn, db, cantina, nuovo_studio, account):
    page = nav.page
    if account["ruolo"] == "cantina":
        mittente = {**nuovo_studio(), "role": "studio"}
        numero, link = invito_dello_studio(dsn, mittente, account["email"])
    else:
        mittente = {**cantina, "role": "winery"}
        numero, link = invito_diretto(dsn, cantina, account, {"can_view": True})
    # Solo ora: l'app legge l'indirizzo del database scelto qui sopra.
    from qrfacile_app.services.invitations import revoke_or_resend

    revoke_or_resend(invite_id=numero, actor=mittente)
    assert stato_invito(db, numero) == "revoked"
    nav.ammetti("410")
    page.goto(link)
    expect(page.locator("main")).to_contain_text("Questo invito è stato revocato")
    with nav.controllo(INVITO, "Accedi", "chi è già entrato legge con quale account è collegato", account["ruolo"], destinazione="/login"):
        accedi(page)
        gia_collegato(page, db, account)


@pytest.mark.parametrize("ruolo", [r for r in RUOLI if r != "admin"])  # all'amministratore l'accesso non chiede mai la verifica
def prova_g8_accedi_con_email_da_verificare(nav, db, ruolo):
    page, account = nav.page, persona(db, ruolo)
    db.execute("UPDATE users SET email_verified=0, email_verification_required=TRUE WHERE id=%s", (account["id"],))
    entra(nav, account)
    page.goto(DA_VERIFICARE)
    with nav.controllo(DA_VERIFICARE, "Accedi", "l'accesso riporta alla verifica dell'email dello stesso account", ruolo, destinazione="/login"):
        with page.expect_response(lambda r: r.url == f"{BASE}/login") as risposta:
            accedi(page)
        assert risposta.value.status == 303
        expect(page).to_have_url(re.compile(rf"{DA_VERIFICARE}\?next="))
        expect(page.get_by_role("heading", level=1)).to_have_text("Verifica il tuo indirizzo email")
        expect(page.locator("main")).to_contain_text(account["email"])
        assert sessioni(db, account) == 1
