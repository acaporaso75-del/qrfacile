"""Area acquisti_piani: piani dei moduli pagati su un PayPal finto e locale.

Le migrazioni dei piani accettano solo il database di staging o di produzione: qui le stesse
tabelle sono preparate dalla prova, che quindi non dimostra che quelle migrazioni funzionino.
Anche il controllo dell'ambiente dei piani e' sostituito, vedi avvio_di_prova/sitecustomize.py.
"""
from __future__ import annotations

import re

import psycopg
import pytest
from ambiente import crea_account
from finto_paypal import (
    ANNULLATO, RIFIUTATO, PARTITA_IVA, chromium, dai_dati_fattura, due_clic_lenti, entra, fatture, ordini, paypal, saldo, su_paypal, testo_xml,  # noqa: F401
)
from playwright.sync_api import expect

pytestmark = pytest.mark.area("acquisti_piani")
PIANI = {
    "link": ("Link dinamico", "4,90"), "marketing": ("Marketing", "9,90"), "vcard": ("Biglietti", "9,90"),
    "menu": ("Menù", "49,00"), "events": ("Eventi", "9,90"), "quiz": ("Quiz", "9,90"), "warehouse": ("Magazzino", "99,00"),
    "ai": ("Grafica AI", "4,90"), "business": ("Business", "9,90"), "professional": ("Professional", "24,90"),
}
PAGA_LINK = "Paga 4,90 € con PayPal Sandbox"
RICEVUTA = "Prova Sandbox completata"


@pytest.fixture(scope="session", autouse=True)
def tabelle_dei_piani(dsn):
    with psycopg.connect(dsn, autocommit=True) as db:
        db.execute("""
            CREATE TABLE module_passes(
              id BIGSERIAL PRIMARY KEY, owner_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
              sku TEXT NOT NULL CHECK(sku IN ('trial','link','marketing','vcard','menu','events','quiz','warehouse','ai','business','professional')),
              source TEXT NOT NULL CHECK(source IN ('trial','paypal_sandbox')),
              request_key TEXT NOT NULL, amount_cents INTEGER NOT NULL CHECK(amount_cents>=0),
              starts_at TIMESTAMPTZ NOT NULL, ends_at TIMESTAMPTZ, CHECK(ends_at IS NULL OR ends_at>starts_at),
              CHECK((sku='trial' AND source='trial' AND amount_cents=0) OR (sku<>'trial' AND source<>'trial' AND amount_cents>0)),
              UNIQUE(owner_id, request_key));
            CREATE UNIQUE INDEX module_pass_once ON module_passes(owner_id) WHERE sku='trial';
            CREATE TABLE module_allocations(
              pass_id BIGINT NOT NULL REFERENCES module_passes(id) ON DELETE CASCADE, kind TEXT NOT NULL, resource TEXT NOT NULL,
              allocated_at TIMESTAMPTZ NOT NULL DEFAULT now(), PRIMARY KEY(pass_id,kind,resource));
            CREATE TABLE module_checkout_requests(
              owner_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
              request_key TEXT NOT NULL CHECK(request_key ~ '^[0-9a-f]{32}$'), PRIMARY KEY(owner_id,request_key));""")


@pytest.fixture
def azienda(db):
    account = crea_account(db, "business")
    dai_dati_fattura(db, account)
    return account


@pytest.fixture
def entrata(nav, azienda, paypal):  # noqa: F811
    entra(nav, azienda)
    return azienda


def attivi(db, account):
    return db.execute("SELECT * FROM module_passes WHERE owner_id=%s ORDER BY id", (account["id"],)).fetchall()


def prepara(page, sku="link"):
    page.goto(f"/app/piani?sku={sku}")
    page.locator("#riepilogo input[name=fiscal_confirmation]").check()


def compra(page, pulsante=PAGA_LINK, totale="4,90"):
    prepara(page)
    page.get_by_role("button", name=pulsante, exact=True).click()
    su_paypal(page, totale)


@pytest.mark.parametrize("sku", PIANI)
def prova_scelta_e_acquisto(nav, db, posta, paypal, entrata, sku):  # noqa: F811
    page, (nome, prezzo) = nav.page, PIANI[sku]
    page.goto("/app/piani")
    with nav.controllo("/app/piani", "Vedi dettagli →", f"si apre il riepilogo «{nome}» con prezzo e pulsante", "business",
                       destinazione=f"/app/piani?sku={sku}#riepilogo"):
        page.locator("article").filter(has=page.get_by_role("heading", name=nome, exact=True)).get_by_role("link", name="Vedi dettagli →").click()
        expect(page).to_have_url(re.compile(rf"/app/piani\?sku={sku}#riepilogo$"))
        expect(page.locator("#riepilogo").get_by_role("heading", name=f"{nome} · {prezzo} €")).to_be_visible()
    pulsante = f"Paga {prezzo} € con PayPal Sandbox"
    with nav.controllo("/app/piani", pulsante, "PayPal chiede il prezzo giusto, poi ricevuta e un solo piano attivo", "business"):
        page.locator("#riepilogo input[name=fiscal_confirmation]").check()
        page.get_by_role("button", name=pulsante, exact=True).click()
        su_paypal(page, prezzo)
        page.get_by_role("link", name="Paga ora").click()
        expect(page.locator("#ricevuta").get_by_role("heading", name=RICEVUTA)).to_be_visible()
        expect(page.locator("#ricevuta")).to_contain_text(f"{nome} · {prezzo} €")
        ordine, = ordini(db, entrata)
        piano, = attivi(db, entrata)
        assert (piano["sku"], piano["source"], piano["request_key"]) == (sku, "paypal_sandbox", f"order:{ordine['id']}")
        assert ordine["status"] == "paid" and piano["amount_cents"] == ordine["amount_cents"]
        assert saldo(db, entrata, "generic") == saldo(db, entrata, "wine") == 0
    with nav.controllo("/app/piani", "fattura richiesta", "dati fiscali e totale all'ufficio", "business"):
        xml = testo_xml(fatture(posta, ordine["id"])[0])
        assert f"<Total>{prezzo.replace(',', '.')}</Total>" in xml and PARTITA_IVA in xml


def prova_collegamenti(nav, db, paypal, entrata):  # noqa: F811
    page = nav.page
    page.goto("/app/piani")
    with nav.controllo("/app/piani", "← Centro Moduli", "si apre il Centro Moduli", "business"):
        page.get_by_role("link", name="← Centro Moduli").click()
        expect(page).to_have_url(re.compile("/app/start$"))
        expect(page.get_by_role("heading", name="Centro Moduli", exact=True)).to_be_visible()
    page.goto("/app/piani?sku=link")
    with nav.controllo("/app/piani", "Controlla i dati di fatturazione", "si aprono i dati salvati", "business"):
        page.get_by_role("link", name="Controlla i dati di fatturazione").click()
        expect(page).to_have_url(re.compile("/app/billing-profile"))
        expect(page.get_by_label("Partita IVA (aziende)")).to_have_value(PARTITA_IVA)
    with nav.controllo("/app/billing-profile", "Salva dati fattura", "si torna al piano scelto", "business"):
        page.get_by_role("button", name="Salva dati fattura").click()
        expect(page).to_have_url(re.compile(r"/app/piani\?sku=link$"))
    compra(page)
    page.get_by_role("link", name="Paga ora").click()
    with nav.controllo("/app/piani", "Vai ai moduli", "dalla ricevuta si apre il Centro Moduli", "business"):
        page.get_by_role("link", name="Vai ai moduli").click()
        expect(page).to_have_url(re.compile("/app/start$"))
        expect(page.get_by_role("heading", name="Centro Moduli", exact=True)).to_be_visible()


def prova_dati_mancanti_e_casella(nav, db, paypal, nuovo_studio):  # noqa: F811
    page, studio = nav.page, nuovo_studio()
    entra(nav, studio)
    page.goto("/app/piani?sku=link")
    with nav.controllo("/app/piani", PAGA_LINK, "senza la conferma non parte nulla", "studio"):
        page.get_by_role("button", name=PAGA_LINK, exact=True).click()
        assert page.locator("#riepilogo input[name=fiscal_confirmation]").evaluate("e => e.validity.valueMissing")
        assert ordini(db, studio) == []
    with nav.controllo("/app/piani", PAGA_LINK, "senza dati per la fattura: si apre il modulo e nessun ordine", "studio"):
        page.locator("#riepilogo input[name=fiscal_confirmation]").check()
        page.get_by_role("button", name=PAGA_LINK, exact=True).click()
        expect(page).to_have_url(re.compile("/app/billing-profile"))
        expect(page.get_by_role("alert").filter(has_text="Prima dell'acquisto completa i dati per la fattura.")).to_be_visible()
        assert ordini(db, studio) == []


def prova_annullato_e_rifiutato(nav, db, posta, paypal, entrata):  # noqa: F811
    page = nav.page
    with nav.controllo("/app/piani", PAGA_LINK, "annullato: si torna al piano scelto, nessun piano attivo", "business"):
        compra(page)
        page.get_by_role("link", name="Annulla e torna").click()
        expect(page).to_have_url(re.compile(r"/app/piani\?sku=link&msg="))
        expect(page.get_by_role("status").filter(has_text=ANNULLATO)).to_be_visible()
        expect(page.get_by_role("button", name=PAGA_LINK, exact=True)).to_be_visible()
        assert ordini(db, entrata)[0]["status"] == "cancelled" and attivi(db, entrata) == []
    with nav.controllo("/app/piani", PAGA_LINK, "rifiutato: errore, nessun piano e nessuna fattura", "business"):
        compra(page)
        paypal.guasto = "rifiuta"
        page.get_by_role("link", name="Paga ora").click()
        expect(page.get_by_role("alert").filter(has_text=RIFIUTATO)).to_be_visible()
        assert attivi(db, entrata) == []
        fatture(posta, ordini(db, entrata)[1]["id"], 0)


def prova_avviso_doppio_e_ritorno_ripetuto(nav, db, posta, paypal, entrata):  # noqa: F811
    page = nav.page
    compra(page)
    page.get_by_role("link", name="Paga ora").click()
    expect(page.locator("#ricevuta")).to_be_visible()
    ordine, = ordini(db, entrata)
    finto = paypal.di(ordine["id"])
    with nav.controllo("/paypal/return", "ritorno e avviso ripetuti", "stessa ricevuta, un solo piano e una sola fattura", "business"):
        page.goto(finto["ritorno"])
        expect(page.locator("#ricevuta")).to_be_visible()
        for atteso in ("processed", "duplicate"):
            assert paypal.avvisa(finto, evento=f"WH-PIANO-{ordine['id']}")[1]["status"] == atteso
        assert len(attivi(db, entrata)) == 1 and finto["tentativi"] == 1
        fatture(posta, ordine["id"])


@pytest.mark.parametrize("lento", [False, True])
def prova_doppio_clic(nav, db, paypal, entrata, lento):  # noqa: F811
    page = nav.page
    paypal.attesa = 1.5 if lento else 0
    with nav.controllo("/app/piani", PAGA_LINK, "doppio clic: si arriva a PayPal con un solo ordine", "business"):
        prepara(page)
        pulsante = page.get_by_role("button", name=PAGA_LINK, exact=True)
        if lento:
            due_clic_lenti(page, pulsante)
        else:
            pulsante.dblclick()
        su_paypal(page, "4,90")
        assert len(ordini(db, entrata)) == 1


def prova_indietro_da_paypal(nav, db, paypal, entrata):  # noqa: F811
    page = nav.page
    compra(page)
    with nav.controllo("/app/piani", PAGA_LINK, "tasto Indietro da PayPal: si può ripartire e si attiva un solo piano", "business"):
        page.go_back()
        page.locator("#riepilogo input[name=fiscal_confirmation]").check()
        page.get_by_role("button", name=PAGA_LINK, exact=True).click()
        su_paypal(page, "4,90")
        page.get_by_role("link", name="Paga ora").click()
        expect(page.locator("#ricevuta")).to_be_visible()
        assert len(attivi(db, entrata)) == 1


def prova_prova_gratuita(nav, db, entrata):
    page = nav.page
    page.goto("/app/piani")
    with nav.controllo("/app/piani", "Avvia 90 giorni gratis", "una prova di 90 giorni, senza ordini, e non si ripete", "business"):
        page.get_by_role("button", name="Avvia 90 giorni gratis", exact=True).click()
        expect(page.get_by_text(re.compile("Prova attiva fino al"))).to_be_visible()
        expect(page.get_by_role("button", name="Avvia 90 giorni gratis")).to_have_count(0)
        piano, = attivi(db, entrata)
        assert piano["sku"] == "trial" and (piano["ends_at"] - piano["starts_at"]).days == 90 and ordini(db, entrata) == []
