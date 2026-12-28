"""Marketing per ogni ruolo ammesso: collegamenti, anteprime, file QR, contatti in anteprima ed errori."""
from __future__ import annotations

import csv
import io
import re

import pytest
from ambiente import BASE
from moduli2_comuni import (
    al_centro_moduli,
    al_login,
    entrato,
    negata,
    scade_la_sessione,
)
from playwright.sync_api import expect
from prova_marketing import (  # noqa: F401 - app_con_indirizzo_https prepara l'app
    COMPLETI,
    DATI,
    PUBBLICO,
    SOCIAL,
    app_con_indirizzo_https,
    campagne,
    prepara,
)
from strumenti import leggi_file, scarica
from strumenti_moduli import compila, larghezza_in_piu

pytestmark = pytest.mark.area("moduli2_marketing")
RADICE = "/app/marketing"
SCHEDA = "/app/marketing/…"
ANTEPRIME = ("Anteprima smartphone ↗", "Prova la pagina ↗")
# Destinazioni scritte come nella matrice: distinguono due voci con lo stesso testo.
STATISTICHE = "/app/marketing/{row['slug']}/stats"
QR = {"SVG": "/app/marketing/{row['slug']}/qr.svg", "PNG": "/app/marketing/{row['slug']}/qr.png"}


def accedi(nav, db, ruolo):
    prepara(nav.contesto)
    return entrato(nav, db, ruolo)


def salvata(page, pulsante):
    page.get_by_role("button", name=pulsante, exact=True).click()
    expect(page).to_have_url(re.compile("/app/marketing/[0-9a-f]{24}$"))
    return page.url.rsplit("/", 1)[1]


@pytest.mark.parametrize("ruolo", ["cantina", "studio", "collaboratore", "business", "admin"])
def prova_m2_campagna_completa(nav, db, ruolo):
    page = nav.page
    account = accedi(nav, db, ruolo)
    page.goto(RADICE)
    with nav.controllo(RADICE, "Crea la prima campagna", "si apre la campagna vuota", ruolo):
        page.get_by_role("link", name="Crea la prima campagna", exact=True).click()
        expect(page).to_have_url(f"{BASE}{RADICE}/new")
        expect(page.locator('[name="title"]')).to_have_value("")
    with nav.controllo(f"{RADICE}/new", "← Tutte le campagne", "elenco ancora vuoto", ruolo):
        page.get_by_role("link", name="← Tutte le campagne", exact=True).click()
        expect(page).to_have_url(f"{BASE}{RADICE}")
        expect(page.get_by_text("Da un QR alla tua prossima offerta")).to_be_visible()
    with nav.controllo(RADICE, "+ Nuova campagna", "campagna vuota", ruolo):
        page.get_by_role("link", name="+ Nuova campagna", exact=True).click()
        expect(page).to_have_url(f"{BASE}{RADICE}/new")
        expect(page.locator('[name="title"]')).to_have_value("")
    compila(page, DATI)
    for pulsante in ANTEPRIME:
        with nav.controllo(f"{RADICE}/new", pulsante, "anteprima dei testi scritti, senza salvare nulla", ruolo):
            with nav.contesto.expect_page() as nuova:
                page.get_by_role("button", name=pulsante, exact=True).click()
            expect(nuova.value.get_by_text("Anteprima privata · nessun conteggio")).to_be_visible()
            expect(nuova.value.get_by_role("heading", level=1)).to_have_text(DATI["title"])
            assert campagne(db, account) == [] and larghezza_in_piu(nav, nuova.value) == 0
            nuova.value.close()
    slug = salvata(page, "Salva bozza")
    for pulsante in ANTEPRIME:
        with nav.controllo(SCHEDA, pulsante, "anteprima della bozza salvata, con il testo cambiato e non salvato", ruolo):
            page.locator('[name="title"]').fill("Titolo in prova")
            with nav.contesto.expect_page() as nuova:
                page.get_by_role("button", name=pulsante, exact=True).click()
            expect(nuova.value.get_by_role("heading", level=1)).to_have_text("Titolo in prova")
            assert campagne(db, account)[0]["draft"]["title"] == DATI["title"]
            nuova.value.close()
    page.locator('[name="title"]').fill(DATI["title"])
    with nav.controllo(SCHEDA, "Pubblica", "campagna attiva con i testi scritti", ruolo):
        page.get_by_role("button", name="Pubblica", exact=True).click()
        expect(page.get_by_text("Attiva", exact=True)).to_be_visible()
        assert [(c["slug"], c["published"]["title"]) for c in campagne(db, account)] == [(slug, DATI["title"])]
    for formato in QR:
        with nav.controllo(SCHEDA, f"QR {formato}", "file valido con l'indirizzo della campagna", ruolo, destinazione=QR[formato]):
            nome, dati = scarica(page, page.get_by_role("link", name=f"QR {formato}", exact=True))
            assert nome.endswith(formato.lower()) and leggi_file(nav, nome, dati) == f"{PUBBLICO}/m/{slug}"
    db.execute("INSERT INTO marketing_days (campaign, day, openings) VALUES (%s, (now() AT TIME ZONE 'Europe/Rome')::date, 4)", (slug,))
    with nav.controllo(SCHEDA, "Statistiche", "aperture della stessa campagna", ruolo, destinazione=STATISTICHE):
        page.get_by_role("link", name="Statistiche", exact=True).click()
        expect(page).to_have_url(f"{BASE}{RADICE}/{slug}/stats")
        expect(page.get_by_text("4 aperture negli ultimi 30 giorni · 4 oggi")).to_be_visible()
        assert larghezza_in_piu(nav, page) == 0
    with nav.controllo(f"{SCHEDA}/stats", "Scarica CSV", "30 giorni e totale giusto", ruolo, destinazione="?download=true"):
        nome, dati = scarica(page, page.get_by_role("link", name="Scarica CSV", exact=True))
        tabella = list(csv.reader(io.StringIO(dati.decode()), delimiter=";"))
        assert nome == "aperture.csv" and len(tabella) == 31 and sum(int(r[1]) for r in tabella[1:]) == 4
    with nav.controllo(f"{SCHEDA}/stats", "← Campagna", "si torna alla campagna; il tasto Indietro riapre le statistiche", ruolo):
        page.get_by_role("link", name="← Campagna", exact=True).click()
        expect(page).to_have_url(f"{BASE}{RADICE}/{slug}")
        page.go_back()
        expect(page).to_have_url(f"{BASE}{RADICE}/{slug}/stats")
        expect(page.get_by_text("4 aperture negli ultimi 30 giorni · 4 oggi")).to_be_visible()
    page.goto(RADICE)
    with nav.controllo(RADICE, "QR SVG", "file valido con l'indirizzo della campagna", ruolo, destinazione=QR["SVG"]):
        nome, dati = scarica(page, page.get_by_role("link", name="QR SVG", exact=True))
        assert leggi_file(nav, nome, dati) == f"{PUBBLICO}/m/{slug}"
    with nav.controllo(RADICE, "Statistiche", "si aprono le aperture della campagna", ruolo, destinazione=STATISTICHE):
        page.get_by_role("link", name="Statistiche", exact=True).click()
        expect(page).to_have_url(f"{BASE}{RADICE}/{slug}/stats")
        expect(page.get_by_role("heading", name=DATI["title"], exact=True)).to_be_visible()
    page.goto(RADICE)
    with nav.controllo(RADICE, "Gestisci", "si apre la campagna", ruolo):
        page.get_by_role("link", name="Gestisci", exact=True).click()
        expect(page).to_have_url(f"{BASE}{RADICE}/{slug}")
        expect(page.locator('[name="title"]')).to_have_value(DATI["title"])
    with nav.controllo(SCHEDA, "Apri pagina", "si apre la pagina pubblica", ruolo):
        page.get_by_role("link", name="Apri pagina", exact=True).click()
        expect(page).to_have_url(f"{PUBBLICO}/m/{slug}")
        expect(page.get_by_role("heading", level=1)).to_have_text(DATI["title"])
    page.goto(RADICE)
    with nav.controllo(RADICE, "← Centro moduli", "si apre il Centro moduli", ruolo):
        page.get_by_role("link", name="← Centro moduli", exact=True).click()
        al_centro_moduli(page)
        expect(page.get_by_role("button", name=re.compile("QRFacile Marketing")).first).to_be_visible()


@pytest.mark.parametrize("ruolo", ["cantina", "business"])
def prova_m2_contatti_in_anteprima(nav, db, ruolo):
    page = nav.page
    accedi(nav, db, ruolo)
    page.goto(f"{RADICE}/new")
    compila(page, COMPLETI)
    salvata(page, "Salva bozza")

    def anteprima():
        with nav.contesto.expect_page() as nuova:
            page.get_by_role("button", name="Prova la pagina ↗", exact=True).click()
        expect(nuova.value.get_by_role("heading", level=1)).to_have_text(COMPLETI["title"])
        return nuova.value

    vista = anteprima()
    with nav.controllo(SCHEDA, "Copia codice", "il codice del buono è negli appunti", ruolo):
        vista.get_by_role("button", name="Copia codice", exact=True).click()
        expect(vista.locator("#copy-state")).to_have_text("Codice copiato")
        assert vista.evaluate("navigator.clipboard.readText()") == COMPLETI["coupon"]
    vista.close()
    attesi = {"Prenota ora": COMPLETI["url"], "Scrivi su WhatsApp": "https://wa.me/393331234567",
              **{nome: COMPLETI[chiave] for nome, chiave in SOCIAL.items()}}
    for nome, arrivo in attesi.items():
        vista = anteprima()
        with nav.controllo(SCHEDA, nome, f"dall'anteprima si apre {arrivo}", ruolo):
            vista.get_by_role("link", name=nome, exact=True).click()
            expect(vista).to_have_url(arrivo)
            expect(vista.get_by_role("heading", level=1)).to_have_text(arrivo)
        vista.close()
    compila(page, {"cta": ""})
    vista = anteprima()
    with nav.controllo(SCHEDA, "Scopri di più", "senza testo proprio il pulsante si chiama così e porta alla destinazione", ruolo):
        vista.get_by_role("link", name="Scopri di più", exact=True).click()
        expect(vista).to_have_url(COMPLETI["url"])
        expect(vista.get_by_role("heading", level=1)).to_have_text(COMPLETI["url"])


def prova_m2_sessione_scaduta_e_permessi(nav, db):
    page = nav.page
    azienda = accedi(nav, db, "business")
    page.goto(f"{RADICE}/new")
    compila(page, DATI)
    slug = salvata(page, "Pubblica")
    altra = nav.nuovo_contesto().new_page()
    with nav.controllo(RADICE, "indirizzo senza accesso", "si chiede di entrare", "visitatore"):
        altra.goto(RADICE)
        al_login(altra)
    entrato(nav, db, "studio", altra)
    with nav.controllo(f"{SCHEDA}/stats", "campagna di un altro account", "pagina, statistiche e QR non si aprono", "studio"):
        nav.ammetti("status of 404")
        for indirizzo in (slug, f"{slug}/stats", f"{slug}/qr.svg"):
            altra.goto(f"{RADICE}/{indirizzo}")
            negata(altra, "Pagina non trovata")
            expect(altra.get_by_text(DATI["title"])).to_have_count(0)
    scade_la_sessione(db, azienda)
    with nav.controllo(SCHEDA, "Pubblica", "sessione scaduta: si torna al login e la pagina pubblica non cambia", "business"):
        page.locator('[name="title"]').fill("Non deve arrivare")
        page.get_by_role("button", name="Pubblica", exact=True).click()
        al_login(page)
        assert [(c["draft"]["title"], c["published"]["title"]) for c in campagne(db, azienda)] == [(DATI["title"], DATI["title"])]
    nav.entra(azienda["email"], azienda["parola"])
    expect(page).to_have_url(re.compile("/app/"))
    page.goto(f"{RADICE}/{slug}")
    scade_la_sessione(db, azienda)
    with nav.controllo(SCHEDA, "Statistiche", "sessione scaduta: si torna al login", "business", destinazione=STATISTICHE):
        page.get_by_role("link", name="Statistiche", exact=True).click()
        expect(page).to_have_url(re.compile("/login"))
