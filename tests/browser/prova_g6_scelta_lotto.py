"""Nuova etichetta con più lotti: il lotto si sceglie, l'invito sbagliato si corregge, e il nuovo lotto segue la cantina scelta."""
from __future__ import annotations

import re

import pytest
from aiuti_collaboratore import altra_cantina, collega_persona, crea_lotto  # noqa: F401 - altra_cantina e' una fixture
from aiuti_etichette import NUOVO_LOTTO, entra, testo_pagina
from passi_comuni2 import INTERNI, persona
from playwright.sync_api import expect
from prova_g5_admin_cantina import nello_schermo

pytestmark = pytest.mark.area("g6_scelta_lotto")
MASTER, LOTTO, ETICHETTA = "/app/new-wine-master", "/app/new-wine", "/app/new-label"


def etichette(db, *lotti):
    return [r["wine_id"] for r in db.execute("SELECT wine_id FROM wine_labels WHERE wine_id=ANY(%s) ORDER BY id", (list(lotti),))]


def crea(page):
    return page.get_by_role("button", name="Crea etichetta", exact=True)


@pytest.mark.parametrize("ruolo", ["cantina", *INTERNI])
def prova_g6_lotto_da_scegliere(nav, db, cantina, altra_cantina, ruolo):  # noqa: F811
    page, account = nav.page, cantina if ruolo == "cantina" else persona(db, ruolo)
    primo, secondo = crea_lotto(db, cantina, "Aglianico", "A1"), crea_lotto(db, cantina, "Falanghina", "F1")
    if ruolo == "admin":
        db.execute("UPDATE users SET admin_active_winery_id=%s WHERE id=%s", (cantina["cantina_id"], account["id"]))
    elif ruolo != "cantina":
        collega_persona(db, cantina, account, crea=True)
    entra(nav, account)
    page.goto(ETICHETTA)
    scelta = page.get_by_label("Lotto", exact=True)
    with nav.controllo(ETICHETTA, "Crea etichetta", "senza scegliere il lotto il browser ferma l'invio e niente è creato", ruolo):
        expect(scelta).to_have_value("")
        expect(scelta.locator("option:checked")).to_have_text("— Scegli il lotto —")
        assert {o.get_attribute("value") for o in scelta.locator("option").all()} == {"", str(primo), str(secondo)}
        crea(page).click()
        assert scelta.evaluate("e => e.validity.valueMissing")
        expect(page).to_have_url(re.compile(f"{ETICHETTA}$"))
        assert etichette(db, primo, secondo) == []
        nello_schermo(page)
    with nav.controllo(ETICHETTA, "Crea etichetta", "l'etichetta è del lotto scelto, non del primo dell'elenco", ruolo):
        scelta.select_option(str(secondo))
        crea(page).click()
        expect(page).to_have_url(re.compile(r"/app/label/\d+$"))
        assert etichette(db, primo, secondo) == [secondo]


def prova_g6_il_server_chiede_il_lotto(nav, db, cantina):
    page, lotti = nav.page, [crea_lotto(db, cantina, "Aglianico", "A1"), crea_lotto(db, cantina, "Falanghina", "F1")]
    entra(nav, cantina)
    page.goto(ETICHETTA)
    nav.ammetti("422")
    with nav.controllo(ETICHETTA, "Crea etichetta", "anche senza il controllo del browser: messaggio chiaro e dati conservati"):
        page.get_by_label("Nome interno opzionale").fill("Retro export")
        page.get_by_label("Tipo etichetta").select_option("back")
        page.locator('form[action="/app/new-label/create"]').evaluate("e => { e.noValidate = true; }")
        crea(page).click()
        expect(page.get_by_role("alert")).to_contain_text("Scegli il lotto a cui collegare l’etichetta.")
        expect(page.get_by_label("Nome interno opzionale")).to_have_value("Retro export")
        expect(page.get_by_label("Tipo etichetta")).to_have_value("back")
        assert etichette(db, *lotti) == []
        nello_schermo(page)


def prova_g6_invito_con_email_sbagliata(nav, db, posta, cantina, nuovo_studio, bozza):
    page, studio = nav.page, nuovo_studio()
    entra(nav, cantina)
    page.goto(f"{ETICHETTA}?wine_id={bozza}")
    nav.ammetti("422")
    email = page.get_by_label("Email Studio Grafico")

    def inviti():
        return [r["invitee_email"] for r in db.execute("SELECT invitee_email FROM invites WHERE winery_id=%s", (cantina["cantina_id"],))]

    with nav.controllo(ETICHETTA, "Crea etichetta", "email sbagliata: lo dice prima di creare e tiene i dati scritti"):
        page.get_by_label("Nome interno opzionale").fill("Retro export")
        page.locator("details.newWineStudioDetails > summary").click()
        page.locator("input[name=studio_work_mode][value=invite]").check()
        email.fill("studio@esempio")
        crea(page).click()
        expect(page.get_by_role("alert")).to_contain_text("Scrivi un’email valida per lo studio da invitare.")
        expect(email).to_be_visible()
        expect(email).to_have_value("studio@esempio")
        expect(page.get_by_label("Nome interno opzionale")).to_have_value("Retro export")
        expect(page.get_by_label("Lotto", exact=True)).to_have_value(str(bozza))
        assert etichette(db, bozza) == [] and inviti() == []
        nello_schermo(page)
    with nav.controllo(ETICHETTA, "Crea etichetta", "corretta l'email nascono un'etichetta e il suo invito"):
        email.fill(studio["email"])
        crea(page).click()
        expect(page).to_have_url(re.compile(r"/app/label/\d+$"))
        assert etichette(db, bozza) == [bozza] and inviti() == [studio["email"]]


def prova_g6_nessun_lotto(nav, db, cantina):
    page = nav.page
    entra(nav, cantina)
    page.goto(ETICHETTA)
    with nav.controllo(ETICHETTA, "Crea un lotto", "senza lotti la pagina dice cosa fare e porta al nuovo lotto"):
        expect(page.get_by_text("Non c’è ancora nessun lotto. Crea prima il lotto")).to_be_visible()
        expect(crea(page)).to_be_disabled()
        nello_schermo(page)
        page.get_by_role("link", name="Crea un lotto", exact=True).click()
        expect(testo_pagina(page)).to_contain_text(NUOVO_LOTTO)


@pytest.mark.parametrize("ruolo", INTERNI)
def prova_g6_il_nuovo_lotto_segue_la_cantina(nav, db, cantina, altra_cantina, ruolo):  # noqa: F811
    page, account = nav.page, persona(db, ruolo)
    if ruolo != "admin":
        for una in (cantina, altra_cantina):
            collega_persona(db, una, account, crea=True)
    entra(nav, account)
    page.goto(MASTER)
    with nav.controllo(MASTER, "Crea subito un lotto", "il nuovo lotto parte dalla cantina scelta nel menu", ruolo):
        for una in (cantina, altra_cantina):
            page.get_by_label("Cantina", exact=True).select_option(str(una["cantina_id"]))
        page.get_by_role("link", name="Crea subito un lotto", exact=True).click()
        expect(page).to_have_url(re.compile(rf"{LOTTO}\?winery_id={altra_cantina['cantina_id']}$"))
        expect(page.get_by_label("Cantina", exact=True)).to_have_value(str(altra_cantina["cantina_id"]))


def prova_g6_titolare_con_due_cantine(nav, db, cantina):
    page = nav.page
    seconda = db.execute("INSERT INTO wineries (owner_user_id, name, created_at) VALUES (%s,'Cantina Seconda',1) RETURNING id",
                         (cantina["id"],)).fetchone()["id"]
    entra(nav, cantina)
    page.goto(MASTER)
    with nav.controllo(MASTER, "Crea il vino", "chi ha due cantine sceglie, e il vino va a quella scelta"):
        scelta = page.get_by_label("Cantina", exact=True)
        expect(scelta).to_have_value("")
        scelta.select_option(str(seconda))
        page.get_by_label("Nome del vino", exact=True).fill("Fiano di Prova")
        page.get_by_role("button", name="Crea il vino", exact=True).click()
        expect(page).to_have_url(re.compile(rf"{LOTTO}\?winery_id={seconda}&"))
        expect(page.locator("#wine-master-id option:checked")).to_have_text("Fiano di Prova")
        nomi = db.execute("SELECT name FROM wines_master WHERE winery_id=%s", (seconda,)).fetchall()
        assert [r["name"] for r in nomi] == ["Fiano di Prova"]
