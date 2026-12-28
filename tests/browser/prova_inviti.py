"""Area inviti: rifiuto, registrazione, reinvio, revoca dell'accesso, profilo fiscale e dati per la fattura."""
from __future__ import annotations

import re

import pytest
from aiuti_etichette import MENU, Errori, collega, collegamento_a, entra, testo_pagina
from playwright.sync_api import expect
from prova_ruoli import collegamento, invito_diretto, link_invito

pytestmark = pytest.mark.area("inviti")
CENTRO = "Inviti inviati e ricevuti"


def stato_invito(db, numero):
    return db.execute("SELECT status FROM invites WHERE id=%s", (numero,)).fetchone()["status"]


def prova_studio_rifiuta(nav, dsn, db, cantina, nuovo_studio):
    page, studio = nav.page, nuovo_studio()
    numero, link = invito_diretto(dsn, cantina, studio, {"can_view": True, "can_edit": True})
    entra(nav, studio)
    page.goto(link)
    expect(testo_pagina(page)).to_contain_text(cantina["nome"])
    with nav.controllo("/app/invite/…/accept/…", "Rifiuta", "invito rifiutato, nessun collegamento e conferma a schermo", "studio"):
        page.get_by_role("button", name="Rifiuta", exact=True).click()
        expect(page).to_have_url(re.compile("/app/invitations"))
        expect(page.get_by_text("Invito rifiutato")).to_be_visible()
        assert stato_invito(db, numero) == "rejected" and collegamento(db, cantina, studio) is None
    with nav.controllo("/app/invite/…/accept/…", "collegamento già rifiutato", "non si può più accettare", "studio"):
        page.goto(link)
        expect(testo_pagina(page)).to_contain_text("Invito rifiutato")
        expect(page.get_by_role("button", name="Accetta invito")).to_have_count(0)


def prova_studio_riapre_e_accetta(nav, dsn, db, cantina, nuovo_studio):
    page, studio = nav.page, nuovo_studio()
    numero, link = invito_diretto(dsn, cantina, studio, {"can_view": True})
    entra(nav, studio)
    page.goto(link)
    expect(page.get_by_role("button", name="Accetta invito")).to_be_visible()
    page.goto("/app/invitations")
    with nav.controllo("/app/invitations", "Apri", "si riapre l'invito già aperto dal collegamento ricevuto", "studio"):
        collegamento_a(page, "Apri", "/app/invite/resume").click()
        expect(page).to_have_url(re.compile("/app/invite/resume$"))
        expect(testo_pagina(page)).to_contain_text(cantina["nome"])
    with nav.controllo("/app/invite/resume", "Accetta invito", "collegato in sola vista", "studio"):
        page.get_by_role("button", name="Accetta invito").click()
        expect(page.get_by_text("Invito accettato correttamente")).to_be_visible()
        riga = collegamento(db, cantina, studio)
        assert (riga["can_view"], riga["can_edit"], stato_invito(db, numero)) == (True, False, "accepted")


@pytest.mark.parametrize("tipo", ["studio", "winery"])
def prova_visitatore_si_registra(nav, dsn, cantina, nuovo_studio, tipo):
    from qrfacile_app.services.invitations import create_invitation

    page, studio = nav.page, nuovo_studio()
    if tipo == "studio":
        _, link = invito_diretto(dsn, cantina, studio, {"can_view": True})
    else:
        invito_diretto(dsn, cantina, studio, {"can_view": True})  # imposta DATABASE_URL per la chiamata qui sotto
        invito = create_invitation(invite_type="winery", inviter={"id": studio["id"], "role": "studio"},
                                   recipient_email=f"nuova-{studio['codice']}@example.test",
                                   winery_id=None, permissions={"can_view": True})
        link = f"/app/invite/winery/accept/{invito['raw_token']}"
    destinazione, titolo = ("/register-studio", "Registrazione Studio") if tipo == "studio" else ("/register-winery", "Registrazione Cantina")
    page.goto(link)
    with nav.controllo("/app/invite/…/accept/…", "Registrati per accettare", f"si apre {destinazione} e dopo si torna all'invito", "visitatore"):
        collegamento_a(page, "Registrati per accettare", f"{destinazione}?next=/app/invite/resume").click()
        expect(page).to_have_url(re.compile(re.escape(destinazione) + r"\?next="))
        expect(page.get_by_role("heading", name=titolo)).to_be_visible()
        expect(page.locator("input[name=next]").first).to_have_value("/app/invite/resume")


def prova_cantina_revoca_l_accesso(nav, dsn, db, cantina, nuovo_studio):
    page, studio = nav.page, nuovo_studio()
    numero, link = invito_diretto(dsn, cantina, studio, {"can_view": True, "can_edit": True})
    ospite = nav.altro_accesso(studio)
    ospite.goto(link)
    ospite.get_by_role("button", name="Accetta invito").click()
    expect(ospite.get_by_text("Invito accettato correttamente")).to_be_visible()
    assert collegamento(db, cantina, studio)
    entra(nav, cantina)
    page.goto("/app/invitations")
    vecchia = nav.contesto.new_page()
    vecchia.goto("/app/invitations")
    with nav.controllo("/app/invitations", "Revoca accesso", "collegamento tolto e pulsante sparito"):
        page.get_by_role("button", name="Revoca accesso").click()
        expect(page.get_by_text("Accesso revocato", exact=False).first).to_be_visible()
        expect(page.get_by_role("button", name="Revoca accesso")).to_have_count(0)
        assert collegamento(db, cantina, studio) is None
        ospite.goto("/studio")
        expect(ospite.get_by_text("Nessuna cantina collegata.")).to_be_visible()
    nav.ammetti("409")
    vecchia.get_by_role("button", name="Revoca accesso").click()
    with nav.controllo("/app/invitations/…/access/revoke", "Centro inviti", "da una scheda vecchia: niente da revocare, spiegato, e si torna all'elenco"):
        expect(testo_pagina(vecchia)).to_contain_text("Nessun accesso revocato")
        collegamento_a(vecchia, "Centro inviti", "/app/invitations").click()
        expect(vecchia).to_have_url(re.compile("/app/invitations$"))
        expect(testo_pagina(vecchia)).to_contain_text(CENTRO)
    assert stato_invito(db, numero) == "accepted"


def prova_ritorno_al_centro_inviti(nav, dsn, cantina, nuovo_studio):
    page = nav.page
    invito_diretto(dsn, cantina, nuovo_studio(), {"can_view": True})
    entra(nav, cantina)
    page.goto("/app/invitations")
    vecchia = nav.contesto.new_page()
    vecchia.goto("/app/invitations")
    page.get_by_role("button", name="Reinvia").click()
    with nav.controllo("/app/invitations/…/resend", "Centro inviti", "dal nuovo collegamento si torna all'elenco"):
        expect(page.locator("main .h1")).to_have_text("Nuovo link di invito")
        collegamento_a(page, "Centro inviti", "/app/invitations").click()
        expect(page).to_have_url(re.compile("/app/invitations$"))
        expect(testo_pagina(page)).to_contain_text(CENTRO)
    nav.ammetti("409")
    vecchia.get_by_role("button", name="Reinvia").click()
    with nav.controllo("/app/invitations/…/resend", "Centro inviti", "anche quando il reinvio è rifiutato perché già fatto"):
        expect(testo_pagina(vecchia)).to_contain_text("Invito non reinviato")
        collegamento_a(vecchia, "Centro inviti", "/app/invitations").click()
        expect(testo_pagina(vecchia)).to_contain_text(CENTRO)


def prova_altro_invito_dalle_impostazioni(nav, db, posta, cantina, nuovo_studio):
    page, primo, secondo = nav.page, nuovo_studio(), nuovo_studio()
    collega(db, cantina, primo)
    entra(nav, cantina)
    page.goto("/app/winery/settings")
    with nav.controllo("/app/winery/settings", "Gestisci studio collegato", "scorre fino allo studio collegato"):
        collegamento_a(page, "Gestisci studio collegato", "#studios-collegati").click()
        expect(page).to_have_url(re.compile("#studios-collegati$"))
        expect(page.locator("#studios-collegati")).to_be_in_viewport()
    pulsante = page.get_by_role("button", name="Invia altro invito")
    with nav.controllo("/app/winery/settings", "Invia altro invito", "indirizzo sbagliato: il browser ferma l'invio"):
        page.get_by_label("Email studio", exact=True).fill("non-un-indirizzo")
        pulsante.click()
        assert page.get_by_label("Email studio", exact=True).evaluate("e => e.validity.typeMismatch")
        assert db.execute("SELECT count(*) AS n FROM invites WHERE inviter_user_id=%s", (cantina["id"],)).fetchone()["n"] == 0
    with nav.controllo("/app/winery/settings", "Invia altro invito", "email al secondo studio; anche con un doppio clic vale un solo invito"):
        page.get_by_label("Email studio", exact=True).fill(secondo["email"])
        pulsante.dblclick()
        expect(page.get_by_text("Invito inviato allo studio")).to_be_visible()
        attivi = db.execute("SELECT count(*) AS n FROM invites WHERE invitee_email=%s AND status='pending'", (secondo["email"],)).fetchone()["n"]
        assert attivi == 1
        ospite = nav.altro_accesso(secondo)
        ospite.goto(link_invito(posta.attendi(secondo["email"])[-1].get_content(), "studio"))
        expect(ospite.get_by_role("button", name="Accetta invito")).to_be_visible()


def prova_invito_con_email_non_partita(nav, db, cantina):
    page, email = nav.page, f"rifiutato-{cantina['codice']}@example.test"
    entra(nav, cantina)
    page.goto("/app/winery/settings")
    with nav.controllo("/app/winery/settings", "Invita studio", "l'email non parte: errore chiaro, invito conservato da reinviare"):
        page.get_by_label("Email studio", exact=True).fill(email)
        page.get_by_role("button", name="Invita studio", exact=True).click()
        expect(page.get_by_role("alert")).to_contain_text("l'email non è partita")
        expect(page.locator(".note-ok")).to_have_count(0)
        expect(page.get_by_role("button", name="Reinvia", exact=True)).to_have_count(1)
        assert db.execute("SELECT status FROM invites WHERE invitee_email=%s", (email,)).fetchone()["status"] == "pending"


def prova_vai_al_modulo_di_invito(nav, cantina):
    page = nav.page
    entra(nav, cantina)
    page.goto("/app/winery/settings")
    with nav.controllo("/app/winery/settings", "Invita studio", "scorre fino al modulo di invito"):
        collegamento_a(page, "Invita studio", "#invite-studio").click()
        expect(page).to_have_url(re.compile("#invite-studio$"))
        expect(page.get_by_label("Email studio", exact=True)).to_be_in_viewport()


FISCALE = {"Ragione sociale": "Cantina di Prova srl", "Partita IVA": "12345678903", "Codice SDI": "ABC1234", "PEC": "pec@example.test",
           "Indirizzo di fatturazione": "Via Vigna 1", "Città": "Benevento", "CAP": "82100", "Provincia": "BN"}


def prova_profilo_fiscale(nav, db, cantina):
    page = nav.page
    entra(nav, cantina)
    page.goto("/app/winery/settings")
    modulo = page.locator("#profilo-fiscale")

    def compila(**cambi):
        for nome, valore in {**FISCALE, **cambi}.items():
            modulo.get_by_label(nome, exact=True).fill(valore)
        modulo.get_by_role("button", name="Salva profilo fiscale").click()

    def salvato():
        return db.execute("SELECT name, vat, sdi, pec, billing_address, city, billing_cap, province, billing_country FROM wineries WHERE id=%s",
                          (cantina["cantina_id"],)).fetchone()

    with nav.controllo("/app/winery/settings", "Salva profilo fiscale", "campi vuoti: il browser ferma l'invio"):
        modulo.get_by_role("button", name="Salva profilo fiscale").click()
        assert modulo.get_by_label("Partita IVA").evaluate("e => e.validity.valueMissing")
    with nav.controllo("/app/winery/settings", "Salva profilo fiscale", "Partita IVA sbagliata: spiega l'errore e non salva"):
        nav.ammetti("422")
        compila(**{"Partita IVA": "12345678901"})
        expect(page.get_by_text("La partita IVA non è valida: controlla le 11 cifre.")).to_be_visible()
        expect(modulo.get_by_label("Partita IVA", exact=True)).to_have_value("12345678901")
        assert salvato()["vat"] is None
    page.goto("/app/winery/settings")
    with nav.controllo("/app/winery/settings", "Salva profilo fiscale", "dati salvati, confermati e riproposti"):
        compila()
        expect(page.get_by_text("Profilo fiscale aggiornato")).to_be_visible()
        assert tuple(salvato().values()) == (*FISCALE.values(), "IT")
        expect(modulo.get_by_label("Partita IVA")).to_have_value("12345678903")


FATTURA = {"name": "Cantina di Prova srl", "vat_number": "12345678903", "address": "Via Vigna 1", "postcode": "82100", "city": "Benevento",
           "province": "BN", "sdi": "ABC1234", "invoice_email": "fatture@example.test"}


def prova_dati_per_la_fattura(nav, db, cantina):
    page = nav.page
    entra(nav, cantina)
    page.goto("/app/billing-profile")

    def compila(**cambi):
        page.get_by_label("Chi riceve la fattura").select_option("company")
        for nome, valore in {**FATTURA, **cambi}.items():
            page.locator(f"#bp-{nome}").fill(valore)
        page.get_by_role("button", name="Salva dati fattura").click()

    def salvato():
        return db.execute("SELECT * FROM billing_profiles WHERE user_id=%s", (cantina["id"],)).fetchone()

    with Errori() as errori:
        for cambio, messaggio in (
            ({"name": ""}, "Indica il nome o la ragione sociale."), ({"vat_number": "123"}, "Partita IVA non valida"),
            ({"sdi": ""}, "Indica il codice destinatario (SDI) oppure la PEC."), ({"sdi": "12"}, "Il codice destinatario (SDI) ha 7 caratteri."),
        ):
            with errori.voce(messaggio), nav.controllo("/app/billing-profile", "Salva dati fattura", f"{messaggio} Niente salvato"):
                compila(**cambio)
                expect(page.get_by_role("alert")).to_contain_text(messaggio)
                assert salvato() is None
    with nav.controllo("/app/billing-profile", "Salva dati fattura", "dati salvati, confermati e riproposti"):
        compila()
        expect(page.get_by_text("Dati fattura salvati")).to_be_visible()
        riga = salvato()
        assert {k: riga[k] for k in FATTURA} == FATTURA and (riga["customer_type"], riga["country"]) == ("company", "IT")
        expect(page.locator("#bp-vat_number")).to_have_value("12345678903")
    with nav.controllo("/app/billing-profile", "Salva dati fattura", "arrivando da un'altra pagina, dopo il salvataggio si torna lì"):
        page.goto("/app/billing-profile?next=/app/start")
        compila(city="Avellino")
        expect(page).to_have_url(re.compile("/app/start$"))
        expect(testo_pagina(page)).to_contain_text(MENU)
        assert salvato()["city"] == "Avellino"
