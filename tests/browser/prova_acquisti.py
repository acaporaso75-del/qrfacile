"""Area acquisti: pacchetti vino e servizi pagati su un PayPal finto e locale. Nessun addebito vero."""
from __future__ import annotations

import re

import pytest
from ambiente import crea_account
from area_g7_prezzi_testi import AZIENDA, PREVENTIVO
from finto_paypal import (
    ANNULLATO, IN_ATTESA, PARTITA_IVA, RIFIUTATO, accrediti, apri_a_paypal, chromium, dai_profilo_fiscale, due_clic_lenti, entra, fatture, ordini, paypal,  # noqa: F401
    regole_del_browser, saldo, su_paypal, testo_xml,
)
from playwright.sync_api import expect

pytestmark = pytest.mark.area("acquisti")
START = "Acquista ora · Start · 20 crediti Wine · Totale 29€"
START_PREZZI = "Acquista · Start · 20 crediti Wine · Totale 29€"
FATTO = "Pagamento completato, crediti caricati"
GIA_FATTO = "Pagamento già registrato"


@pytest.fixture
def compratrice(nav, db, cantina, paypal):  # noqa: F811
    """Cantina con il profilo fiscale completo, gia' entrata."""
    dai_profilo_fiscale(db, cantina)
    entra(nav, cantina)
    return cantina


def scheda(page, pulsante):
    """Il riquadro del pacchetto che contiene il pulsante."""
    return page.locator("form").filter(has=page.get_by_role("button", name=pulsante, exact=True))


def prepara(page, pulsante=START, via="/app/billing"):
    page.goto(via)
    scheda(page, pulsante).locator("input[name=fiscal_confirmation]").check()
    return page.get_by_role("button", name=pulsante, exact=True)


def fino_a_paypal(page, totale="29,00"):
    prepara(page).click()
    su_paypal(page, totale)


@pytest.mark.parametrize("pacchetto,pulsante,unita,totale,parti", [
    ("start", START, 20, "29,00", ("23.77", "5.23")),
    ("pro", "Acquista ora · Cantina · 60 crediti Wine · Totale 79€", 60, "79,00", ("64.75", "14.25")),
    ("plus", "Acquista ora · Business · 200 crediti Wine · Totale 199€", 200, "199,00", ("163.11", "35.89")),
])
def prova_acquisto_riuscito(nav, db, posta, paypal, compratrice, pacchetto, pulsante, unita, totale, parti):  # noqa: F811
    page = nav.page
    with nav.controllo("/app/billing", pulsante, "si apre PayPal con il totale giusto e un solo ordine in attesa"):
        prepara(page, pulsante).click()
        su_paypal(page, totale)
        ordine, = ordini(db, compratrice)
        assert (ordine["pack"], ordine["status"], ordine["payment_environment"]) == (pacchetto, "pending", "sandbox")
        importo = paypal.di(ordine["id"])["importo"]
        assert importo["value"] == totale.replace(",", ".") and importo["currency_code"] == "EUR"
        assert (importo["breakdown"]["item_total"]["value"], importo["breakdown"]["tax_total"]["value"]) == parti
        assert saldo(db, compratrice, "wine") == 3
    with nav.controllo("/app/billing", "ritorno da PayPal", "ordine pagato, crediti caricati una volta e saldo a schermo"):
        page.get_by_role("link", name="Paga ora").click()
        expect(page).to_have_url(re.compile("/app/billing"))
        expect(page.get_by_role("status").filter(has_text=FATTO)).to_be_visible()
        ordine, = ordini(db, compratrice)
        assert ordine["status"] == "paid" and [ordine["paypal_capture_id"]] == paypal.di(ordine["id"])["incassi"]
        assert accrediti(db, ordine["id"]) == [("wine", unita)] and saldo(db, compratrice, "wine") == 3 + unita
        expect(page.locator(".billingWine b")).to_have_text(str(3 + unita))
    with nav.controllo("/app/billing", "fattura richiesta", "l'ufficio riceve dati fiscali, totale e file da importare"):
        messaggio, = fatture(posta, ordine["id"])
        testo, xml = messaggio.get_body(("plain",)).get_content(), testo_xml(messaggio)
        assert compratrice["nome"] in testo and PARTITA_IVA in testo and f"€ {totale}" in testo
        assert f"<Total>{totale.replace(',', '.')}</Total>" in xml and f"<VatAmount>{parti[1]}</VatAmount>" in xml
        assert f"<CustomerVatCode>{PARTITA_IVA}</CustomerVatCode>" in xml


@pytest.mark.parametrize("numero,totale", [(0, "79,00"), (1, "149,00"), (2, "1200,00")])
def prova_servizio_assistito(nav, db, paypal, compratrice, numero, totale):  # noqa: F811
    page = nav.page
    page.goto("/app/billing")
    with nav.controllo("/app/billing", "Acquista ora", f"servizio da {totale} €: pagato, senza crediti"):
        pulsanti = page.get_by_role("button", name="Acquista ora", exact=True)
        expect(pulsanti).to_have_count(3)
        pulsanti.nth(numero).click()
        su_paypal(page, totale)
        page.get_by_role("link", name="Paga ora").click()
        expect(page).to_have_url(re.compile("/app/billing"))
        ordine, = ordini(db, compratrice)
        assert ordine["status"] == "paid" and f"{ordine['amount_cents'] / 100:.2f}".replace(".", ",") == totale
        assert accrediti(db, ordine["id"]) == [] and saldo(db, compratrice, "wine") == 3


def prova_servizio_assistito_messaggio(nav, db, paypal, compratrice):  # noqa: F811
    page = nav.page
    page.goto("/app/billing")
    with nav.controllo("/app/billing", "Acquista ora", "servizio senza crediti: nessuna promessa di crediti"):
        page.get_by_role("button", name="Acquista ora", exact=True).first.click()
        page.get_by_role("link", name="Paga ora").click()
        expect(page).to_have_url(re.compile("/app/billing"))
        page.wait_for_load_state()
        expect(page.get_by_text(FATTO)).to_have_count(0)
        assert ordini(db, compratrice)[0]["status"] == "paid"


def prova_servizio_assistito_fattura(nav, db, posta, paypal, compratrice):  # noqa: F811
    page = nav.page
    page.goto("/app/billing")
    with nav.controllo("/app/billing", "Acquista ora", "servizio senza crediti: dati per la fattura all'ufficio"):
        page.get_by_role("button", name="Acquista ora", exact=True).first.click()
        page.get_by_role("link", name="Paga ora").click()
        expect(page).to_have_url(re.compile("/app/billing"))
        fatture(posta, ordini(db, compratrice)[0]["id"])


def prova_acquisto_annullato(nav, db, posta, paypal, compratrice):  # noqa: F811
    page = nav.page
    with nav.controllo("/app/billing", START, "annullato su PayPal: ordine annullato, nessun credito e nessuna fattura"):
        fino_a_paypal(page)
        page.get_by_role("link", name="Annulla e torna").click()
        expect(page).to_have_url(re.compile(r"/app/billing\?msg="))
        expect(page.get_by_role("status").filter(has_text=ANNULLATO)).to_be_visible()
        ordine, = ordini(db, compratrice)
        assert ordine["status"] == "cancelled" and not paypal.di(ordine["id"])["incassi"]
        assert saldo(db, compratrice, "wine") == 3
        fatture(posta, ordine["id"], 0)
    with nav.controllo("/paypal/return", "ritorno dopo l'annullamento", "l'ordine annullato non si paga più"):
        nav.ammetti("409")
        finto = paypal.di(ordine["id"])
        assert page.goto(finto["ritorno"]).status == 409
        expect(page.get_by_text("Ordine non più pagabile")).to_be_visible()
        assert not finto["tentativi"] and saldo(db, compratrice, "wine") == 3


def prova_pagamento_rifiutato(nav, db, posta, paypal, compratrice):  # noqa: F811
    page = nav.page
    with nav.controllo("/app/billing", START, "carta rifiutata: errore a schermo, nessun credito e nessuna fattura"):
        fino_a_paypal(page)
        paypal.guasto = "rifiuta"
        page.get_by_role("link", name="Paga ora").click()
        expect(page.get_by_role("alert").filter(has_text=RIFIUTATO)).to_be_visible()
        ordine, = ordini(db, compratrice)
        assert ordine["status"] == "cancelled" and not ordine["paid_at"] and paypal.di(ordine["id"])["tentativi"] == 1
        assert saldo(db, compratrice, "wine") == 3
        fatture(posta, ordine["id"], 0)
    with nav.controllo("/paypal/return", "ritorno dopo il rifiuto", "stesso avviso e nessun altro tentativo di incasso"):
        page.goto(paypal.di(ordine["id"])["ritorno"])
        expect(page.get_by_role("alert").filter(has_text=RIFIUTATO)).to_be_visible()
        assert paypal.di(ordine["id"])["tentativi"] == 1
    with nav.controllo("/app/billing", START, "dopo il rifiuto si ricompra subito: un solo incasso e crediti una volta sola"):
        paypal.guasto = ""
        fino_a_paypal(page)
        page.get_by_role("link", name="Paga ora").click()
        expect(page.get_by_text(FATTO)).to_be_visible()
        primo, secondo = ordini(db, compratrice)
        assert (primo["status"], secondo["status"]) == ("cancelled", "paid")
        assert not paypal.di(primo["id"])["incassi"] and len(paypal.di(secondo["id"])["incassi"]) == 1
        assert accrediti(db, primo["id"]) == [] and saldo(db, compratrice, "wine") == 23
        fatture(posta, secondo["id"])


def prova_ritorno_ripetuto(nav, db, posta, paypal, compratrice):  # noqa: F811
    page = nav.page
    fino_a_paypal(page)
    page.get_by_role("link", name="Paga ora").click()
    expect(page.get_by_text(FATTO)).to_be_visible()
    ordine, = ordini(db, compratrice)
    finto = paypal.di(ordine["id"])
    with nav.controllo("/paypal/return", "ritorno ripetuto due volte", "avviso «già registrato», un solo incasso e crediti una volta sola"):
        for _ in range(2):
            page.goto(finto["ritorno"])
            expect(page.get_by_text(GIA_FATTO)).to_be_visible()
        assert finto["tentativi"] == 1 and accrediti(db, ordine["id"]) == [("wine", 20)]
        assert saldo(db, compratrice, "wine") == 23
        fatture(posta, ordine["id"])
        assert ordini(db, compratrice)[0]["invoice_handoff_attempts"] == 1


@pytest.mark.parametrize("lento", [False, True])
def prova_doppio_clic(nav, db, paypal, compratrice, lento):  # noqa: F811
    page = nav.page
    paypal.attesa = 1.5 if lento else 0
    with nav.controllo("/app/billing", START, "doppio clic: un solo ordine e un solo pagamento"):
        if lento:
            due_clic_lenti(page, prepara(page))
        else:
            prepara(page).dblclick()
        su_paypal(page, "29,00")
        ordine, = ordini(db, compratrice)
        page.get_by_role("link", name="Paga ora").click()
        expect(page.get_by_text(FATTO)).to_be_visible()
        assert len(ordini(db, compratrice)) == 1 and accrediti(db, ordine["id"]) == [("wine", 20)]


def prova_avviso_doppio(nav, db, posta, paypal, compratrice):  # noqa: F811
    page = nav.page
    fino_a_paypal(page)
    paypal.guasto = "risposta persa"
    page.get_by_role("link", name="Paga ora").click()
    expect(page.get_by_role("alert").filter(has_text=IN_ATTESA)).to_be_visible()
    ordine, = ordini(db, compratrice)
    finto = paypal.di(ordine["id"])
    with nav.controllo("/paypal/webhook", "avviso falso o con importo diverso", "nessun credito", "PayPal"):
        assert paypal.avvisa(finto, firma="firma-inventata")[0] == 400
        assert paypal.avvisa(finto, valore="1.00") == (200, {"ok": True, "status": "manual_review"})
        assert ordini(db, compratrice)[0]["status"] == "pending" and saldo(db, compratrice, "wine") == 3
    with nav.controllo("/paypal/webhook", "stesso avviso spedito due volte", "crediti e fattura una volta sola", "PayPal"):
        assert paypal.avvisa(finto, evento=f"WH-{ordine['id']}") == (200, {"ok": True, "status": "processed"})
        assert paypal.avvisa(finto, evento=f"WH-{ordine['id']}") == (200, {"ok": True, "status": "duplicate"})
        assert paypal.avvisa(finto) == (200, {"ok": True, "status": "processed"})
        assert accrediti(db, ordine["id"]) == [("wine", 20)] and saldo(db, compratrice, "wine") == 23
        fatture(posta, ordine["id"])
    with nav.controllo("/paypal/return", "ritorno dopo l'avviso", "«già registrato» e saldo invariato"):
        paypal.guasto = ""
        page.goto(finto["ritorno"])
        expect(page.get_by_text(GIA_FATTO)).to_be_visible()
        expect(page.locator(".billingWine b")).to_have_text("23")


def prova_risposta_persa_e_ritorno(nav, db, paypal, compratrice):  # noqa: F811
    page = nav.page
    fino_a_paypal(page)
    paypal.guasto = "risposta persa"
    page.get_by_role("link", name="Paga ora").click()
    expect(page.get_by_role("alert").filter(has_text=IN_ATTESA)).to_be_visible()
    ordine, = ordini(db, compratrice)
    with nav.controllo("/paypal/return", "ritorno riaperto dopo un errore", "si legge lo stato vero: un solo incasso e crediti caricati"):
        paypal.guasto = ""
        finto = paypal.di(ordine["id"])
        page.goto(finto["ritorno"])
        expect(page.get_by_text(FATTO)).to_be_visible()
        assert finto["tentativi"] == 1 and accrediti(db, ordine["id"]) == [("wine", 20)]


def prova_paypal_non_raggiungibile(nav, db, paypal, compratrice):  # noqa: F811
    page = nav.page
    with nav.controllo("/app/billing", START, "PayPal fermo: spiegazione, ordine annullato e nuovo tentativo possibile"):
        paypal.guasto = "crea"
        prepara(page).click()
        expect(page.get_by_role("alert").filter(has_text="PayPal non è temporaneamente raggiungibile")).to_be_visible()
        assert [o["status"] for o in ordini(db, compratrice)] == ["cancelled"]
        paypal.guasto = ""
        fino_a_paypal(page)
        assert [o["status"] for o in ordini(db, compratrice)] == ["cancelled", "pending"]


def prova_conferma_non_spuntata(nav, db, compratrice):
    page = nav.page
    page.goto("/app/billing")
    with nav.controllo("/app/billing", START, "senza la conferma fiscale non parte nulla"):
        page.get_by_role("button", name=START, exact=True).click()
        assert scheda(page, START).locator("input[name=fiscal_confirmation]").evaluate("e => e.validity.valueMissing")
        expect(page).to_have_url(re.compile("/app/billing$"))
        assert ordini(db, compratrice) == []


def prova_dati_fiscali_mancanti(nav, db, paypal, cantina):  # noqa: F811
    page = nav.page
    entra(nav, cantina)
    with nav.controllo("/app/billing", START, "senza dati fiscali: nessun ordine e si apre il profilo da completare"):
        prepara(page).click()
        expect(page).to_have_url(re.compile("/app/winery/settings.*#profilo-fiscale$"))
        expect(page.get_by_role("alert").filter(has_text="Completa il profilo fiscale prima dell'acquisto")).to_be_visible()
        assert ordini(db, cantina) == []
    campi = {"Partita IVA": "12345678900", "Codice SDI": "ABC1234", "Indirizzo di fatturazione": "Via delle Prove 1",
             "Città": "Benevento", "CAP": "82100", "Provincia": "BN"}
    modulo = page.locator("form.wineryFiscalForm")
    for nome, valore in campi.items():
        modulo.get_by_label(nome, exact=True).fill(valore)
    with nav.controllo("/app/winery/settings", "Salva profilo fiscale", "partita IVA sbagliata: spiegazione e nulla di salvato"):
        nav.ammetti("422")
        modulo.get_by_role("button", name="Salva profilo fiscale").click()
        expect(page.get_by_text("La partita IVA non è valida: controlla le 11 cifre.")).to_be_visible()
        assert not db.execute("SELECT vat FROM wineries WHERE id=%s", (cantina["cantina_id"],)).fetchone()["vat"]
    page.goto("/app/winery/settings")
    for nome, valore in (campi | {"Partita IVA": PARTITA_IVA}).items():
        modulo.get_by_label(nome, exact=True).fill(valore)
    with nav.controllo("/app/winery/settings", "Salva profilo fiscale", "dati salvati"):
        modulo.get_by_role("button", name="Salva profilo fiscale").click()
        expect(page.get_by_text("Profilo fiscale aggiornato")).to_be_visible()
        riga = db.execute("SELECT * FROM wineries WHERE id=%s", (cantina["cantina_id"],)).fetchone()
        assert (riga["vat"], riga["sdi"], riga["billing_cap"], riga["province"]) == (PARTITA_IVA, "ABC1234", "82100", "BN")
    with nav.controllo("/app/billing", START, "completati i dati, l'acquisto parte"):
        prepara(page).click()
        su_paypal(page, "29,00")
        assert ordini(db, cantina)[0]["commercial_snapshot"]["customer"]["vat"] == PARTITA_IVA


def prova_sessione_scaduta_prima_del_clic(nav, db, compratrice):
    page = nav.page
    pulsante = prepara(page)
    db.execute("DELETE FROM sessions WHERE user_id=%s", (compratrice["id"],))
    with nav.controllo("/app/billing", START, "sessione scaduta: si torna al login con l'avviso e senza ordini"):
        pulsante.click()
        expect(page).to_have_url(re.compile("/login"))
        expect(page.get_by_text("La sessione è scaduta. Accedi di nuovo.")).to_be_visible()
        assert ordini(db, compratrice) == []


def prova_sessione_scaduta_prima_del_clic_e_nuovo_accesso(nav, db, compratrice):
    page = nav.page
    pulsante = prepara(page)
    db.execute("DELETE FROM sessions WHERE user_id=%s", (compratrice["id"],))
    pulsante.click()
    expect(page).to_have_url(re.compile("/login"))
    with nav.controllo("/login", "Entra", "dopo il nuovo accesso si arriva a una pagina che esiste"):
        page.get_by_label("Email", exact=True).fill(compratrice["email"])
        page.get_by_label("Password", exact=True).fill(compratrice["parola"])
        page.get_by_role("button", name="Entra", exact=True).click()
        expect(page).to_have_url(re.compile("/app/"))


def prova_sessione_scaduta_su_paypal(nav, db, paypal, compratrice):  # noqa: F811
    page = nav.page
    fino_a_paypal(page)
    db.execute("DELETE FROM sessions WHERE user_id=%s", (compratrice["id"],))
    page.get_by_role("link", name="Paga ora").click()
    expect(page).to_have_url(re.compile("/login"))
    ordine, = ordini(db, compratrice)
    assert not paypal.di(ordine["id"])["tentativi"]
    with nav.controllo("/login", "Entra", "rientrando il pagamento si completa, una volta sola"):
        page.get_by_label("Email", exact=True).fill(compratrice["email"])
        page.get_by_label("Password", exact=True).fill(compratrice["parola"])
        page.get_by_role("button", name="Entra", exact=True).click()
        expect(page.get_by_text(FATTO)).to_be_visible()
        assert paypal.di(ordine["id"])["tentativi"] == 1 and accrediti(db, ordine["id"]) == [("wine", 20)]


def prova_ritorno_di_un_altro_account(nav, db, paypal, compratrice, nuovo_studio):  # noqa: F811
    fino_a_paypal(nav.page)
    ordine, = ordini(db, compratrice)
    with nav.controllo("/paypal/return", "ritorno aperto da un altro account", "ordine non trovato, nessun incasso", "studio"):
        nav.ammetti("404")
        studio = nuovo_studio()
        altra = nav.altro_accesso(studio)
        assert altra.goto(paypal.di(ordine["id"])["ritorno"]).status == 404
        assert not paypal.di(ordine["id"])["tentativi"] and ordini(db, compratrice)[0]["status"] == "pending"


def prova_indietro_da_paypal(nav, db, paypal, compratrice):  # noqa: F811
    page = nav.page
    fino_a_paypal(page)
    with nav.controllo("/app/billing", START, "tasto Indietro da PayPal: si può ripartire e si paga un solo ordine"):
        page.go_back()
        expect(page).to_have_url(re.compile("/app/billing$"))
        scheda(page, START).locator("input[name=fiscal_confirmation]").check()
        page.get_by_role("button", name=START, exact=True).click()
        su_paypal(page, "29,00")
        page.get_by_role("link", name="Paga ora").click()
        expect(page.get_by_text(FATTO)).to_be_visible()
        assert [o["status"] for o in ordini(db, compratrice)] == ["pending", "paid"]
        assert saldo(db, compratrice, "wine") == 23


@pytest.fixture(scope="session")
def chromium_con_memoria(chromium):  # noqa: F811
    """Come un browser normale: con Indietro la pagina torna com'era, senza essere ricaricata."""
    browser = chromium.browser_type.launch(channel="chromium", args=[*regole_del_browser(), "--enable-features=BackForwardCache"],
                                           ignore_default_args=["--disable-back-forward-cache"])
    yield browser
    browser.close()


def prova_indietro_con_la_pagina_in_memoria(nav, db, paypal, cantina, chromium_con_memoria):  # noqa: F811
    dai_profilo_fiscale(db, cantina)
    nav.browser = chromium_con_memoria
    page = nav.altro_accesso(cantina)
    apri_a_paypal(page.context)
    with nav.controllo("/pricing", START_PREZZI, "tasto Indietro da PayPal: il pulsante torna attivo e si può ripartire"):
        prepara(page, START_PREZZI, "/pricing").click()
        su_paypal(page, "29,00")
        page.evaluate("setTimeout(() => history.back(), 0)")
        expect(page).to_have_url(re.compile("/pricing$"))
        pulsante = page.get_by_role("button", name=START_PREZZI, exact=True)
        expect(pulsante).to_have_text("Acquista")
        expect(pulsante).to_be_enabled()
        expect(scheda(page, START_PREZZI).locator("[data-paypal-status]")).to_be_hidden()
        scheda(page, START_PREZZI).locator("input[name=fiscal_confirmation]").check()
        pulsante.click()
        su_paypal(page, "29,00")
        assert len(ordini(db, cantina)) == 2


def prova_visitatore_sceglie_un_pacchetto(nav, db, cantina, paypal):  # noqa: F811
    page = nav.page
    dai_profilo_fiscale(db, cantina)
    with nav.controllo("/pricing", START_PREZZI, "chi non è entrato accede e trova i pacchetti da acquistare", "visitatore"):
        page.goto("/pricing")
        scheda(page, START_PREZZI).locator("input[type=checkbox]").check()
        page.get_by_role("button", name=START_PREZZI, exact=True).click()
        expect(page).to_have_url(re.compile("/login"))
        page.get_by_label("Email", exact=True).fill(cantina["email"])
        page.get_by_label("Password", exact=True).fill(cantina["parola"])
        page.locator("form").get_by_role("button", name="Entra", exact=True).click()
        expect(page.get_by_role("button", name=START, exact=True)).to_be_visible()
        assert ordini(db, cantina) == []


def prova_acquisto_dai_prezzi(nav, db, paypal, compratrice):  # noqa: F811
    page = nav.page
    with nav.controllo("/pricing", START_PREZZI, "chi è già entrato paga e riceve i crediti"):
        prepara(page, START_PREZZI, "/pricing").click()
        su_paypal(page, "29,00")
        page.get_by_role("link", name="Paga ora").click()
        expect(page.get_by_text(FATTO)).to_be_visible()
        assert saldo(db, compratrice, "wine") == 23


def prova_permesso_mancante(nav, db, paypal, nuovo_studio):  # noqa: F811
    page, azienda = nav.page, crea_account(db, "business")
    entra(nav, azienda)
    with nav.controllo("/pricing", START_PREZZI, "l'azienda senza cantina non compra crediti vino e legge perché", "business"):
        page.goto("/pricing")
        expect(page.locator(".priceCard").filter(has_text=AZIENDA)).to_have_count(3)
        expect(page.get_by_role("button", name=START_PREZZI, exact=True)).to_have_count(0)
    with nav.controllo("/paypal/start", "invio diretto", "il pagamento rifiuta comunque l'azienda e dice perché", "business"):
        nav.ammetti("403")
        page.goto("/app/billing-profile")
        page.evaluate("""pack => { const modulo = document.createElement('form');
                                   modulo.method = 'post'; modulo.action = '/paypal/start';
                                   modulo.append(document.querySelector('input[name=csrf_token]').cloneNode());
                                   modulo.append(Object.assign(document.createElement('input'), {name: 'pack', value: pack}));
                                   document.body.append(modulo); modulo.submit(); }""", "start")
        expect(page.get_by_text("Acquisto non ancora disponibile per questo account")).to_be_visible()
        assert ordini(db, azienda) == []
    studio = nuovo_studio()
    altra = nav.altro_accesso(studio)
    with nav.controllo("/pricing", PREVENTIVO, "lo studio viene portato alla richiesta di preventivo", "studio"):
        altra.goto("/pricing")
        expect(altra.get_by_role("button", name=START_PREZZI, exact=True)).to_have_count(0)
        altra.get_by_role("link", name=PREVENTIVO, exact=True).first.click()
        expect(altra).to_have_url(re.compile("/support"))
        expect(altra.get_by_role("heading", name="Supporto e assistenza")).to_be_visible()
        assert ordini(db, studio) == []
