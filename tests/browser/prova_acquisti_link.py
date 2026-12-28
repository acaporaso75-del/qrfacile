"""Area acquisti_link: pacchetto QR Link, dati per la fattura e collegamenti di crediti e prezzi. PayPal finto."""
from __future__ import annotations

import re

import psycopg
import pytest
from ambiente import crea_account
from finto_paypal import (
    ANNULLATO, PARTITA_IVA, accrediti, chromium, dai_dati_fattura, dai_profilo_fiscale, entra, fatture, ordini, paypal,  # noqa: F401
    saldo, su_paypal, testo_xml,
)
from playwright.sync_api import expect
from strumenti import pulsante_uscita

pytestmark = pytest.mark.area("acquisti_link")
LINK = "Acquista ora · QR Link 10 · 10 crediti Link · Totale 29€"
FATTO = "Pagamento completato, crediti caricati"


@pytest.fixture(scope="session", autouse=True)
def vendite_link(dsn):
    """Modulo e vendite accesi come farebbe l'amministratore da /admin/modules."""
    with psycopg.connect(dsn, autocommit=True) as db:
        db.execute("UPDATE module_switches SET enabled=TRUE WHERE key IN ('link','link_sales_it')")


@pytest.fixture
def azienda(db):
    return crea_account(db, "business")


@pytest.mark.parametrize("ruolo", ["business", "cantina", "studio"])
def prova_acquisto_riuscito(nav, db, posta, paypal, ruolo, cantina, nuovo_studio, azienda):  # noqa: F811
    page, account = nav.page, {"business": azienda, "cantina": cantina}.get(ruolo) or nuovo_studio()
    if ruolo == "cantina":
        dai_profilo_fiscale(db, cantina)
    else:
        dai_dati_fattura(db, account)
    entra(nav, account)
    page.goto("/app/billing")
    with nav.controllo("/app/billing", LINK, "PayPal chiede 29 €, poi 10 crediti Link una volta sola", ruolo):
        page.get_by_role("button", name=LINK, exact=True).click()
        su_paypal(page, "29,00")
        page.get_by_role("link", name="Paga ora").click()
        expect(page.get_by_text(FATTO)).to_be_visible()
        ordine, = ordini(db, account)
        assert ordine["status"] == "paid" and accrediti(db, ordine["id"]) == [("generic", 10)]
        assert saldo(db, account, "generic") == 10
        expect(page.locator(".billingGeneric b")).to_have_text("10")
    with nav.controllo("/app/billing", "fattura richiesta", "dati fiscali e importi giusti all'ufficio", ruolo):
        messaggio, = fatture(posta, ordine["id"])
        xml = testo_xml(messaggio)
        assert f"<CustomerVatCode>{PARTITA_IVA}</CustomerVatCode>" in xml and "<Code>QRFACILE-LINK</Code>" in xml
        assert "<Total>29.00</Total>" in xml and "<VatAmount>5.23</VatAmount>" in xml


def prova_annullato_poi_doppio_clic(nav, db, paypal, azienda):  # noqa: F811
    page = nav.page
    dai_dati_fattura(db, azienda)
    entra(nav, azienda)
    page.goto("/app/billing")
    with nav.controllo("/app/billing", LINK, "annullato: nessun credito", "business"):
        page.get_by_role("button", name=LINK, exact=True).click()
        su_paypal(page, "29,00")
        page.get_by_role("link", name="Annulla e torna").click()
        expect(page).to_have_url(re.compile(r"/app/billing\?msg="))
        expect(page.get_by_role("status").filter(has_text=ANNULLATO)).to_be_visible()
        assert ordini(db, azienda)[0]["status"] == "cancelled" and saldo(db, azienda, "generic") == 0
    with nav.controllo("/app/billing", LINK, "doppio clic: un solo ordine; avviso ripetuto: crediti una volta sola", "business"):
        page.get_by_role("button", name=LINK, exact=True).dblclick()
        su_paypal(page, "29,00")
        page.get_by_role("link", name="Paga ora").click()
        expect(page.get_by_text(FATTO)).to_be_visible()
        _, ordine = ordini(db, azienda)
        for atteso in ("processed", "duplicate"):
            assert paypal.avvisa(paypal.di(ordine["id"]), evento=f"WH-LINK-{ordine['id']}")[1]["status"] == atteso
        assert accrediti(db, ordine["id"]) == [("generic", 10)] and saldo(db, azienda, "generic") == 10


def riempi(page, tipo="company", paese="IT", **campi):
    page.get_by_label("Chi riceve la fattura").select_option(tipo)
    page.get_by_label("Paese").select_option(paese)
    for nome, valore in campi.items():
        page.locator(f"#bp-{nome}").fill(valore)


def prova_dati_mancanti_poi_acquisto(nav, db, paypal, azienda):  # noqa: F811
    page = nav.page
    entra(nav, azienda)
    page.goto("/app/billing")
    with nav.controllo("/app/billing", LINK, "senza dati per la fattura: nessun ordine e si apre il modulo", "business"):
        page.get_by_role("button", name=LINK, exact=True).click()
        expect(page).to_have_url(re.compile("/app/billing-profile"))
        expect(page.get_by_role("alert").filter(has_text="Prima dell'acquisto completa i dati per la fattura.")).to_be_visible()
        assert ordini(db, azienda) == []
    with nav.controllo("/app/billing-profile", "Salva dati fattura", "dati salvati e ritorno ai pacchetti", "business"):
        riempi(page, name="Bar delle Prove", vat_number=f"IT {PARTITA_IVA}", sdi="abc1234", address="Via delle Prove 1",
               postcode="82100", city="Benevento", province="BN")
        page.get_by_role("button", name="Salva dati fattura").click()
        expect(page).to_have_url(re.compile("/app/billing$"))
        riga = db.execute("SELECT * FROM billing_profiles WHERE user_id=%s", (azienda["id"],)).fetchone()
        assert (riga["name"], riga["vat_number"], riga["sdi"]) == ("Bar delle Prove", PARTITA_IVA, "ABC1234")
    with nav.controllo("/app/billing", LINK, "completati i dati, l'acquisto parte", "business"):
        page.get_by_role("button", name=LINK, exact=True).click()
        su_paypal(page, "29,00")
        assert ordini(db, azienda)[0]["commercial_snapshot"]["customer"]["name"] == "Bar delle Prove"


@pytest.mark.parametrize("tipo,campi,errore", [
    ("company", {"name": ""}, "Indica il nome o la ragione sociale."),
    ("company", {"name": "Bar", "vat_number": "12345678900"}, "Partita IVA non valida"),
    ("company", {"name": "Bar", "vat_number": PARTITA_IVA}, "Indica il codice destinatario (SDI) oppure la PEC."),
    ("company", {"name": "Bar", "vat_number": PARTITA_IVA, "sdi": "AB1"}, "Il codice destinatario (SDI) ha 7 caratteri."),
    ("private", {"name": "Ada Prova", "fiscal_code": "ABC"}, "Codice fiscale non valido"),
    ("association", {"name": "Pro Prove", "fiscal_code": "123"}, "Codice fiscale dell'associazione non valido"),
])
def prova_dati_fattura_sbagliati(nav, db, azienda, tipo, campi, errore):
    page = nav.page
    entra(nav, azienda)
    page.goto("/app/billing-profile")
    with nav.controllo("/app/billing-profile", "Salva dati fattura", f"«{errore}» e nulla di salvato", "business"):
        riempi(page, tipo, **campi)
        page.get_by_role("button", name="Salva dati fattura").click()
        expect(page.get_by_role("alert").filter(has_text=errore)).to_be_visible()
        assert not db.execute("SELECT 1 FROM billing_profiles WHERE user_id=%s", (azienda["id"],)).fetchone()


def prova_dati_fattura_sbagliati_restano_scritti(nav, azienda):
    page = nav.page
    entra(nav, azienda)
    page.goto("/app/billing-profile")
    with nav.controllo("/app/billing-profile", "Salva dati fattura", "dopo un errore i dati già scritti restano nel modulo", "business"):
        riempi(page, name="Bar delle Prove", vat_number="12345678900", city="Benevento")
        page.get_by_role("button", name="Salva dati fattura").click()
        expect(page.get_by_role("alert").filter(has_text="Partita IVA non valida")).to_be_visible()
        expect(page.locator("#bp-name")).to_have_value("Bar delle Prove")


def prova_privato_ed_estero(nav, db, posta, paypal, azienda):  # noqa: F811
    page = nav.page
    entra(nav, azienda)
    page.goto("/app/billing-profile")
    with nav.controllo("/app/billing-profile", "Salva dati fattura", "cliente tedesco salvato", "business"):
        riempi(page, "private", "DE", name="Ada Beispiel")
        page.get_by_role("button", name="Salva dati fattura").click()
        expect(page.get_by_text("Dati fattura salvati")).to_be_visible()
        assert db.execute("SELECT country FROM billing_profiles WHERE user_id=%s", (azienda["id"],)).fetchone()["country"] == "DE"
    page.goto("/app/billing")
    with nav.controllo("/app/billing", LINK, "vendite all'estero spente: spiegazione e nessun ordine", "business"):
        page.get_by_role("button", name=LINK, exact=True).click()
        expect(page.get_by_role("alert").filter(has_text="Gli acquisti dall'estero non sono ancora attivi")).to_be_visible()
        assert ordini(db, azienda) == []
    page.goto("/app/billing-profile")
    with nav.controllo("/app/billing-profile", "Salva dati fattura", "privato italiano salvato", "business"):
        riempi(page, "private", "IT", name="Ada Prova", fiscal_code="rssmra80a01h501u")
        page.get_by_role("button", name="Salva dati fattura").click()
        expect(page.get_by_text("Dati fattura salvati")).to_be_visible()
        riga = db.execute("SELECT * FROM billing_profiles WHERE user_id=%s", (azienda["id"],)).fetchone()
        assert (riga["fiscal_code"], riga["sdi"], riga["vat_number"]) == ("RSSMRA80A01H501U", "0000000", None)
    page.goto("/app/billing")
    with nav.controllo("/app/billing", LINK, "il privato paga e la fattura porta il codice fiscale", "business"):
        page.get_by_role("button", name=LINK, exact=True).click()
        page.get_by_role("link", name="Paga ora").click()
        expect(page.get_by_text(FATTO)).to_be_visible()
        xml = testo_xml(fatture(posta, ordini(db, azienda)[0]["id"])[0])
        assert "<CustomerFiscalCode>RSSMRA80A01H501U</CustomerFiscalCode>" in xml


@pytest.mark.parametrize("ruolo,collegamento,arrivo,titolo", [
    ("cantina", "Menu", "/app/start", "Centro Moduli"),
    ("cantina", "Dashboard", "/app/dashboard", "Segui questi passi, uno alla volta"),
    ("cantina", "Prezzi pubblici", "/pricing", "Il QR del vino che paghi una volta"),
    ("cantina", "richiedi un preventivo", "/support", "Supporto e assistenza"),
    ("cantina", "condizioni di acquisto", "/terms", "Termini di servizio"),
    ("cantina", "richiedi preventivo", "/support", "Supporto e assistenza"),
    ("business", "I miei QR", "/app/link", "Prima di iniziare"),
    ("business", "Dati fattura", "/app/billing-profile", "Dati per la fattura"),
])
def prova_collegamenti_dei_crediti(nav, cantina, azienda, ruolo, collegamento, arrivo, titolo):
    page = nav.page
    entra(nav, cantina if ruolo == "cantina" else azienda)
    page.goto("/app/billing")
    with nav.controllo("/app/billing", collegamento, f"si apre {arrivo} con «{titolo}»", ruolo):
        if collegamento == "Menu" and nav.vista == "telefono-390":
            # Sul telefono «Menu» porta al menu della pagina, che contiene la voce.
            page.locator(".topbar").get_by_role("link", name="Menu", exact=True).click()
            expect(page).to_have_url(re.compile("#menu$"))
            page.locator("#menu .nav a[href='/app/start']").click()
        else:
            page.locator("main, .topbar").get_by_role("link", name=collegamento, exact=True).first.click()
        expect(page).to_have_url(re.compile(f"{arrivo}$"))
        expect(page.get_by_role("heading", name=titolo, exact=True).first).to_be_visible()


@pytest.mark.parametrize("ruolo", ["cantina", "business"])
def prova_uscita_dai_crediti(nav, db, cantina, azienda, ruolo):
    page, account = nav.page, cantina if ruolo == "cantina" else azienda
    entra(nav, account)
    page.goto("/app/billing")
    with nav.controllo("/app/billing", "Logout", "sessione chiusa e pagina non più raggiungibile", ruolo):
        pulsante_uscita(page, "Logout", ".topbar").click()
        expect(page).to_have_url(re.compile("/login"))
        assert db.execute("SELECT count(*) AS n FROM sessions WHERE user_id=%s", (account["id"],)).fetchone()["n"] == 0
        page.goto("/app/billing")
        expect(page).to_have_url(re.compile("/login"))


@pytest.mark.parametrize("collegamento,numero,arrivo,titolo", [
    ("richiedi un preventivo", 0, "/support", "QRFACILE · Supporto e assistenza"),
    ("richiedi preventivo", 0, "/support", "QRFACILE · Supporto e assistenza"),
    ("condizioni di acquisto", 0, "/terms", "QRFACILE · Termini di servizio"),
    ("Scopri di più", 0, "/register-winery", "QRFACILE · Registrazione Cantina"),
    ("Scopri di più", 1, "/register-winery", "QRFACILE · Registrazione Cantina"),
    ("Inizia gratis", 0, "/register-winery", "QRFACILE · Registrazione Cantina"),
    ("Crea un account QRFacile Link", 0, "/register-business", "QRFACILE · Registrazione aziende"),
])
def prova_collegamenti_dei_prezzi(nav, collegamento, numero, arrivo, titolo):
    page = nav.page
    page.goto("/pricing")
    with nav.controllo("/pricing", collegamento, f"si apre {arrivo}", "visitatore"):
        page.locator("main").get_by_role("link", name=collegamento, exact=True).nth(numero).click()
        expect(page).to_have_url(re.compile(f"{arrivo}$"))
        expect(page).to_have_title(titolo)
