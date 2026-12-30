"""Formati ed EAN dalla guida e dalla retroetichetta: ogni ruolo arriva ai formati o a una spiegazione."""
from __future__ import annotations

import pytest
from aiuti_etichette import entra
from ambiente import BASE
from passi_comuni2 import persona
from playwright.sync_api import expect
from prova_sito_retro import app  # noqa: F401 - avvia l'app con la stampa GS1

pytestmark = pytest.mark.area("g5_formati")
FORMATI = "/app/wine-formats"
PARTENZE = {"/guide": "Apri Formati ed EAN", "/guide/retroetichetta": "Gestisci i tuoi formati ed EAN"}
SCEGLI = "Scegli la cantina attiva"


def titolo(page, testo):
    expect(page.get_by_role("heading", level=1).and_(page.get_by_text(testo, exact=True))).to_be_visible()


def nella_larghezza(page):
    page.wait_for_load_state()  # senza lo stile la larghezza non vale
    assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth"), "la pagina esce di lato"


def preme(nav, pagina, ruolo, atteso, arrivo, intestazione):
    page = nav.page
    with nav.controllo(pagina, PARTENZE[pagina], atteso, ruolo):
        page.goto(pagina)
        page.get_by_role("link", name=PARTENZE[pagina], exact=True).click()
        expect(page).to_have_url(BASE + arrivo)
        titolo(page, intestazione)
        nella_larghezza(page)


def formati_di(page, cantina):
    titolo(page, "Formati ed EAN")
    expect(page.locator('form[action="/app/wine-formats"] [name=winery_id]')).to_have_value(str(cantina["cantina_id"]))


@pytest.mark.parametrize("ruolo", ["studio", "collaboratore"])
def prova_scelta_della_cantina(nav, db, cantina, ruolo):
    page, account = nav.page, persona(db, ruolo)
    entra(nav, account)
    preme(nav, "/guide", ruolo, "senza cantine adatte spiega che cosa chiedere", FORMATI, "Scegli la cantina")
    expect(page.get_by_text("Chiedi alla cantina il permesso di creare lotti")).to_be_visible()
    db.execute("""INSERT INTO studio_clients (studio_user_id, winery_id, can_view, can_edit, can_create, created_at)
                  VALUES (%s,%s,TRUE,TRUE,TRUE,1)""", (account["id"], cantina["cantina_id"]))
    for pagina in PARTENZE:
        preme(nav, pagina, ruolo, "chiede di quale cantina aprire i formati", FORMATI, "Scegli la cantina")
        with nav.controllo(FORMATI, cantina["nome"], "apre i formati della cantina scelta", ruolo):
            page.locator("main").get_by_role("link", name=cantina["nome"], exact=True).click()
            expect(page).to_have_url(f"{BASE}{FORMATI}?winery_id={cantina['cantina_id']}")
            formati_di(page, cantina)


def prova_admin(nav, db, cantina):
    page, account = nav.page, persona(db, "admin")
    entra(nav, account)
    for pagina in PARTENZE:
        preme(nav, pagina, "admin", "senza cantina attiva spiega dove sceglierla", FORMATI, "Scegli la cantina")
    with nav.controllo(FORMATI, SCEGLI, "apre la pagina dove si cerca la cantina", "admin"):
        page.get_by_role("link", name=SCEGLI, exact=True).click()
        expect(page).to_have_url(f"{BASE}/admin")
        expect(page.get_by_label("Cerca cantina per nome o ID")).to_be_visible()
    page.get_by_label("Cerca cantina per nome o ID").fill(cantina["nome"])
    page.get_by_role("button", name="Cerca", exact=True).click()
    with nav.controllo("/admin", "Imposta contesto", "la cantina diventa quella attiva", "admin"):
        page.get_by_role("button", name="Imposta contesto").click()
        expect(page.locator(".card", has_text="Contesto attivo").first).to_contain_text(cantina["nome"])
    for pagina in PARTENZE:
        preme(nav, pagina, "admin", "apre i formati della cantina attiva", FORMATI, "Formati ed EAN")
        formati_di(page, cantina)


def prova_cantina(nav, cantina):
    entra(nav, cantina)
    for pagina in PARTENZE:
        preme(nav, pagina, "cantina", "apre i formati della propria cantina", FORMATI, "Formati ed EAN")
        formati_di(nav.page, cantina)


def prova_titolare_senza_cantina(nav, db):
    page = nav.page
    entra(nav, persona(db, "cantina"))
    preme(nav, "/guide", "cantina", "senza una cantina collegata spiega a chi scrivere", FORMATI, "Scegli la cantina")
    with nav.controllo(FORMATI, "Assistenza", "apre la pagina dell'assistenza", destinazione="/support"):
        page.locator("main").get_by_role("link", name="Assistenza", exact=True).click()
        expect(page).to_have_url(f"{BASE}/support")
        titolo(page, "Supporto e assistenza")


def prova_azienda(nav, db):
    page = nav.page
    entra(nav, persona(db, "business"))
    for pagina, pulsante in PARTENZE.items():
        with nav.controllo(pagina, "apertura della pagina", "una spiegazione al posto del pulsante dei formati", "business"):
            page.goto(pagina)
            expect(page.get_by_text("I formati ed EAN si gestiscono da un account cantina o studio.")).to_be_visible()
            expect(page.get_by_role("link", name=pulsante, exact=True)).to_have_count(0)
            expect(page.locator(f'a[href^="{FORMATI}"]')).to_have_count(0)
            nella_larghezza(page)


def prova_visitatore(nav):
    for pagina in PARTENZE:
        preme(nav, pagina, "visitatore", "chiede di accedere e ricorda dove andare", f"/login?next={FORMATI}", "Accedi a QRFACILE")
