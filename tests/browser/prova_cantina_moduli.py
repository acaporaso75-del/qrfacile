"""Cantina con moduli, piani e grafiche AI accesi: Centro Moduli e pagamento di un piano su un PayPal finto.

Ambiente di prova, vedi avvio_di_cantina/sitecustomize.py: queste prove dicono che collegamenti e pagamento funzionano,
non che la scelta degli stili del modello vero sia buona ne' che le migrazioni dei piani siano applicabili.
"""
from __future__ import annotations

import re

import psycopg
import pytest
from aiuti_cantina import chiudi_sessioni, sessione_scaduta
from aiuti_etichette import testo_pagina
from ambiente import BASE, RADICE
from finto_paypal import ANNULLATO, chromium, dai_dati_fattura, entra, ordini, paypal, su_paypal  # noqa: F401 - fixture comprese
from playwright.sync_api import expect
from prova_acquisti_piani import attivi, tabelle_dei_piani  # noqa: F401 - fixture
from strumenti_moduli import attendi

pytestmark = pytest.mark.area("cantina_moduli")
PAGA = "Paga 4,90 € con PayPal"
PIANO = "/app/piani?sku=link"


@pytest.fixture(scope="session", autouse=True)
def tutto_acceso(dsn):
    """Interruttori dei moduli e tabelle delle grafiche, dal file del repository senza il controllo sul nome del database."""
    testo = (RADICE / "sql" / "2026_ai_studio_staging.sql").read_text(encoding="utf-8")
    tabelle, tolti = re.subn(r"DO \$\$.*?END \$\$;", "", testo, flags=re.S)
    assert tolti == 1
    with psycopg.connect(dsn, autocommit=True) as db:
        db.execute(tabelle)
        db.execute("UPDATE module_switches SET enabled=TRUE")


@pytest.fixture
def entrata(nav, db, cantina, paypal):  # noqa: F811
    dai_dati_fattura(db, cantina)
    entra(nav, cantina)
    return cantina


# modulo: (indirizzo, testo della pagina, chiave delle grafiche AI)
MODULI = {
    "dashboard": ("/app/dashboard", "Il tuo primo vino", "wine"),
    "link": ("/app/link", "I miei QR", "link"),
    "marketing": ("/app/marketing", "Campagne e pagine promozionali", "marketing"),
    "vcard": ("/app/business-cards", "Biglietti da visita digitali", "vcard"),
    "menu": ("/app/menu", "QRFacile Menù", "menu"),
    "quiz": ("/app/quiz", "QRFacile Quiz/Formazione", "quiz"),
    "warehouse": ("/app/warehouse", "QRFacile Magazzino", "warehouse"),
    "events": ("/app/events", "QRFacile Eventi", "events"),
}


@pytest.mark.parametrize("modulo", list(MODULI))
def prova_riquadro_del_modulo(nav, entrata, modulo):
    page, (href, testo, chiave) = nav.page, MODULI[modulo]
    page.goto("/app/start")
    riquadro = page.locator(f"button[name=mode][value={modulo}]")
    nome = " ".join(riquadro.inner_text().split())
    with nav.controllo("/app/start", nome, f"si apre {href}", destinazione="/app/start/select"):
        riquadro.click()
        expect(page).to_have_url(BASE + href)
        expect(testo_pagina(page)).to_contain_text(testo, use_inner_text=True, ignore_case=True)
    page.go_back()
    scelta = page.locator(".qr-choice", has=riquadro)
    if chiave == "wine":  # il riquadro porta solo ai vini: la grafica AI si apre dal cruscotto
        expect(riquadro).to_be_visible()
        expect(page.get_by_role("link", name="Personalizza con AI →", exact=True).first).to_be_visible()  # gli altri moduli la offrono
        expect(page.locator('a[href="/app/ai/wine"]')).to_have_count(0)
        return
    with nav.controllo("/app/start", "Personalizza con AI →", f"si apre la grafica del modulo {chiave}, con il suo modulo da compilare"):
        scelta.get_by_role("link", name="Personalizza con AI →", exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/ai/{chiave}")
        expect(page.get_by_role("heading", level=1)).to_contain_text("su misura")
        expect(page.locator(f'nav a[href="/app/ai/{chiave}"]')).to_have_attribute("aria-current", "page")
        expect(page.locator(f'form[action="/app/ai/{chiave}/generate"]')).to_be_visible()


def prova_grafiche_e_piani_dal_menu(nav, db, entrata):
    page = nav.page
    page.goto("/app/start")
    with nav.controllo("/app/start", "QRFacile AI · Guarda tre stili per ogni modulo →", "si vedono tre esempi di grafica"):
        page.get_by_role("link", name="QRFacile AI · Guarda tre stili per ogni modulo →", exact=True).click()
        expect(page).to_have_url(f"{BASE}/ai-demo/link")
        expect(page.get_by_role("heading", level=1)).to_have_text("Link su misura")
        expect(page.locator(".concept")).to_have_count(3)
    page.goto("/app/start")
    with nav.controllo("/app/start", "Piani e prezzi · Prova 90 giorni gratis →", "si aprono i piani, con la prova ancora da avviare"):
        page.get_by_role("link", name="Piani e prezzi · Prova 90 giorni gratis →", exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/piani")
        expect(page.get_by_role("heading", level=1)).to_have_text("90 giorni per provare QRFacile")
        expect(page.get_by_role("button", name="Avvia 90 giorni gratis", exact=True)).to_be_visible()
        assert attivi(db, entrata) == []
    for nome in ("Piani e prezzi · Prova 90 giorni gratis →", "Personalizza con AI →"):
        entra(nav, entrata)
        page.goto("/app/start")
        with nav.controllo("/app/start", nome, "con la sessione scaduta chiede di entrare di nuovo"):
            chiudi_sessioni(db, entrata)
            page.get_by_role("link", name=nome, exact=True).first.click()
            expect(page).to_have_url(re.compile("/login"))
            sessione_scaduta(page)


# ------------------------------------------------------------------ pagamento di un piano


def conferma(page):
    page.locator("#riepilogo input[name=fiscal_confirmation]").check()


def prova_paga_un_piano(nav, db, paypal, entrata):  # noqa: F811
    page = nav.page
    page.goto(PIANO)
    paga = page.get_by_role("button", name=PAGA, exact=True)
    expect(page.get_by_text("STAGING PRIVATO")).to_have_count(0)
    with nav.controllo("/app/piani", PAGA, "senza la conferma il browser ferma l'invio e non nasce nessun ordine"):
        paga.click()
        assert page.locator("#riepilogo input[name=fiscal_confirmation]").evaluate("e => e.validity.valueMissing")
        assert ordini(db, entrata) == []
    with nav.controllo("/app/piani", PAGA, "annullato su PayPal: si torna al piano, niente pagato e niente attivo"):
        conferma(page)
        paga.click()
        su_paypal(page, "4,90")
        page.get_by_role("link", name="Annulla e torna").press("Enter")
        expect(page).to_have_url(re.compile(r"/app/piani\?sku=link"))
        expect(page.get_by_role("status").filter(has_text=ANNULLATO)).to_be_visible()
        assert [o["status"] for o in ordini(db, entrata)] == ["cancelled"] and attivi(db, entrata) == []
    with nav.controllo("/app/piani", PAGA, "pagato: 4,90 € una volta sola e un solo piano Link attivo"):
        conferma(page)
        paga.dblclick()
        su_paypal(page, "4,90")
        page.get_by_role("link", name="Paga ora").press("Enter")
        expect(page).to_have_url(re.compile("/app/piani"))
        attendi(page, lambda: attivi(db, entrata), "piano non attivato")
        piano, = attivi(db, entrata)
        assert (piano["sku"], piano["amount_cents"]) == ("link", 490)
        assert [(o["status"], o["amount_cents"]) for o in ordini(db, entrata)] == [("cancelled", 490), ("paid", 490)]


def prova_paga_con_sessione_scaduta(nav, db, paypal, entrata):  # noqa: F811
    page = nav.page
    page.goto(PIANO)
    conferma(page)
    with nav.controllo("/app/piani", PAGA, "sessione scaduta: chiede di entrare di nuovo e non crea ordini"):
        chiudi_sessioni(db, entrata)
        page.get_by_role("button", name=PAGA, exact=True).click()
        expect(page).to_have_url(re.compile("/login"))
        sessione_scaduta(page)
        assert ordini(db, entrata) == []
