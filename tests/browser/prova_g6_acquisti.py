"""Prezzi con le vendite Link spente, amministratore, piani per clienti esteri e vecchio pacchetto spento. Nessun «Paga» premuto.

La prova con le vendite spente viene prima: l'app rilegge l'interruttore ogni dieci secondi.
"""
from __future__ import annotations

import re

import pytest
from aiuti_etichette import collega
from ambiente import BASE
from finto_paypal import dai_dati_fattura, ordini
from passi_admin_studio import entra
from passi_comuni2 import persona
from playwright.sync_api import expect
from prova_g5_link_spento import AZIENDE, account_di, interruttore, tabelle  # noqa: F401 - fixture comprese
from sito import controlla_contenuto
from strumenti_moduli import larghezza_in_piu

pytestmark = pytest.mark.area("g6_acquisti")
NON_ANCORA = "QR Link 10 non è ancora in vendita"
REGISTRA = "Crea un account QRFacile Link"
ASSISTENZA = "scrivi all’assistenza"
PIANO_CHIESTO = "/support?subject=pass_menu"
VECCHIO = "Vecchio pacchetto non acquistabile online"
INVIA = """async campi => { const r = await fetch('/paypal/start', {method: 'POST', body: new URLSearchParams(campi)});
                            return [r.status, r.redirected]; }"""


@pytest.mark.parametrize("vendite", [False, True], ids=["spente", "accese"])
def prova_g6_prezzi_link(nav, interruttore, vendite):  # noqa: F811
    interruttore(True, vendite=vendite)
    page = nav.page
    page.goto("/pricing")
    riquadro = page.locator("section.card").filter(has_text="QR per link, PDF e mini-pagine")
    expect(riquadro).to_contain_text("QR Link 10: € 29 IVA inclusa")
    expect(riquadro.get_by_text(NON_ANCORA)).to_have_count(0 if vendite else 1)
    assert larghezza_in_piu(nav, page) == 0
    atteso = "vendite accese: nessun avviso" if vendite else "vendite spente: la pagina lo dice"
    with nav.controllo("/pricing", REGISTRA, f"{atteso}; ci si può registrare", "visitatore", AZIENDE):
        riquadro.get_by_role("link", name=REGISTRA, exact=True).click()
        expect(page).to_have_url(BASE + AZIENDE)
        expect(page.get_by_label("Nome dell'attività o tuo nome")).to_be_visible()


def prova_g6_admin_non_compra_link(nav, db, interruttore):  # noqa: F811
    interruttore(True)
    page = nav.page
    entra(nav, persona(db, "admin"))
    for pagina, zona in (("/app/billing", page.locator("main .billingPack").filter(has_text="QR Link 10")),
                         ("/app/piani?sku=link", page.locator("#riepilogo"))):
        with nav.controllo(pagina, "acquisto QR Link", "c'è il motivo, nessun pulsante e nessun rinvio inutile", "admin"):
            page.goto(pagina)
            expect(zona).to_contain_text("account amministratore")
            expect(zona.get_by_role("button")).to_have_count(0)
            expect(zona.locator('form, a[href="/app/link"]')).to_have_count(0)
            assert larghezza_in_piu(nav, page) == 0


@pytest.mark.parametrize("ruolo", ["cantina", "studio", "collaboratore", "business", "admin"])
def prova_g6_piani_per_clienti_esteri(nav, db, cantina, interruttore, ruolo):  # noqa: F811
    interruttore(True)
    page, account = nav.page, account_di(db, ruolo, cantina)
    dai_dati_fattura(db, account)
    db.execute("UPDATE billing_profiles SET country='FR', vat_number='FR12345678903' WHERE user_id=%s", (account["id"],))
    entra(nav, account)
    page.goto("/app/piani?sku=menu")
    riepilogo = page.locator("#riepilogo")
    expect(riepilogo).to_contain_text("solo da imprese con sede in Italia")
    expect(riepilogo.get_by_role("button")).to_have_count(0)
    assert larghezza_in_piu(nav, page) == 0
    with nav.controllo("/app/piani", ASSISTENZA, "impresa estera: si apre l'assistenza col piano scelto", ruolo, PIANO_CHIESTO):
        riepilogo.get_by_role("link", name=ASSISTENZA, exact=True).click()
        # Il piano nell'indirizzo distingue questo collegamento da quello, uguale nel testo, di prova_g6_vendite_chiuse.
        expect(page).to_have_url(BASE + PIANO_CHIESTO)
        controlla_contenuto(page, PIANO_CHIESTO)
    assert ordini(db, account) == []


@pytest.mark.parametrize("ruolo", ["studio", "collaboratore"])
def prova_g6_vecchio_pacchetto_spento(nav, db, cantina, ruolo):
    page, account = nav.page, persona(db, ruolo)
    collega(db, cantina, account)
    db.execute("UPDATE studio_clients SET recommended_pack='unlimited' WHERE studio_user_id=%s", (account["id"],))
    entra(nav, account)
    indirizzo = f"/studio/winery/{cantina['cantina_id']}"
    page.goto(indirizzo)
    pulsante = page.get_by_role("button", name=VECCHIO, exact=True)
    with nav.controllo("/studio/winery/…", VECCHIO, "davvero spento: con il mouse e da tastiera non parte nulla", ruolo):
        expect(pulsante).to_be_disabled()
        pulsante.click(force=True)
        pulsante.evaluate("e => e.focus()")
        page.keyboard.press("Enter")
        expect(page).to_have_url(BASE + indirizzo)
        assert not [r for r in nav.risposte if r["richiesta"] == "POST /paypal/start"]
    nav.ammetti("400")
    with nav.controllo("/studio/winery/…", VECCHIO, "stesso modulo inviato senza il pulsante: rifiutato, nessun ordine", ruolo):
        campi = page.locator("form", has=pulsante).evaluate("f => Object.fromEntries(new FormData(f))")
        assert campi["pack"] == "unlimited" and campi["csrf_token"]
        assert page.evaluate(INVIA, campi) == [400, False]
        assert ordini(db, account) == []


@pytest.mark.parametrize("ruolo, stato", [("cantina", 400), ("admin", 400), ("business", 403)])
def prova_g6_vecchio_pacchetto_mai_accettato(nav, db, cantina, ruolo, stato):
    """Questi ruoli non vedono il pulsante; il server rifiuta comunque l'invio."""
    page, account = nav.page, account_di(db, ruolo, cantina)
    entra(nav, account)
    page.goto("/app/billing")
    expect(page.get_by_role("button", name=re.compile("Vecchio pacchetto"))).to_have_count(0)
    page.goto("/app/piani")
    nav.ammetti(str(stato))
    with nav.controllo("/paypal/start", VECCHIO, "invio diretto rifiutato, nessun ordine", ruolo):
        gettone = page.locator("input[name=csrf_token]").first.input_value()
        assert page.evaluate(INVIA, {"csrf_token": gettone, "pack": "unlimited"}) == [stato, False]
        assert ordini(db, account) == []
