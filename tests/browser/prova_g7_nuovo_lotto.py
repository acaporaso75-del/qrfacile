"""Nuova etichetta senza lo studio scelto, nuovo lotto con la cantina già scelta e scheda del cruscotto, nei diversi ruoli."""
from __future__ import annotations

import re

import pytest
from aiuti_collaboratore import altra_cantina, collega_persona, crea_lotto  # noqa: F401 - altra_cantina e' una fixture
from aiuti_etichette import (  # noqa: F401 - prepara e' una fixture condivisa
    SCHEDA, assegna, assegnato, collega, crea_etichetta, crea_vino, entra, prepara, testo_pagina,
)
from ambiente import VINO
from passi_comuni2 import INTERNI, da_lavoro, persona
from playwright.sync_api import expect
from prova_g5_admin_cantina import nello_schermo

pytestmark = pytest.mark.area("g7_nuovo_lotto")
LOTTO, ETICHETTA, CASA = "/app/new-wine", "/app/new-label", "/app/dashboard"


@pytest.mark.parametrize("ruolo", ["cantina", "admin"])
def prova_g7_studio_da_scegliere(nav, db, cantina, nuovo_studio, bozza, ruolo):
    page, studio, account = nav.page, nuovo_studio(), cantina if ruolo == "cantina" else persona(db, ruolo)
    collega(db, cantina, studio)
    if ruolo == "admin":
        db.execute("UPDATE users SET admin_active_winery_id=%s WHERE id=%s", (cantina["cantina_id"], account["id"]))

    def etichette():
        return [r["id"] for r in db.execute("SELECT id FROM wine_labels WHERE wine_id=%s", (bozza,))]

    entra(nav, account)
    page.goto(f"{ETICHETTA}?wine_id={bozza}")
    nav.ammetti("422")
    scelta, crea = page.get_by_label("Studio collegato", exact=True), page.get_by_role("button", name="Crea etichetta", exact=True)
    with nav.controllo(ETICHETTA, "Crea etichetta", "senza lo studio: messaggio chiaro, dati conservati, niente creato", ruolo):
        page.get_by_label("Tipo etichetta").select_option("back")
        page.get_by_label("Lingua").select_option("de")
        page.get_by_label("Nome interno opzionale").fill("Retro export")
        page.locator("details.newWineStudioDetails > summary").click()
        page.locator("input[name=studio_work_mode][value=connected]").check()
        crea.click()
        expect(page.get_by_role("alert")).to_contain_text("Scegli lo studio a cui affidare l’etichetta")
        expect(page.get_by_label("Tipo etichetta")).to_have_value("back")
        expect(page.get_by_label("Lingua")).to_have_value("de")
        expect(page.get_by_label("Nome interno opzionale")).to_have_value("Retro export")
        expect(page.get_by_label("Lotto", exact=True)).to_have_value(str(bozza))
        expect(page.locator("input[name=studio_work_mode][value=connected]")).to_be_checked()
        expect(scelta).to_be_visible()
        assert etichette() == []
        nello_schermo(page)
    with nav.controllo(ETICHETTA, "Crea etichetta", "scelto lo studio nasce una sola etichetta, affidata a lui", ruolo):
        scelta.select_option(str(studio["id"]))
        crea.click()
        expect(page).to_have_url(re.compile(r"/app/label/\d+$"))
        expect(testo_pagina(page)).to_contain_text(studio["nome"])
        nate = etichette()
        assert len(nate) == 1 and assegnato(db, nate[0])[0] == studio["id"]


def prova_g7_dal_vino_solo_il_nome(nav, db, cantina, vino_completo):
    page, master = nav.page, crea_vino(db, cantina)
    db.execute("UPDATE qr_wines SET wine_master_id=%s WHERE id=%s", (master, vino_completo))
    entra(nav, cantina)
    page.goto(LOTTO)
    with nav.controllo(LOTTO, "Crea il lotto (usa 1 QR)", "la pagina dice che dal vino arriva solo il nome, ed è così"):
        expect(page.get_by_text("Dal vino scelto il lotto prende solo il nome: gli altri dati li aggiungi tu.")).to_be_visible()
        expect(page.locator("#wine-master-id")).to_have_value(str(master))
        nello_schermo(page)
        page.get_by_role("button", name="Crea il lotto (usa 1 QR)", exact=True).click()
        expect(page).to_have_url(re.compile(r"/app/wine/\d+/compliance#ingredienti$"))
        nuovo = int(re.search(r"/app/wine/(\d+)/", page.url)[1])
        riga = db.execute("SELECT wine_name, vintage, lot, alcohol FROM qr_wines WHERE id=%s", (nuovo,)).fetchone()
        assert nuovo != vino_completo and tuple(riga.values()) == (VINO, None, None, None)
        assert db.execute("SELECT count(*) AS n FROM wine_ingredients WHERE wine_id=%s", (nuovo,)).fetchone()["n"] == 0


@pytest.mark.parametrize("ruolo", INTERNI)
def prova_g7_crea_un_lotto_con_la_cantina(nav, db, cantina, altra_cantina, ruolo):  # noqa: F811
    """La cantina non ha lotti; quella vicina sì, ma non deve comparire."""
    page, account, numero = nav.page, persona(db, ruolo), cantina["cantina_id"]
    if ruolo == "admin":
        db.execute("UPDATE users SET admin_active_winery_id=%s WHERE id=%s", (numero, account["id"]))
    else:
        collega_persona(db, cantina, account, crea=True)
    entra(nav, account)
    page.goto(ETICHETTA)
    with nav.controllo(ETICHETTA, "Crea un lotto", "si apre il nuovo lotto con la cantina già scelta", ruolo):
        expect(page.get_by_label("Lotto", exact=True).locator("option")).to_have_text(["Nessun lotto disponibile"])
        nello_schermo(page)
        page.get_by_role("link", name="Crea un lotto", exact=True).click()
        expect(page).to_have_url(re.compile(rf"{LOTTO}\?winery_id={numero}$"))
        expect(page.get_by_label("Cantina", exact=True)).to_have_value(str(numero))
        expect(page.get_by_role("heading", level=1)).to_contain_text(f"Nuovo lotto per {cantina['nome']}")
        nello_schermo(page)


@pytest.mark.parametrize("ruolo", ["cantina", *INTERNI])
def prova_g7_scheda_del_cruscotto(nav, db, cantina, prepara, ruolo):  # noqa: F811
    """Si preme il titolo, che non è un link: è la scheda intera che porta al suo vino."""
    dati, page = prepara("pubblicato"), nav.page
    secondo = crea_lotto(db, cantina, "Fiano Secondo", "G7")
    etichetta, account = crea_etichetta(db, cantina, secondo), cantina if ruolo == "cantina" else persona(db, ruolo)
    if ruolo != "cantina":
        da_lavoro(db, account, cantina, dati["l"])
    if ruolo in ("studio", "collaboratore"):
        assegna(db, etichetta, account)
    entra(nav, account)
    for numero, nome in ((dati["w"], VINO), (secondo, "Fiano Secondo")):
        page.goto(CASA)
        with nav.controllo(CASA, "location", f"premendo la scheda di {nome} si apre quel vino", ruolo, "/app/wine/{wine_id}"):
            titolo = page.locator(f"#wine-{numero} h2")
            expect(titolo).to_have_text(nome)
            assert titolo.evaluate("e => !e.closest('a, button')")
            nello_schermo(page)
            titolo.click()
            expect(page).to_have_url(re.compile(f"/app/wine/{numero}$"))
            expect(testo_pagina(page)).to_contain_text(SCHEDA, use_inner_text=True, ignore_case=True)
            expect(testo_pagina(page)).to_contain_text(nome)
