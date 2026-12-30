"""Parole del giro 11, premendo i pulsanti: nuovo vino, commissioni, uscita, report e testata, a 390 px e su desktop."""
from __future__ import annotations

import re

import pytest
from aiuti_etichette import NUOVO_LOTTO, NUOVO_VINO, entra, prepara  # noqa: F401 - prepara e' una fixture
from ambiente import BASE
from passi_comuni2 import persona, tabella_commissioni
from playwright.sync_api import expect
from strumenti import pulsante_uscita

pytestmark = pytest.mark.area("g11_testi")


@pytest.fixture(scope="session", autouse=True)
def commissioni(dsn):
    tabella_commissioni(dsn)


def senza_scorrere(page):
    page.wait_for_load_state()  # senza lo stile la larghezza non vale
    assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")


def prova_g11_nuovo_vino(nav, db, cantina):
    page = nav.page
    entra(nav, cantina)
    page.goto("/app/start")
    with nav.controllo("/app/start", "🍷 Nuovo vino Prodotto", "si apre la pagina del vino, con lo stesso nome"):
        page.locator('.sidebar a[href="/app/new-wine-master"]').click()
        expect(page).to_have_title("QRFACILE · Nuovo vino")
        expect(page.locator("main")).to_contain_text(NUOVO_VINO)
        senza_scorrere(page)
    with nav.controllo("/app/new-wine-master", "Crea il vino", "il vino è salvato e il nuovo lotto dice di chi sono i QR"):
        page.get_by_label("Nome del vino", exact=True).fill("Greco di Prova")
        page.get_by_role("button", name="Crea il vino", exact=True).click()
        expect(page.locator("#wine-master-id option:checked")).to_have_text("Greco di Prova")
        expect(page.get_by_text("Vino salvato")).to_be_visible()
        expect(page.locator("main")).to_contain_text(NUOVO_LOTTO)
        expect(page.locator("main")).to_contain_text("usa 1 dei tuoi QR vino")
        assert db.execute("SELECT count(*) AS n FROM wines_master WHERE winery_id=%s", (cantina["cantina_id"],)).fetchone()["n"] == 1


def prova_g11_commissioni_ed_esci(nav, db):
    page, studio = nav.page, persona(db, "studio")
    db.execute("INSERT INTO commission_ledger (studio_user_id, amount_eur, status) VALUES (%s,1234.5,'maturing')", (studio["id"],))
    entra(nav, studio)
    page.goto("/app/start")
    with nav.controllo("/app/start", "💶 Commissioni Maturazione e pagamenti", "gli importi hanno la virgola", "studio"):
        page.locator('.sidebar a[href="/studio/commissions"]').click()
        expect(page.locator(".card .card", has_text="In maturazione")).to_contain_text("1.234,50€")
        expect(page.locator(".card .card", has_text="Pagato")).to_contain_text("0,00€")
        senza_scorrere(page)
    with nav.controllo("/studio/commissions", "Esci", "in tutta la pagina c'è solo «Esci», e chiude la sessione", "studio"):
        expect(page.get_by_text("Logout")).to_have_count(0)
        pulsante_uscita(page, "Esci", ".topbar-actions").click()
        expect(page).to_have_url(f"{BASE}/login")


def prova_g11_report_in_italiano(nav, cantina, prepara):  # noqa: F811
    page, dati = nav.page, prepara("bozza")
    entra(nav, cantina)
    page.goto(f"/app/wine/{dati['w']}/compliance-report")
    dettagli = "Evidenza e dettagli tecnici (per l’assistenza)"
    with nav.controllo("/app/wine/…/compliance-report", dettagli, "i dettagli si aprono e sono in italiano"):
        page.get_by_text(dettagli, exact=True).click()
        aperti = page.locator("details.ceTech")
        expect(aperti.get_by_text("Nome del vino", exact=True)).to_be_visible()
        testo = aperti.inner_text()
        assert not re.search(r"Wine name|\bNone\b|\bFalse\b|\bTrue\b|\[\]|\bnull\b", testo), testo
        senza_scorrere(page)


def prova_g11_testata_per_le_cantine(nav):
    page, verifica = nav.page, "/verify-email/" + "x" * 43
    nav.ammetti("404")
    page.goto(verifica)
    with nav.controllo("/verify-email/…", "Registrati come Cantina", "è il pulsante in evidenza e apre la registrazione", "visitatore"):
        in_evidenza = page.locator(".topbar .btn-primary")
        expect(in_evidenza).to_have_text("Registrati come Cantina")
        in_evidenza.click()
        expect(page).to_have_url(f"{BASE}/register-winery")
