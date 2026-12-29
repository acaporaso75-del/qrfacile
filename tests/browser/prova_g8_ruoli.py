"""«Crea subito un lotto» senza una cantina scelta e testata predefinita: chi e' entrato trova la sua area, non «Accedi»."""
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
from prova_g8_accesso import AREA, CRUSCOTTO, QR, entrato, nella_sua_area  # noqa: F401 - entrato e' una fixture
from prova_inviti import stato_invito
from prova_link import modulo_link  # noqa: F401 - accende QR Link
from prova_ruoli import invito_diretto
from strumenti import pulsante_uscita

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


def in_alto(page):
    return page.locator(".public-topbar .topbar-actions")


def pulsanti(page):
    return [testo.strip() for testo in in_alto(page).get_by_role("link").all_inner_texts()]


def verifica_non_riuscita(nav, indirizzo):
    nav.ammetti("404")
    nav.page.goto(indirizzo)
    expect(nav.page.get_by_role("heading", level=1)).to_have_text("Verifica non riuscita")
    nello_schermo(nav.page)


@pytest.mark.parametrize("ruolo", list(RUOLI))
def prova_g8_dal_link_di_verifica_gia_usato(nav, db, posta, entrato, ruolo):  # noqa: F811
    page, account = nav.page, entrato(ruolo)
    conferma(page, db, posta, account, 1)
    verifica_non_riuscita(nav, page.url)
    arrivo = CRUSCOTTO if ruolo == "cantina" else "/app/start"
    with nav.controllo(VERIFICA, AREA, "link già usato: in alto c'è solo la propria area, e si apre", ruolo, destinazione=arrivo):
        assert pulsanti(page) == [AREA]
        in_alto(page).get_by_role("link", name=AREA, exact=True).click()
        nella_sua_area(page, account, arrivo)
        assert sessioni(db, account) == 1


@pytest.mark.parametrize("ruolo", list(RUOLI))
def prova_g8_dal_link_di_verifica_all_ultimo_modulo(nav, db, entrato, ruolo):  # noqa: F811
    """Un collegamento che non vale piu', con ogni ultimo modulo usato e con l'email confermata oppure no."""
    page, account = nav.page, entrato(ruolo)
    case = [("link", QR)] + ([("wine", CRUSCOTTO)] if ruolo != "business" else []) + ([(None, "/app/start")] if ruolo != "cantina" else [])
    for verificata in (True, False) if ruolo != "admin" else (True,):  # all'amministratore l'accesso non chiede mai la verifica
        db.execute("UPDATE users SET email_verified=%s, email_verification_required=TRUE WHERE id=%s", (int(verificata), account["id"]))
        for modulo, casa in case:
            db.execute("UPDATE users SET last_module=%s WHERE id=%s", (modulo, account["id"]))
            verifica_non_riuscita(nav, "/verify-email/" + "x" * 43)
            arrivo = casa if verificata else f"{DA_VERIFICARE}?next={casa}"
            with nav.controllo(VERIFICA, AREA, f"si apre {arrivo}", ruolo, destinazione=arrivo):
                assert pulsanti(page) == [AREA]
                in_alto(page).get_by_role("link", name=AREA, exact=True).click()
                expect(page).to_have_url(BASE + arrivo)
                expect(page.locator("body")).to_contain_text(account["email"])
    assert sessioni(db, account) == 1


@pytest.mark.parametrize("nome, arrivo", [
    ("Accedi", "/login"), ("Registrati come Cantina", "/register-winery"), ("Registrati come Studio Grafico", "/register-studio")])
def prova_g8_dal_link_di_verifica_il_visitatore(nav, nome, arrivo):
    page = nav.page
    verifica_non_riuscita(nav, "/verify-email/" + "x" * 43)
    with nav.controllo(VERIFICA, nome, "chi non è entrato può accedere o registrarsi", "visitatore", destinazione=arrivo):
        in_alto(page).get_by_role("link", name=nome, exact=True).click()
        expect(page).to_have_url(BASE + arrivo)
        expect(page.get_by_label("Email", exact=True)).to_be_editable()


@pytest.mark.parametrize("ruolo", list(RUOLI))
def prova_g8_da_un_invito_revocato(nav, dsn, db, cantina, nuovo_studio, entrato, ruolo):  # noqa: F811
    page, account = nav.page, entrato(ruolo)
    if ruolo == "cantina":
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
    arrivo = CRUSCOTTO if ruolo == "cantina" else "/app/start"
    with nav.controllo(INVITO, AREA, "in alto c'è solo la propria area, e si apre", ruolo, destinazione=arrivo):
        assert pulsanti(page) == [AREA]
        nello_schermo(page)
        in_alto(page).get_by_role("link", name=AREA, exact=True).click()
        nella_sua_area(page, account, arrivo)
        assert sessioni(db, account) == 1


@pytest.mark.parametrize("ruolo", list(RUOLI))
def prova_g8_con_email_da_verificare(nav, db, entrato, ruolo):  # noqa: F811
    page, account = nav.page, entrato(ruolo, verificata=False)
    page.goto(DA_VERIFICARE)
    with nav.controllo(DA_VERIFICARE, "Home", "niente «Accedi»: si apre la home, con l'accesso ancora aperto", ruolo, destinazione="/"):
        assert pulsanti(page) == ["Home", "Assistenza"]
        expect(pulsante_uscita(page, "Esci", "main")).to_be_visible()
        nello_schermo(page)
        in_alto(page).get_by_role("link", name="Home", exact=True).click()
        expect(page).to_have_url(f"{BASE}/")
        expect(in_alto(page).get_by_role("link", name=AREA, exact=True)).to_be_visible()
        assert sessioni(db, account) == 1
