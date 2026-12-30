"""Giro 14, PEC: gruppi di compilazione automatica letti nel browser; registrazione, impostazioni e dati fattura salvano PEC ed email distinte.

La compilazione automatica vera, con un profilo salvato nel browser, qui non è provata.
"""
from __future__ import annotations

import re

import pytest
from aiuti_etichette import entra
from playwright.sync_api import expect
from prova_accesso import nuova
from prova_g12_accesso import nello_schermo

pytestmark = pytest.mark.area("g14_pec")
IMPOSTAZIONI = "/app/winery/settings"
FATTURA = "section-billing billing "


def gruppi(modulo, provincia="province", citta="city"):
    attesi = {"pec": "section-pec email", "billing_address": FATTURA + "address-line1", citta: FATTURA + "address-level2",
              "billing_cap": FATTURA + "postal-code", provincia: FATTURA + "address-level1"}
    for nome, valore in attesi.items():
        expect(modulo.locator(f"input[name={nome}]")).to_have_attribute("autocomplete", valore)


def scrivi(modulo, valori):
    for nome, valore in valori.items():
        modulo.locator(f"input[name={nome}]").fill(valore)


REGISTRAZIONI = {
    "cantina": ("/register-winery", "Crea account Cantina", "name", "city", "province", "wineries", "owner_user_id"),
    "studio": ("/register-studio", "Crea account Studio", "company_name", "billing_city", "billing_province", "studios", "user_id"),
}


@pytest.mark.parametrize("tipo", list(REGISTRAZIONI))
def prova_g14_registrazione_con_pec(nav, db, tipo):
    percorso, crea, nome, citta, provincia, tabella, chiave = REGISTRAZIONI[tipo]
    page, dati = nav.page, nuova()
    pec = dati["email"].replace("@", "@pec.")
    page.goto(percorso)
    modulo = page.locator(f'form[action="{percorso}"]')
    if tipo == "cantina":
        modulo.locator("details.register-fiscal > summary").click()
    expect(modulo.locator("input[name=email]")).to_have_attribute("autocomplete", "email")
    gruppi(modulo, provincia, citta)
    scrivi(modulo, {"email": dati["email"], "password": dati["parola"], "password_confirm": dati["parola"] + "x", nome: dati["nome"],
                    "vat": "12345678903", "sdi": "ABC1234", "pec": pec, "billing_address": "Via Vigna 1", citta: "Benevento",
                    "billing_cap": "82100", provincia: "BN"})
    if tipo == "studio":
        scrivi(modulo, {"contact_name": "Ada Prova", "contact_phone": "+39 333 0000000"})

    def invia_modulo():
        for casella in ("terms_accepted", "privacy_acknowledged"):
            modulo.locator(f"input[name={casella}]").check()
        modulo.get_by_role("button", name=crea, exact=True).click()

    with nav.controllo(percorso, crea, "password diverse: PEC, email e gruppi restano al loro posto", "visitatore"):
        invia_modulo()
        expect(page.locator("#password_confirm-error")).to_have_text("Le password non coincidono")
        expect(modulo.locator("input[name=email]")).to_have_value(dati["email"])
        expect(modulo.locator("input[name=pec]")).to_have_value(pec)
        gruppi(modulo, provincia, citta)
        nello_schermo(page)
    with nav.controllo(percorso, crea, "account creato: PEC ed email salvate distinte", "visitatore"):
        scrivi(modulo, {"password": dati["parola"], "password_confirm": dati["parola"]})
        invia_modulo()
        expect(page).to_have_url(re.compile(r"/login\?created=1"))
        righe = db.execute(f"""SELECT t.pec, t.billing_address, t.billing_cap FROM users u JOIN {tabella} t ON t.{chiave}=u.id
                               WHERE u.email=%s""", (dati["email"],)).fetchall()
        assert righe == [{"pec": pec, "billing_address": "Via Vigna 1", "billing_cap": "82100"}]


def prova_g14_impostazioni_cantina(nav, db, cantina):
    page, pec = nav.page, f"cantina-{cantina['codice']}@pec.example.test"
    entra(nav, cantina)
    page.goto(IMPOSTAZIONI)
    modulo = page.locator("#profilo-fiscale form")
    gruppi(modulo)
    expect(modulo.locator("input[name=name]")).to_have_attribute("autocomplete", FATTURA + "organization")
    scrivi(modulo, {"vat": "12345678901", "pec": pec, "billing_address": "Via Vigna 1", "city": "Benevento", "billing_cap": "82100",
                    "province": "BN"})
    salva = modulo.get_by_role("button", name="Salva profilo fiscale", exact=True)
    nav.ammetti("422")
    with nav.controllo(IMPOSTAZIONI, "Salva profilo fiscale", "partita IVA sbagliata: PEC e gruppi restano al loro posto"):
        salva.click()
        expect(page.get_by_text("La partita IVA non è valida: controlla le 11 cifre.")).to_be_visible()
        expect(modulo.locator("input[name=pec]")).to_have_value(pec)
        gruppi(modulo)
        nello_schermo(page)
    with nav.controllo("/app/winery/settings/fiscal", "Salva profilo fiscale", "PEC salvata, email di accesso invariata"):
        scrivi(modulo, {"vat": "12345678903"})
        salva.click()
        expect(page.get_by_text("Profilo fiscale aggiornato")).to_be_visible()
        assert db.execute("SELECT w.pec, u.email FROM wineries w JOIN users u ON u.id=w.owner_user_id WHERE w.id=%s",
                          (cantina["cantina_id"],)).fetchone() == {"pec": pec, "email": cantina["email"]}


def prova_g14_dati_per_la_fattura(nav, db, cantina):
    page, pagina, pec = nav.page, "/app/billing-profile", f"fattura-{cantina['codice']}@pec.example.test"
    entra(nav, cantina)
    page.goto(pagina)
    modulo = page.locator(f'form[action="{pagina}"]')
    attesi = {"name": "organization", "address": "address-line1", "postcode": "postal-code", "city": "address-level2", "province": "address-level1"}

    def controlla_gruppi():
        for nome, valore in attesi.items():
            expect(modulo.locator(f"input[name={nome}]")).to_have_attribute("autocomplete", FATTURA + valore)
        expect(modulo.locator("input[name=pec]")).to_have_attribute("autocomplete", "section-pec email")
        expect(modulo.locator("input[name=invoice_email]")).to_have_attribute("autocomplete", "email")
        nello_schermo(page)

    controlla_gruppi()
    salva = modulo.get_by_role("button", name="Salva dati fattura", exact=True)
    scrivi(modulo, {"name": cantina["nome"], "vat_number": "12345678900", "pec": pec, "invoice_email": cantina["email"],
                    "address": "Via Vigna 1", "postcode": "82100", "city": "Benevento", "province": "BN"})
    with nav.controllo(pagina, "Salva dati fattura", "partita IVA sbagliata: PEC, email e gruppi restano al loro posto"):
        salva.click()
        expect(page.get_by_role("alert").filter(has_text="Partita IVA non valida")).to_be_visible()
        expect(modulo.locator("input[name=pec]")).to_have_value(pec)
        controlla_gruppi()
    with nav.controllo(pagina, "Salva dati fattura", "PEC ed email per la copia salvate distinte"):
        scrivi(modulo, {"vat_number": "12345678903"})
        salva.click()
        expect(page.get_by_text("Dati fattura salvati")).to_be_visible()
        assert db.execute("SELECT pec, invoice_email, address FROM billing_profiles WHERE user_id=%s",
                          (cantina["id"],)).fetchone() == {"pec": pec, "invoice_email": cantina["email"], "address": "Via Vigna 1"}


def prova_g14_email_della_tipografia(nav, posta, cantina, vino_completo):
    page, email = nav.page, f"tipografia-{cantina['codice']}@example.test"
    entra(nav, cantina)
    page.goto(f"/app/wine/{vino_completo}/export")
    campo = page.get_by_label("Email destinatario")
    expect(campo).to_have_attribute("autocomplete", "off")
    with nav.controllo("/app/wine/…/export", "Invia alla tipografia", "campo senza suggerimenti: parte un solo messaggio all'indirizzo scritto"):
        campo.fill(email)
        page.get_by_role("button", name="Invia alla tipografia").click()
        expect(page.locator("[data-package-send-message]")).to_have_text("Pacchetti inviati correttamente")
        assert len(posta.attendi(email)) == 1 and posta.per(cantina["email"]) == []
