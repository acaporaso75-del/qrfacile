"""Retroetichetta con la stampa GS1 accesa, vista da studio, collaboratore e amministratore."""
from __future__ import annotations

import re

import pypdfium2
import pytest
import zxingcpp
from aiuti_etichette import prepara  # noqa: F401 - fixture
from ambiente import BASE, VINO
from passi_admin_studio import arrivato, entra, scade_la_sessione
from passi_comuni2 import INTERNI, da_lavoro, menu_in_alto, persona
from playwright.sync_api import expect
from prova_sito_retro import GTIN, app, immagini_visibili  # noqa: F401 - app e' la fixture con GS1 acceso
from sito import attendi_file, controlla_contenuto, raccogli_file

pytestmark = pytest.mark.area("comuni2_retro")
GUIDA, LOTTO = "/guide/retroetichetta", "/app/wine/…/retro"
PREVENTIVO = "/support?subject=Preventivo+retroetichetta+-+Mercato+generale"


@pytest.fixture
def lotto(db, cantina, prepara):  # noqa: F811
    dati = prepara("pubblicato")
    codice = f"L{dati['w']}"
    db.execute("INSERT INTO wine_gs1_lots (wine_id, gtin, lot) VALUES (%s,%s,%s)", (dati["w"], GTIN, codice))
    return {**dati, "retro": f"/app/wine/{dati['w']}/retro", "url": f"{BASE}/01/{GTIN}/10/{codice}"}


@pytest.fixture(params=INTERNI)
def account(request, db):
    return persona(db, request.param)


def prova_retro_del_lotto(nav, db, cantina, lotto, account):
    page, ruolo, scaricati = nav.page, account["ruolo"], raccogli_file(nav)
    da_lavoro(db, account, cantina, lotto["l"])
    entra(nav, account)
    page.goto(lotto["retro"])
    with nav.controllo(LOTTO, "Aggiorna anteprima e stima", "modello e percorso scelti applicati al lotto", ruolo):
        page.get_by_label("Modello grafico").select_option("salvia")
        page.get_by_label("Dove la userai").select_option("gdo")
        page.get_by_role("button", name="Aggiorna anteprima e stima").click()
        expect(page).to_have_url(f"{BASE}{lotto['retro']}?stile=salvia&percorso=gdo")
        expect(page.locator("#retro-estimate")).to_have_text("Preparazione GDO")
        expect(page.get_by_alt_text("Bozza della retroetichetta, modello Verde salvia")).to_be_visible()
        immagini_visibili(page)
    with nav.controllo(LOTTO, "Scarica bozza PDF", "PDF con il nome del vino, il QR del lotto e l'EAN giusti", ruolo):
        page.get_by_role("link", name="Scarica bozza PDF").click()
        documento = pypdfium2.PdfDocument(attendi_file(page, scaricati))
        testo = documento[0].get_textpage().get_text_range()
        codici = {c.text for c in zxingcpp.read_barcodes(documento[0].render(scale=5).to_pil().convert("RGB"))}
        pagine = len(documento)
        documento.close()
        assert pagine == 1 and VINO in testo and codici == {lotto["url"], GTIN[1:]}
    with nav.controllo(LOTTO, "Apri il report del lotto", "si apre il report di questo vino", ruolo):
        page.get_by_role("link", name="Apri il report del lotto").click()
        expect(page).to_have_url(f"{BASE}/app/wine/{lotto['w']}/compliance-report")
        expect(page.locator("main").get_by_text(VINO).first).to_be_visible()


def prova_collegamenti_dal_lotto(nav, db, cantina, lotto, account):
    page, ruolo = nav.page, account["ruolo"]
    da_lavoro(db, account, cantina, lotto["l"])
    entra(nav, account)
    for nome, arrivo in {"Guida retroetichetta": "/guide#retroetichetta", "Confronta le stampanti Snapweb": "/guide#stampanti-cantina",
                         "Chiedi il preventivo": PREVENTIVO}.items():
        with nav.controllo(LOTTO, nome, f"apre {arrivo}", ruolo):
            page.goto(lotto["retro"])
            page.get_by_role("link", name=nome, exact=True).click()
            expect(page).to_have_url(BASE + arrivo)
            controlla_contenuto(page, arrivo)
    with nav.controllo(LOTTO, "Dashboard", "apre la bacheca con questo vino", ruolo, "/app/dashboard"):
        page.goto(lotto["retro"])
        page.locator(".topbar-actions").get_by_role("link", name="Dashboard", exact=True).click()
        assert arrivato(page, "bacheca-vini")
    page.goto(lotto["retro"])
    menu = menu_in_alto(page)
    with nav.controllo(LOTTO, "Menu", "apre il Centro Moduli", ruolo, "/app/start"):
        menu.click()
        assert arrivato(page, "menu")


def prova_retro_con_la_sessione_scaduta(nav, db, cantina, lotto, account):
    page = nav.page
    da_lavoro(db, account, cantina, lotto["l"])
    entra(nav, account)
    page.goto(lotto["retro"])
    scade_la_sessione(db, account)
    with nav.controllo(LOTTO, "Aggiorna anteprima e stima", "a sessione scaduta chiede di accedere", account["ruolo"]):
        page.get_by_role("button", name="Aggiorna anteprima e stima").click()
        expect(page).to_have_url(re.compile(rf"/login\?next=/app/wine/{lotto['w']}/retro"))
        expect(page.get_by_text(VINO)).to_have_count(0)


@pytest.mark.parametrize("ruolo", ["studio", "collaboratore"])
def prova_retro_senza_permesso_di_export(nav, db, cantina, lotto, ruolo):
    page, account = nav.page, persona(db, ruolo)
    nav.ammetti("403")
    da_lavoro(db, account, cantina, lotto["l"], export=False)
    entra(nav, account)
    with nav.controllo(LOTTO, "apertura della pagina", "senza il permesso di esportare non si vede e non si scarica nulla", ruolo):
        for via in (lotto["retro"], f"{lotto['retro']}/bozza.pdf"):
            assert page.goto(via).status == 403, via
            expect(page.get_by_text(VINO)).to_have_count(0)


def prova_guida_da_dentro(nav, account):
    page, ruolo = nav.page, account["ruolo"]
    entra(nav, account)
    page.goto(GUIDA)
    with nav.controllo(GUIDA, "Aggiorna anteprima e stima", "prodotto, modello e percorso scelti", ruolo):
        page.get_by_label("Tipo di prodotto").select_option("birra")
        page.get_by_label("Modello grafico").select_option("lineare")
        page.get_by_label("Dove la userai").select_option("su-misura")
        page.get_by_role("button", name="Aggiorna anteprima e stima").click()
        expect(page).to_have_url(f"{BASE}{GUIDA}?bevanda=birra&stile=lineare&percorso=su-misura")
        expect(page.locator("#retro-estimate")).to_have_text("Progetto su misura")
        immagini_visibili(page)
    with nav.controllo(GUIDA, "Chiedi informazioni per il tuo prodotto", "apre l'assistenza con il prodotto scelto", ruolo):
        page.get_by_role("link", name="Chiedi informazioni per il tuo prodotto").click()
        expect(page).to_have_url(f"{BASE}/support?subject=Retroetichetta+-+Birra")
        controlla_contenuto(page, "/support")
    with nav.controllo(GUIDA, "Torna alle guide", "apre le guide", ruolo):
        page.goto(GUIDA)
        page.get_by_role("link", name="Torna alle guide", exact=True).click()
        expect(page).to_have_url(f"{BASE}/guide")
        controlla_contenuto(page, "/guide")
    with nav.controllo(GUIDA, "Gestisci i tuoi formati ed EAN", "senza una cantina scelta spiega come sceglierla", ruolo):
        page.goto(GUIDA)
        page.get_by_role("link", name="Gestisci i tuoi formati ed EAN").click()
        expect(page).to_have_url(f"{BASE}/app/wine-formats")
        expect(page.get_by_role("heading", name="Scegli la cantina", exact=True)).to_be_visible()
