"""Pulsanti di pagamento con i testi della vendita reale e collegamenti dentro la firma email di SmartCard.

PayPal e' finto e locale. Nell'app avviata qui cambiano solo le scritte dei pulsanti, vedi avvio_g5_voci. Come in
prova_moduli2_vendite.py, il nome del database e' simulato.
"""
from __future__ import annotations

import re

import pytest
from ambiente import BASE, crea_account
from biglietti_comuni import DOMINIO, ELENCO, accedi, crea_biglietto, siti_finti
from finto_paypal import (  # noqa: F401 - fixture comprese
    ANNULLATO,
    accrediti,
    chromium,
    dai_dati_fattura,
    entra,
    ordini,
    paypal,
    saldo,
    su_paypal,
)
from moduli2_comuni import RUOLI
from playwright.sync_api import expect
from prova_moduli2_vendite import (  # noqa: F401 - tabelle_delle_vendite prepara il database
    PIANI,
    cliente,
    tabelle_delle_vendite,
    vendite,
)
from strumenti import scarica
from strumenti_moduli import accendi, larghezza_in_piu

pytestmark = pytest.mark.area("g5_voci")
LINK = "Ordine con obbligo di pagare · 29€ · QR Link 10 · 10 crediti Link"
FATTO = "Pagamento completato, crediti caricati"
FIRMA = "/app/business-cards/…/social/classico/firma.html"


@pytest.fixture(scope="session", autouse=True)
def vendite_link(dsn):
    """Modulo e vendite accesi come farebbe l'amministratore da /admin/modules."""
    accendi(dsn, "link", "link_sales_it")


def con_conferma(page, nome):
    """Il pulsante, dopo aver spuntato la conferma del suo modulo."""
    pulsante = page.get_by_role("button", name=nome, exact=True)
    page.locator("form", has=pulsante).get_by_role("checkbox").check()
    return pulsante


# ------------------------------------------------------------------ SmartCard


@pytest.mark.parametrize("ruolo, sku", [("cantina", "social1"), ("studio", "social5"), ("business", "social10")])
def prova_g5_smartcard_con_la_scritta_della_vendita(nav, db, paypal, ruolo, sku):  # noqa: F811
    page, (nome, prezzo, posti) = nav.page, PIANI[sku]
    account = cliente(nav, db, ruolo)
    expect(page.get_by_role("button", name=re.compile("Sandbox"))).to_have_count(0)
    assert larghezza_in_piu(nav, page) == 0
    paga = f"{nome} · Paga {prezzo} € IVA inclusa con PayPal"
    with nav.controllo(ELENCO, paga, f"PayPal chiede {prezzo} €, poi il piano è attivo per 12 mesi", ruolo):
        con_conferma(page, paga).click()
        su_paypal(page, prezzo)
        page.get_by_role("link", name="Paga ora").click()
        expect(page).to_have_url(f"{BASE}{ELENCO}#smartcard")
        ordine, = ordini(db, account)
        venduto, = vendite(db, account)
        assert (ordine["status"], ordine["pack"]) == ("paid", f"pass_{sku}")
        assert (venduto["order_id"], venduto["seats"]) == (ordine["id"], posti)
        assert len(paypal.di(ordine["id"])["incassi"]) == 1
        expect(page.locator("#smartcard")).to_contain_text(f"Ordine {ordine['id']} · 1/{posti} biglietti")


# ------------------------------------------------------------------ QR Link


@pytest.mark.parametrize("ruolo", ["cantina", "studio", "business"])
def prova_g5_ordine_con_obbligo_di_pagare(nav, db, paypal, ruolo):  # noqa: F811
    page = nav.page
    account = crea_account(db, RUOLI[ruolo])
    dai_dati_fattura(db, account)
    entra(nav, account)
    page.goto("/app/billing")
    pulsante = page.get_by_role("button", name=LINK, exact=True)
    expect(pulsante).to_have_text("Ordine con obbligo di pagare · 29€")
    assert larghezza_in_piu(nav, page) == 0
    with nav.controllo("/app/billing", "conferma mancante", "senza la conferma il browser la chiede e non parte nulla", ruolo):
        pulsante.click()
        assert page.locator("form", has=pulsante).get_by_role("checkbox").evaluate("e => e.validity.valueMissing")
        assert ordini(db, account) == []
    with nav.controllo("/app/billing", LINK, "PayPal chiede 29 €, poi 10 crediti Link una volta sola", ruolo):
        con_conferma(page, LINK).click()
        su_paypal(page, "29,00")
        page.get_by_role("link", name="Paga ora").click()
        expect(page.get_by_text(FATTO)).to_be_visible()
        ordine, = ordini(db, account)
        assert (ordine["status"], ordine["pack"], ordine["amount_cents"]) == ("paid", "generic_10", 2900)
        assert accrediti(db, ordine["id"]) == [("generic", 10)] and saldo(db, account, "generic") == 10


def prova_g5_ordine_annullato(nav, db, paypal):  # noqa: F811
    page = nav.page
    account = crea_account(db, "business")
    dai_dati_fattura(db, account)
    entra(nav, account)
    page.goto("/app/billing")
    with nav.controllo("/app/billing", LINK, "annullato su PayPal: nessun credito e il pulsante torna disponibile", "business"):
        con_conferma(page, LINK).click()
        su_paypal(page, "29,00")
        page.get_by_role("link", name="Annulla e torna").click()
        expect(page.get_by_role("status").filter(has_text=ANNULLATO)).to_be_visible()
        assert [o["status"] for o in ordini(db, account)] == ["cancelled"] and saldo(db, account, "generic") == 0
        expect(page.get_by_role("button", name=LINK, exact=True)).to_be_enabled()


# ------------------------------------------------------------------ firma email


def mostra_in_pagina(route):
    """Il file della firma e' quello dell'app, senza modifiche: si toglie solo l'ordine di scaricarlo."""
    risposta = route.fetch()
    assert risposta.headers["content-disposition"].startswith("attachment;")
    route.fulfill(response=risposta, headers={k: v for k, v in risposta.headers.items() if k != "content-disposition"})


def prova_g5_collegamenti_della_firma(nav, db, cantina):
    page = nav.page
    slug = crea_biglietto(db, cantina)
    db.execute("INSERT INTO smartcard_trials (owner_id) VALUES (%s)", (cantina["id"],))
    accedi(nav, cantina)
    page.goto(f"{ELENCO}/{slug}/social")
    firma, pubblico = page.get_by_role("link", name="Firma HTML", exact=True), f"{DOMINIO}/c/{slug}"
    indirizzo = firma.get_attribute("href")
    assert indirizzo.startswith(f"{ELENCO}/{slug}/social/classico/firma.html?v=")
    _, scaricata = scarica(page, firma)
    siti_finti(page)
    page.route(re.compile(re.escape(indirizzo) + "$"), mostra_in_pagina)

    def apri_firma():
        risposta = page.goto(indirizzo)
        assert risposta.body() == scaricata, "la firma aperta non e' quella scaricata"
        assert page.locator("img").evaluate("e => e.decode().then(() => e.naturalWidth)") == 960

    apri_firma()
    with nav.controllo(FIRMA, "immagine della firma", f"apre {pubblico} con il biglietto pubblicato"):
        page.locator("a:has(img)").click()
        expect(page).to_have_url(pubblico)
        expect(page.get_by_role("heading", level=1)).to_have_text("Ada Prova")
    apri_firma()
    with nav.controllo(FIRMA, f"Salva il contatto · {pubblico}", f"apre {pubblico} con il biglietto pubblicato"):
        page.get_by_role("link", name=f"Salva il contatto · {pubblico}", exact=True).click()
        expect(page).to_have_url(pubblico)
        expect(page.get_by_role("heading", level=1)).to_have_text("Ada Prova")
