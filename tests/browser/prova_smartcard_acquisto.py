"""Area smartcard_acquisto: SmartCard pagata su un PayPal finto e locale, anche con doppio clic.

Le vendite accettano solo il database di staging o di produzione: qui il nome del database e'
simulato, quindi queste prove non dimostrano che quel controllo e la sua migrazione funzionino.
"""
from __future__ import annotations

import re

import psycopg
import pytest
from ambiente import BASE, RADICE
from biglietti_comuni import ELENCO, accedi, crea_biglietto
from finto_paypal import chromium, dai_dati_fattura, due_clic_lenti, ordini, paypal, su_paypal  # noqa: F401
from playwright.sync_api import expect

pytestmark = pytest.mark.area("smartcard_acquisto")
PAGA = "SmartCard Individuale · Paga 9,90 € IVA inclusa con PayPal Sandbox"
IN_CORSO = "Hai già un pagamento SmartCard in corso. Controlla gli ordini prima di riprovare."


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


@pytest.fixture
def cliente(nav, db, cantina, paypal):  # noqa: F811
    """Un biglietto pubblicato, prova gratuita finita e dati per la fattura completi."""
    crea_biglietto(db, cantina)
    dai_dati_fattura(db, cantina)
    db.execute("""INSERT INTO smartcard_trials (owner_id, started_at, expires_at)
                  VALUES (%s, now() - interval '100 days', now() - interval '100 days' + interval '2160 hours')""", (cantina["id"],))
    accedi(nav, cantina)
    return cantina


def prepara(page):
    page.goto(ELENCO)
    pulsante = page.get_by_role("button", name=PAGA, exact=True)
    page.locator("form", has=pulsante).get_by_role("checkbox").check()
    return pulsante


@pytest.mark.parametrize("lento", [False, True])
def prova_doppio_clic(nav, db, paypal, cliente, lento):  # noqa: F811
    page = nav.page
    paypal.attesa = 1.5 if lento else 0
    with nav.controllo(ELENCO, PAGA, "doppio clic: si arriva a PayPal con un solo ordine"):
        pulsante = prepara(page)
        if lento:
            due_clic_lenti(page, pulsante)
        else:
            pulsante.dblclick()
        su_paypal(page, "9,90")
        ordine, = ordini(db, cliente)
        assert (ordine["pack"], ordine["status"], ordine["amount_cents"]) == ("pass_social1", "pending", 990)
        paypal.di(ordine["id"])


def prova_acquisto_completo(nav, db, paypal, cliente):  # noqa: F811
    page = nav.page
    with nav.controllo(ELENCO, PAGA, "pagato: si torna ai biglietti con SmartCard attiva"):
        prepara(page).click()
        su_paypal(page, "9,90")
        page.get_by_role("link", name="Paga ora").click()
        expect(page).to_have_url(f"{BASE}{ELENCO}#smartcard")
        ordine, = ordini(db, cliente)
        assert ordine["status"] == "paid"
        expect(page.locator("#smartcard")).to_contain_text(re.compile(rf"Ordine {ordine['id']} · 1/1 biglietti"))
        expect(page.get_by_role("button", name=PAGA, exact=True)).to_have_count(0)


def prova_due_finestre(nav, db, paypal, cliente):  # noqa: F811
    prima, seconda = nav.page, nav.contesto.new_page()
    pulsante, altro = prepara(prima), prepara(seconda)
    pulsante.click()
    su_paypal(prima, "9,90")
    nav.ammetti("409")
    with nav.controllo(ELENCO, PAGA, "acquisto già avviato in un'altra finestra: messaggio chiaro e un solo ordine"):
        altro.click()
        expect(seconda.get_by_text(IN_CORSO)).to_be_visible()
        assert len(ordini(db, cliente)) == 1
    with nav.controllo("/paypal/start", "Vai ai tuoi ordini", "dalla pagina d'errore si aprono gli ordini"):
        seconda.get_by_role("link", name="Vai ai tuoi ordini", exact=True).click()
        expect(seconda).to_have_url(f"{BASE}/app/billing")
