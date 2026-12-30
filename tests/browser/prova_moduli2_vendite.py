"""Piani SmartCard dopo la prova gratuita, pagati su un PayPal finto e locale.

Le vendite accettano solo il database di staging o di produzione: qui il nome del database e'
simulato, quindi queste prove non dimostrano che quel controllo e la sua migrazione funzionino.
"""
from __future__ import annotations

import re
from urllib.parse import urlsplit

import psycopg
import pytest
from ambiente import BASE, RADICE
from biglietti_comuni import ELENCO, crea_biglietto
from finto_paypal import (  # noqa: F401 - fixture comprese
    ANNULLATO,
    IN_ATTESA,
    PARTITA_IVA,
    RIFIUTATO,
    chromium,
    dai_dati_fattura,
    ordini,
    paypal,
    su_paypal,
)
from moduli2_comuni import entrato, scade_la_sessione
from playwright.sync_api import expect
from strumenti_moduli import larghezza_in_piu

pytestmark = pytest.mark.area("moduli2_vendite")
# sku: (nome, prezzo, biglietti compresi)
PIANI = {"social1": ("SmartCard Individuale", "9,90", 1), "social5": ("SmartCard Team 5", "39,90", 5),
         "social10": ("SmartCard Team 10", "69,90", 10)}
ALTRI = "Contattaci per più di 10 biglietti"
RICOMINCIA = "Annulla e ricomincia"
FATTURA = "Controlla i dati di fatturazione"


def pulsante_di(sku):
    nome, prezzo, _ = PIANI[sku]
    return f"{nome} · Paga {prezzo} € IVA inclusa con PayPal Sandbox"


@pytest.fixture(scope="session", autouse=True)
def tabelle_delle_vendite(dsn):
    percorso = "SET search_path = public, pg_catalog"
    with psycopg.connect(dsn, autocommit=True) as db:
        db.execute("""CREATE FUNCTION public.current_database() RETURNS name LANGUAGE sql STABLE
                      AS $$ SELECT 'qrfacile_staging_db'::name $$""")
        nome = db.execute("SELECT pg_catalog.current_database()").fetchone()[0]
        db.execute(f'ALTER DATABASE "{nome}" {percorso}')
        db.execute(percorso)
        db.execute((RADICE / "sql" / "2026_smartcard_sales.sql").read_text(encoding="utf-8"))
        db.execute("""CREATE TABLE module_checkout_requests(
              owner_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
              request_key TEXT NOT NULL CHECK(request_key ~ '^[0-9a-f]{32}$'), PRIMARY KEY(owner_id,request_key))""")


def cliente(nav, db, ruolo="cantina", quanti=1, fattura=True):
    """Persona entrata, con la prova gratuita finita e i suoi biglietti pubblicati."""
    account = entrato(nav, db, ruolo)
    for _ in range(quanti):
        crea_biglietto(db, account)
    if fattura:
        dai_dati_fattura(db, account)
    db.execute("""INSERT INTO smartcard_trials (owner_id, started_at, expires_at)
                  VALUES (%s, now() - interval '100 days', now() - interval '100 days' + interval '2160 hours')""", (account["id"],))
    nav.page.goto(ELENCO)
    expect(nav.page.get_by_text("Prova terminata il")).to_be_visible()
    return account


def conferma(page, sku):
    """Spunta la conferma del piano scelto: ogni piano ha la sua."""
    page.locator("form", has=page.get_by_role("button", name=pulsante_di(sku), exact=True)).get_by_role("checkbox").check()


def vendite(db, account):
    return db.execute("SELECT * FROM smartcard_sales WHERE owner_id=%s", (account["id"],)).fetchall()


@pytest.mark.parametrize("ruolo, sku", [("cantina", "social1"), ("cantina", "social5"), ("studio", "social10")])
def prova_m2_vendite_acquisto(nav, db, paypal, ruolo, sku):  # noqa: F811
    page, (nome, prezzo, posti) = nav.page, PIANI[sku]
    account = cliente(nav, db, ruolo)
    assert larghezza_in_piu(nav, page) == 0
    with nav.controllo(ELENCO, pulsante_di(sku), "senza la conferma il browser la chiede e non parte nulla", ruolo):
        page.get_by_role("button", name=pulsante_di(sku), exact=True).click()
        assert page.locator("form", has=page.get_by_role("button", name=pulsante_di(sku), exact=True)).get_by_role("checkbox").evaluate(
            "e => e.validity.valueMissing")
        assert ordini(db, account) == []
    with nav.controllo(ELENCO, pulsante_di(sku), f"{nome}: PayPal chiede il prezzo giusto, poi 12 mesi attivi", ruolo):
        conferma(page, sku)
        page.get_by_role("button", name=pulsante_di(sku), exact=True).click()
        su_paypal(page, prezzo)
        page.get_by_role("link", name="Paga ora").click()
        expect(page).to_have_url(f"{BASE}{ELENCO}#smartcard")
        ordine, = ordini(db, account)
        venduto, = vendite(db, account)
        expect(page.locator("#smartcard")).to_contain_text(f"Ordine {ordine['id']} · 1/{posti} biglietti")
        assert (ordine["status"], ordine["pack"], f"{ordine['amount_cents'] / 100:.2f}") == ("paid", f"pass_{sku}", prezzo.replace(",", "."))
        assert venduto["seats"] == posti and 364 <= (venduto["ends_at"] - venduto["starts_at"]).days <= 366
        expect(page.get_by_role("button", name=re.compile("Paga"))).to_have_count(0)
    with nav.controllo(ELENCO, "SmartCard Social", "con il piano pagato si riapre il kit", ruolo):
        page.get_by_role("link", name="SmartCard Social", exact=True).click()
        expect(page).to_have_url(re.compile("/social$"))
        expect(page.locator(".sc-name")).to_have_text("Ada Prova")


def prova_m2_vendite_piani_per_numero_di_biglietti(nav, db):
    page = nav.page
    account = cliente(nav, db, quanti=2)

    def offerti():
        return [p for p in PIANI if page.get_by_role("button", name=pulsante_di(p), exact=True).count()]

    assert offerti() == ["social5", "social10"]
    for quanti, attesi in ((6, ["social10"]), (11, [])):
        for _ in range(quanti - (2 if quanti == 6 else 6)):
            crea_biglietto(db, account)
        page.reload()
        expect(page.get_by_text(f"Hai {quanti} biglietti pubblicati.")).to_be_visible()
        assert offerti() == attesi
    with nav.controllo(ELENCO, ALTRI, "oltre 10 biglietti nessun acquisto, si apre l'assistenza"):
        page.get_by_role("link", name=ALTRI, exact=True).click()
        expect(page).to_have_url(f"{BASE}/support")
        expect(page.get_by_role("heading", level=1)).to_have_text("Supporto e assistenza")


@pytest.mark.parametrize("ruolo", ["cantina", "studio"])
def prova_m2_vendite_dati_di_fatturazione(nav, db, paypal, ruolo):  # noqa: F811
    page = nav.page
    account = cliente(nav, db, ruolo, fattura=False)
    with nav.controllo(ELENCO, pulsante_di("social1"), "senza dati per la fattura: si apre il modulo e nessun ordine", ruolo):
        conferma(page, "social1")
        page.get_by_role("button", name=pulsante_di("social1"), exact=True).click()
        expect(page).to_have_url(re.compile("/app/billing-profile"))
        expect(page.get_by_role("alert").filter(has_text="Prima dell'acquisto completa i dati per la fattura.")).to_be_visible()
        assert ordini(db, account) == []
    dai_dati_fattura(db, account)
    page.goto(ELENCO)
    with nav.controllo(ELENCO, FATTURA, "si aprono i dati salvati", ruolo):
        page.get_by_role("link", name=FATTURA, exact=True).click()
        expect(page).to_have_url(re.compile("/app/billing-profile"))
        expect(page.get_by_label("Partita IVA (aziende)")).to_have_value(PARTITA_IVA)
    with nav.controllo("/app/billing-profile", "Salva dati fattura", "si torna ai biglietti per scegliere il piano", ruolo):
        page.get_by_role("button", name="Salva dati fattura", exact=True).click()
        expect(page).to_have_url(f"{BASE}{ELENCO}")
        expect(page.get_by_role("button", name=pulsante_di("social1"), exact=True)).to_be_visible()


def prova_m2_vendite_annullato_e_ripreso(nav, db, paypal):  # noqa: F811
    page = nav.page
    account = cliente(nav, db)
    with nav.controllo(ELENCO, pulsante_di("social1"), "annullato su PayPal: messaggio chiaro, nessun piano e si può ripartire"):
        conferma(page, "social1")
        page.get_by_role("button", name=pulsante_di("social1"), exact=True).click()
        su_paypal(page, "9,90")
        page.get_by_role("link", name="Annulla e torna").click()
        expect(page.get_by_role("status").filter(has_text=ANNULLATO)).to_be_visible()
        assert urlsplit(page.url).path == ELENCO
        assert [o["status"] for o in ordini(db, account)] == ["cancelled"] and vendite(db, account) == []
        conferma(page, "social1")
        page.get_by_role("button", name=pulsante_di("social1"), exact=True).click()
        su_paypal(page, "9,90")
        assert [o["status"] for o in ordini(db, account)] == ["cancelled", "pending"]


def prova_m2_vendite_rifiutato(nav, db, paypal):  # noqa: F811
    page = nav.page
    account = cliente(nav, db)
    with nav.controllo(ELENCO, pulsante_di("social1"), "carta rifiutata: messaggio chiaro e nessun piano attivo"):
        conferma(page, "social1")
        page.get_by_role("button", name=pulsante_di("social1"), exact=True).click()
        su_paypal(page, "9,90")
        paypal.guasto = "rifiuta"
        page.get_by_role("link", name="Paga ora").click()
        expect(page.get_by_role("alert").filter(has_text=RIFIUTATO)).to_be_visible()
        assert urlsplit(page.url).path == ELENCO
        assert vendite(db, account) == [] and ordini(db, account)[0]["status"] == "cancelled"
    paypal.guasto = ""
    with nav.controllo(ELENCO, pulsante_di("social1"), "dopo la carta rifiutata si ripaga subito: un solo incasso e piano attivo"):
        compra_e_paga(page)
        un_solo_incasso(db, paypal, account)


def compra_e_paga(page):
    conferma(page, "social1")
    page.get_by_role("button", name=pulsante_di("social1"), exact=True).click()
    su_paypal(page, "9,90")
    page.get_by_role("link", name="Paga ora").click()
    expect(page).to_have_url(f"{BASE}{ELENCO}#smartcard")


def un_solo_incasso(db, paypal, account):  # noqa: F811
    """Il primo ordine e' chiuso senza incassi, il secondo e' pagato una volta e ha attivato il piano."""
    primo, secondo = ordini(db, account)
    assert (primo["status"], secondo["status"]) == ("cancelled", "paid")
    assert [len(paypal.di(o["id"])["incassi"]) for o in (primo, secondo)] == [0, 1]
    venduto, = vendite(db, account)
    assert venduto["order_id"] == secondo["id"]


def prova_m2_vendite_indietro_e_ricomincia(nav, db, paypal):  # noqa: F811
    page = nav.page
    account = cliente(nav, db)
    conferma(page, "social1")
    page.get_by_role("button", name=pulsante_di("social1"), exact=True).click()
    su_paypal(page, "9,90")
    vecchia = nav.contesto.new_page()
    vecchia.goto(page.url)
    with nav.controllo(ELENCO, RICOMINCIA, "tasto Indietro da PayPal: si annulla l'ordine aperto e si riparte subito"):
        page.go_back()
        expect(page.get_by_text("Hai un acquisto non concluso")).to_be_visible()
        expect(page.get_by_role("button", name=re.compile("Paga"))).to_have_count(0)
        assert larghezza_in_piu(nav, page) == 0
        page.get_by_role("button", name=RICOMINCIA, exact=True).click()
        expect(page.get_by_role("status").filter(has_text=ANNULLATO)).to_be_visible()
        expect(page.get_by_role("button", name=pulsante_di("social1"), exact=True)).to_be_visible()
    vecchia.get_by_role("link", name="Paga ora").click()
    expect(vecchia.get_by_role("alert").filter(has_text="già stato annullato")).to_be_visible()
    assert paypal.di(ordini(db, account)[0]["id"])["incassi"] == []
    with nav.controllo(ELENCO, pulsante_di("social1"), "ricominciato: un solo incasso e piano attivo"):
        compra_e_paga(page)
        un_solo_incasso(db, paypal, account)


def prova_m2_vendite_esito_incerto(nav, db, paypal):  # noqa: F811
    page = nav.page
    account = cliente(nav, db)
    conferma(page, "social1")
    page.get_by_role("button", name=pulsante_di("social1"), exact=True).click()
    su_paypal(page, "9,90")
    paypal.guasto = "risposta persa"
    page.get_by_role("link", name="Paga ora").click()
    expect(page.get_by_role("alert").filter(has_text=IN_ATTESA)).to_be_visible()
    assert urlsplit(page.url).path == ELENCO
    with nav.controllo(ELENCO, "Vai ai tuoi ordini", "incasso già richiesto: niente nuovo acquisto né annullamento, si aprono gli ordini"):
        expect(page.get_by_role("button", name=re.compile(f"Paga|{RICOMINCIA}"))).to_have_count(0)
        page.get_by_role("link", name="Vai ai tuoi ordini", exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/billing")
    ordine, = ordini(db, account)
    assert ordine["status"] == "pending" and len(paypal.di(ordine["id"])["incassi"]) == 1


def prova_m2_vendite_paypal_non_risponde(nav, db, paypal):  # noqa: F811
    page = nav.page
    account = cliente(nav, db)
    paypal.guasto = "crea"
    with nav.controllo(ELENCO, pulsante_di("social1"), "PayPal non risponde: messaggio nella stessa pagina e si può riprovare"):
        conferma(page, "social1")
        page.get_by_role("button", name=pulsante_di("social1"), exact=True).click()
        expect(page.get_by_role("alert").filter(has_text="PayPal non è temporaneamente raggiungibile.")).to_be_visible()
        assert urlsplit(page.url).path == ELENCO
        assert [o["status"] for o in ordini(db, account)] == ["cancelled"]
        expect(page.get_by_role("button", name=pulsante_di("social1"), exact=True)).to_be_enabled()


def prova_m2_vendite_sessione_scaduta(nav, db, paypal):  # noqa: F811
    page = nav.page
    account = cliente(nav, db)
    conferma(page, "social1")
    scade_la_sessione(db, account)
    with nav.controllo(ELENCO, pulsante_di("social1"), "sessione scaduta: si torna al login e nessun ordine"):
        page.get_by_role("button", name=pulsante_di("social1"), exact=True).click()
        expect(page).to_have_url(re.compile("/login"))
        assert ordini(db, account) == []
