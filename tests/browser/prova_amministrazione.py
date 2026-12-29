"""Area amministrazione: tutti i pulsanti che inviano dati, con doppio invio, sessione scaduta e permessi."""
from __future__ import annotations

import os
import re
import time
import xml.etree.ElementTree as ET

import psycopg
import pytest
from ambiente import SITO_FINTO, VINO, crea_account
from area_amministrazione import FATTURE
from passi_admin_studio import COMMISSIONI, due_clic, entra, scade_la_sessione
from playwright.sync_api import expect
from psycopg.types.json import Jsonb
from strumenti import scarica, vino

pytestmark = pytest.mark.area("amministrazione")


@pytest.fixture(scope="session", autouse=True)
def commissioni(dsn):
    with psycopg.connect(dsn, autocommit=True) as db:
        db.execute(COMMISSIONI)


@pytest.fixture
def admin(db):
    return crea_account(db, "admin")


@pytest.fixture
def segnalazione(db):
    azienda = crea_account(db, "business")
    slug = f"SEGN{azienda['id']:05d}"
    qr = db.execute(
        """INSERT INTO qr_items (owner_user_id, qr_type, module, status, slug, title, public_path, payload, created_at, updated_at)
           VALUES (%s,'external','link','attiva',%s,'Listino',%s,%s,1,1) RETURNING id""",
        (azienda["id"], slug, f"/d/{slug}", Jsonb({"type": "link", "url": f"{SITO_FINTO}/x", "content": {"link": {"url": f"{SITO_FINTO}/x"}}})),
    ).fetchone()["id"]
    numero = db.execute("INSERT INTO abuse_reports (qr_item_id, reason, details) VALUES (%s,'other','da guardare') RETURNING id", (qr,)).fetchone()["id"]
    return {"id": numero, "qr": qr, "slug": slug}


def prova_segnalazione_gestita_senza_sospendere(nav, db, admin, segnalazione):
    page = nav.page
    entra(nav, admin)
    page.goto("/admin/abuse-reports")
    scheda = page.locator("article", has_text=segnalazione["slug"])
    with nav.controllo("/admin/abuse-reports", segnalazione["slug"], "apre in un'altra scheda il contenuto segnalato", "admin"):
        with page.context.expect_page() as attesa:
            scheda.get_by_role("link", name=segnalazione["slug"]).click()
        expect(attesa.value.get_by_role("heading", level=1)).to_have_text("Listino /x")
        attesa.value.close()
    vecchia = page.context.new_page()
    vecchia.goto("/admin/abuse-reports")
    with nav.controllo("/admin/abuse-reports", "Segna come gestita", "segnalazione chiusa da questo amministratore, QR ancora attivo", "admin"):
        scheda.get_by_role("button", name="Segna come gestita").click()
        page.wait_for_url(re.compile("msg="))
        expect(scheda).to_have_count(0)
        riga = db.execute("SELECT * FROM abuse_reports WHERE id=%s", (segnalazione["id"],)).fetchone()
        assert riga["handled_at"] and riga["handled_by"] == admin["id"]
        assert db.execute("SELECT status FROM qr_items WHERE id=%s", (segnalazione["qr"],)).fetchone()["status"] == "attiva"
    with nav.controllo("/admin/abuse-reports", "Segna come gestita", "da una pagina vecchia dice che è già gestita", "admin"):
        nav.ammetti("404")
        vecchia.locator("article", has_text=segnalazione["slug"]).get_by_role("button", name="Segna come gestita").click()
        expect(vecchia.get_by_text("già gestita")).to_be_visible()


@pytest.fixture
def output_ai(db):
    def crea(rischio="limited"):
        caso = f"prova-{time.time_ns()}"
        numero = db.execute(
            """INSERT INTO ai_usage_log (use_case, provider, model, input_sha256, output_sha256, risk_classification)
               VALUES (%s,'finto','modello-finto','a','b',%s) RETURNING id""", (caso, rischio)).fetchone()["id"]
        return numero, caso
    return crea


@pytest.mark.parametrize("pulsante, esito", [("Approva", "approved"), ("Rifiuta", "rejected")])
def prova_revisione_di_un_output_ai(nav, db, admin, output_ai, pulsante, esito):
    page, pagina = nav.page, "/admin/compliance/ai-review"
    numero, caso = output_ai()
    _, vietato = output_ai("prohibited")
    entra(nav, admin)
    page.goto(pagina)
    vecchia = page.context.new_page()
    vecchia.goto(pagina)
    riga = page.get_by_role("row").filter(has_text=caso)
    with nav.controllo(pagina, pulsante, "decisione salvata con chi l'ha presa, riga tolta dalla coda", "admin"):
        riga.get_by_role("button", name=pulsante, exact=True).click()
        expect(riga).to_have_count(0)
        salvato = db.execute("SELECT * FROM ai_usage_log WHERE id=%s", (numero,)).fetchone()
        assert (salvato["human_review_status"], salvato["reviewer_user_id"]) == (esito, admin["id"])
        assert db.execute("SELECT 1 FROM audit_log WHERE action=%s AND user_id=%s", (f"ai_output_{esito}", admin["id"])).fetchone()
        proibita = page.get_by_role("row").filter(has_text=vietato)
        expect(proibita.get_by_text("Approvazione non consentita")).to_be_visible()
        expect(proibita.get_by_role("button", name="Approva")).to_have_count(0)
    altro = "Rifiuta" if pulsante == "Approva" else "Approva"
    with nav.controllo(pagina, altro, "da una pagina vecchia la prima decisione resta", "admin"):
        nav.ammetti("404")
        vecchia.get_by_role("row").filter(has_text=caso).get_by_role("button", name=altro, exact=True).click()
        expect(vecchia.get_by_role("heading", level=1)).to_be_visible()
        assert db.execute("SELECT human_review_status AS s FROM ai_usage_log WHERE id=%s", (numero,)).fetchone()["s"] == esito


def prova_registro_dei_sistemi_ai(nav, db, admin):
    page, pagina, chiave = nav.page, "/admin/compliance/ai-systems", f"prova_{admin['codice']}"
    entra(nav, admin)
    page.goto(pagina)
    salva = page.get_by_role("button", name="Salva nel registro")

    def compila(**campi):
        for nome, valore in campi.items():
            page.locator(f"[name={nome}]").fill(valore)

    def salvato():
        return db.execute("SELECT * FROM ai_system_registry WHERE system_key=%s", (chiave,)).fetchall()

    testi = {"name": "Prova", "provider": "finto", "model": "m1", "description": "descrizione", "intended_purpose": "testi",
             "human_oversight_procedure": "controllo di una persona"}
    riga = page.get_by_role("row").filter(has_text=chiave)
    with nav.controllo(pagina, "Salva nel registro", "sistema salvato con tutti i dati scelti e mostrato nell'elenco", "admin"):
        compila(system_key=chiave, retention_days="30", input_data_categories="testo, immagini", **testi)
        page.locator("[name=contains_personal_data]").check()
        page.locator("[name=risk_classification]").select_option("high")
        salva.click()
        expect(riga).to_contain_text("finto / m1")
        dati, = salvato()
        assert (dati["risk_classification"], dati["retention_days"], dati["contains_personal_data"], dati["human_oversight_required"]) == ("high", 30, True, True)
        assert dati["input_data_categories"] == ["testo", "immagini"]
    with nav.controllo(pagina, "Salva nel registro", "la stessa chiave aggiorna il sistema senza doppioni", "admin"):
        compila(system_key=chiave, **{**testi, "model": "m2"})
        due_clic(page, salva)
        expect(riga).to_contain_text("finto / m2")
        assert [r["model"] for r in salvato()] == ["m2"]


def prova_registro_ai_rifiuta_i_dati_sbagliati(nav, db, admin):
    page, pagina = nav.page, "/admin/compliance/ai-systems"
    testi = {"system_key": f"prova_{admin['codice']}", "name": "Prova", "provider": "finto", "model": "m1", "description": "descrizione",
             "intended_purpose": "testi", "human_oversight_procedure": "controllo di una persona"}
    entra(nav, admin)
    salva = page.get_by_role("button", name="Salva nel registro")
    page.goto(pagina)
    salva.click()
    assert page.locator("[name=system_key]").evaluate("e => e.validity.valueMissing")
    prima = db.execute("SELECT count(*) AS n FROM ai_system_registry").fetchone()["n"]
    nav.ammetti("422")
    for cambi, personali, messaggio in (({"system_key": "Chiave Sbagliata"}, False, "Chiave sistema AI non valida"), ({}, True, "La retention è obbligatoria")):
        page.goto(pagina)
        for nome, valore in {**testi, **cambi}.items():
            page.locator(f"[name={nome}]").fill(valore)
        page.locator("[name=contains_personal_data]").set_checked(personali)
        salva.click()
        expect(page.get_by_text(messaggio)).to_be_visible()
    assert db.execute("SELECT count(*) AS n FROM ai_system_registry").fetchone()["n"] == prima


def prova_contesto_dalla_scheda_cliente(nav, db, admin, cantina, bozza):
    page = nav.page
    entra(nav, admin)
    page.goto(f"/admin/customer/{cantina['cantina_id']}")
    with nav.controllo("/admin/customer/…", "Imposta contesto", "torna alla console con la cantina attiva", "admin"):
        page.get_by_role("button", name="Imposta contesto").click()
        expect(page).to_have_url(re.compile("/admin$"))
        expect(page.locator(".card", has_text="Contesto attivo").first).to_contain_text(cantina["nome"])
        assert db.execute("SELECT admin_active_winery_id AS id FROM users WHERE id=%s", (admin["id"],)).fetchone()["id"] == cantina["cantina_id"]


@pytest.fixture
def ordine(db, cantina):
    """Ordine sandbox gia' pagato, con dati fiscali inventati."""
    dati = {"name": "Start", "wine_credits": 15, "net_cents": 9900, "vat_cents": 2178, "vat_rate": "22", "gross_cents": 12078,
            "customer": {"name": cantina["nome"], "vat": "12345678903", "sdi": "ABC1234", "billing_address": "Via Prova 1",
                         "city": "Benevento", "billing_cap": "82100", "province": "BN", "billing_country": "IT"}}

    def crea(istantanea=True, **campi):
        numero = db.execute(
            """INSERT INTO orders (user_id, billing_winery_id, pack, amount_cents, status, paid_at, created_at, payment_environment, commercial_snapshot)
               VALUES (%s,%s,'start',12078,'paid',%s,1,'sandbox',%s) RETURNING id""",
            (cantina["id"], cantina["cantina_id"], int(time.time()), Jsonb(dati) if istantanea else None)).fetchone()["id"]
        for campo, valore in campi.items():
            db.execute(f"UPDATE orders SET {campo}=%s WHERE id=%s", (valore, numero))
        return numero
    return crea


def scheda_ordine(page, numero):
    return page.locator("article").filter(has_text=re.compile(rf"Ordine {numero} ·"))


def email_ordine(posta, numero):
    return [m for m in posta.per(FATTURE) if f"ordine {numero} " in m["Subject"]]


def prova_invio_a_fatturazione(nav, db, posta, admin, cantina, ordine):
    page, pagina = nav.page, "/admin/invoices"
    numero, storico = ordine(), ordine(istantanea=False)
    entra(nav, admin)
    page.goto(pagina)
    vecchia = page.context.new_page()
    vecchia.goto(pagina)
    scheda = scheda_ordine(page, numero)
    expect(scheda_ordine(page, storico)).to_contain_text("fattura manuale")
    expect(scheda_ordine(page, storico).get_by_role("button")).to_have_count(0)
    with nav.controllo(pagina, "Scarica file Danea", "file XML con cliente, imponibile, IVA e totale giusti", "admin"):
        nome, dati = scarica(page, scheda.get_by_role("link", name="Scarica file Danea"))
        documento = ET.fromstring(dati).find("Documents/Document")
        assert nome == f"qrfacile-ordine-{numero}.DefXml"
        assert [documento.findtext(c) for c in ("CustomerName", "CustomerVatCode", "TotalWithoutTax", "VatAmount", "Total")] == [
            cantina["nome"], "12345678903", "99.00", "21.78", "120.78"]
    with nav.controllo(pagina, "Invia a fatturazione", "una email alla casella configurata, con il file allegato", "admin"):
        scheda.get_by_role("button", name="Invia a fatturazione").click()
        expect(page.get_by_role("status")).to_contain_text("Inviato a fatturazione")
        messaggio, = email_ordine(posta, numero)
        assert messaggio["Subject"].startswith("[TEST SANDBOX - NON FATTURARE]")
        allegato, = messaggio.iter_attachments()
        assert allegato.get_filename() == f"TEST-NON-IMPORTARE-qrfacile-ordine-{numero}.DefXml"
        riga = db.execute("SELECT * FROM orders WHERE id=%s", (numero,)).fetchone()
        assert riga["invoice_handoff_sent_at"] and riga["invoice_handoff_last_error"] is None
    with nav.controllo(pagina, "Invia a fatturazione", "da una pagina vecchia non parte una seconda email", "admin"):
        scheda_ordine(vecchia, numero).get_by_role("button", name="Invia a fatturazione").click()
        expect(vecchia.get_by_role("alert")).to_contain_text("già stato inviato")
        assert len(email_ordine(posta, numero)) == 1
    with nav.controllo(pagina, "Reinvia a fatturazione", "seconda email solo quando la si chiede", "admin"):
        scheda.get_by_role("button", name="Reinvia a fatturazione").click()
        expect(page.get_by_role("status")).to_contain_text("Inviato a fatturazione")
        assert len(email_ordine(posta, numero)) == 2


@pytest.mark.parametrize("pulsante, errore", [("Conferma consegna", None), ("Conferma mancata consegna", "confirmed_not_delivered")])
def prova_consegna_incerta(nav, db, posta, admin, ordine, pulsante, errore):
    page, pagina = nav.page, "/admin/invoices"
    numero = ordine(invoice_handoff_last_error="smtp_delivery_uncertain", invoice_handoff_attempts=1)
    entra(nav, admin)
    page.goto(pagina)
    vecchia = page.context.new_page()
    vecchia.goto(pagina)
    scheda = scheda_ordine(page, numero)
    expect(scheda.get_by_role("button", name=re.compile("a fatturazione$"))).to_have_count(0)
    with nav.controllo(pagina, pulsante, "esito registrato, nessuna email spedita", "admin"):
        scheda.get_by_role("button", name=pulsante, exact=True).click()
        expect(page.get_by_role("status")).to_contain_text("Esito registrato")
        riga = db.execute("SELECT * FROM orders WHERE id=%s", (numero,)).fetchone()
        assert riga["invoice_handoff_last_error"] == errore and (riga["invoice_handoff_sent_at"] is None) == bool(errore)
        assert email_ordine(posta, numero) == []
        assert db.execute("SELECT 1 FROM audit_log WHERE action='invoice_handoff_reconciled' AND entity_id=%s", (numero,)).fetchone()
        expect(scheda.get_by_role("button", name="Invia a fatturazione" if errore else "Reinvia a fatturazione", exact=True)).to_be_visible()
    with nav.controllo(pagina, pulsante, "da una pagina vecchia il primo esito resta", "admin"):
        nav.ammetti("409")
        scheda_ordine(vecchia, numero).get_by_role("button", name=pulsante, exact=True).click()
        expect(vecchia.get_by_text("Tentativo già gestito o cambiato")).to_be_visible()


@pytest.fixture
def richiesta_studio(db):
    studio = crea_account(db, "studio")
    numero = db.execute("INSERT INTO payout_requests (studio_user_id, amount_eur, iban, beneficiary) VALUES (%s,250,'IBAN-DI-PROVA','Studio Prova') RETURNING id",
                        (studio["id"],)).fetchone()["id"]
    db.execute("INSERT INTO commission_ledger (studio_user_id, amount_eur, status, payout_request_id) VALUES (%s,250,'requested',%s)",
               (studio["id"], numero))

    def stato():
        riga = db.execute("SELECT * FROM payout_requests WHERE id=%s", (numero,)).fetchone()
        voci = db.execute("SELECT status FROM commission_ledger WHERE studio_user_id=%s", (studio["id"],)).fetchall()
        return riga["status"], riga["admin_note"], [v["status"] for v in voci]
    return {"id": numero, "email": studio["email"], "stato": stato}


CASI_PAGAMENTO = [("Segna pagato", "mark-paid", "paid", "paid", "Richiesta segnata come pagata"), ("Rifiuta", "reject", "rejected", "available", "Richiesta rifiutata")]


@pytest.mark.parametrize("pulsante, azione, stato, commissione, messaggio", CASI_PAGAMENTO)
def prova_richiesta_di_pagamento_dello_studio(nav, db, admin, richiesta_studio, pulsante, azione, stato, commissione, messaggio):
    page, pagina = nav.page, "/admin/payouts"
    entra(nav, admin)
    page.goto(pagina)
    vecchia = page.context.new_page()
    vecchia.goto(pagina)

    def modulo(p, quale=azione):
        return p.locator(f'form[action="/admin/payouts/{richiesta_studio["id"]}/{quale}"]')

    with nav.controllo(pagina, pulsante, "stato, nota e commissioni aggiornati", "admin"):
        modulo(page).locator("input[name=note]").fill("nota di prova")
        modulo(page).get_by_role("button", name=pulsante).click()
        expect(page.get_by_text(messaggio)).to_be_visible()
        assert richiesta_studio["stato"]() == (stato, "nota di prova", [commissione])
        page.goto(f"{pagina}?status={stato}")
        riga = page.get_by_role("article").filter(has_text=richiesta_studio["email"])
        expect(riga).to_contain_text("250,00€")
        expect(riga.get_by_role("button")).to_have_count(0)
    altro = next(c for c in CASI_PAGAMENTO if c[0] != pulsante)
    with nav.controllo(pagina, altro[0], "da una pagina vecchia la prima decisione resta", "admin"):
        modulo(vecchia, altro[1]).get_by_role("button", name=altro[0]).click()
        expect(vecchia.get_by_text("Stato non valido")).to_be_visible()
        assert richiesta_studio["stato"]() == (stato, "nota di prova", [commissione])


def aspetta_richieste_ferme(db, quante):
    """Aspetta che l'app abbia davvero quante richieste ferme su un blocco del database."""
    for _ in range(100):
        ferme = db.execute("SELECT count(*) AS n FROM pg_stat_activity WHERE datname=current_database() AND wait_event_type='Lock'").fetchone()["n"]
        if ferme >= quante:
            return
        time.sleep(0.05)
    raise AssertionError(f"attese {quante} richieste ferme sul database, trovate {ferme}")


def prova_due_amministratori_sullo_stesso_pagamento(nav, dsn, db, admin, richiesta_studio):
    page, pagina = nav.page, "/admin/payouts"
    entra(nav, admin)
    page.goto(pagina)
    with nav.controllo(pagina, "Segna pagato", "se un collega sta rifiutando nello stesso momento vale la sua decisione", "admin"):
        with psycopg.connect(dsn) as collega:
            collega.execute("UPDATE payout_requests SET status='rejected' WHERE id=%s", (richiesta_studio["id"],))
            page.locator(f'form[action="/admin/payouts/{richiesta_studio["id"]}/mark-paid"]').get_by_role("button", name="Segna pagato").click(no_wait_after=True)
            aspetta_richieste_ferme(db, 1)
        expect(page.get_by_text("Stato non valido")).to_be_visible()
        assert richiesta_studio["stato"]()[0] == "rejected"


@pytest.mark.parametrize("scelta", ["resolved_external", "false_positive"])
def prova_revisione_di_un_evento_paypal(nav, db, admin, scelta):
    page, pagina = nav.page, "/admin/paypal-webhooks"
    evento = db.execute(
        """INSERT INTO paypal_webhook_events (event_id, event_type, payment_environment, verification_status, payload_sha256, failure_code)
           VALUES (%s,'PAYMENT.CAPTURE.REFUNDED','sandbox','manual_review',repeat('a',64),'prova') RETURNING id""", (f"EV-{time.time_ns()}",)).fetchone()["id"]
    entra(nav, admin)
    page.goto(pagina)
    vecchia = page.context.new_page()
    vecchia.goto(pagina)

    def scheda(p):
        return p.locator("article").filter(has_text=re.compile(rf"Caso interno {evento} ·"))

    def salvato():
        r = db.execute("SELECT * FROM paypal_webhook_events WHERE id=%s", (evento,)).fetchone()
        return bool(r["reviewed_at"]), r["reviewed_by_user_id"], r["review_resolution"], r["review_notes"]

    registra = scheda(page).get_by_role("button", name="Registra revisione")
    with nav.controllo(pagina, "Registra revisione", "senza una vera nota il caso resta aperto", "admin"):
        registra.click()
        assert scheda(page).get_by_label("Nota operativa").evaluate("e => e.validity.valueMissing")
        nav.ammetti("422")
        scheda(page).get_by_label("Nota operativa").fill("   ")
        registra.click()
        expect(page.get_by_text("Esito o nota non validi")).to_be_visible()
        assert salvato() == (False, None, None, None)
    with nav.controllo(pagina, "Registra revisione", "esito e nota salvati, caso spostato fra i gestiti", "admin"):
        page.goto(pagina)
        scheda(page).get_by_label("Esito revisione").select_option(scelta)
        scheda(page).get_by_label("Nota operativa").fill("visto nel pannello di prova")
        registra.click()
        expect(scheda(page)).to_have_count(0)
        assert salvato() == (True, admin["id"], scelta, "visto nel pannello di prova")
        page.locator(".topbar-actions").get_by_role("link", name="Gestiti").click()
        expect(scheda(page)).to_contain_text({"resolved_external": "Risolto su PayPal", "false_positive": "Falso positivo"}[scelta])
    with nav.controllo(pagina, "Registra revisione", "da una pagina vecchia dice che è già gestito", "admin"):
        nav.ammetti("404")
        scheda(vecchia).get_by_label("Nota operativa").fill("altra nota")
        scheda(vecchia).get_by_role("button", name="Registra revisione").click()
        expect(vecchia.get_by_text("già gestito")).to_be_visible()
        assert salvato()[3] == "visto nel pannello di prova"


@pytest.fixture
def sblocco(db, cantina, bozza):
    return db.execute(
        """INSERT INTO publish_override_requests (wine_id, winery_id, requested_by_user_id, reason, missing_fields, created_at, updated_at)
           VALUES (%s,%s,%s,'mancano le analisi','nutrizione',%s,%s) RETURNING id""",
        (bozza, cantina["cantina_id"], cantina["id"], int(time.time()), int(time.time()))).fetchone()["id"]


@pytest.mark.parametrize("primo, dopo, stato", [("Rifiuta", "Segna gestita", "rejected"), ("Segna gestita", "Rifiuta", "reviewed")])
def prova_sblocco_gia_deciso(nav, db, admin, sblocco, bozza, primo, dopo, stato):
    page, pagina = nav.page, "/admin/override-requests"
    azioni = {"Rifiuta": "reject", "Segna gestita": "mark-reviewed"}
    entra(nav, admin)
    page.goto(pagina)
    vecchia = page.context.new_page()
    vecchia.goto(pagina)

    def premi(p, nome):
        p.locator(f'form[action="{pagina}/{sblocco}/{azioni[nome]}"]').get_by_role("button", name=nome).click()

    def salvato():
        return db.execute("SELECT status FROM publish_override_requests WHERE id=%s", (sblocco,)).fetchone()["status"]

    with nav.controllo(pagina, primo, "decisione salvata", "admin"):
        premi(page, primo)
        expect(page.locator(f'form[action^="{pagina}/{sblocco}/"]')).to_have_count(0)
        assert salvato() == stato
    with nav.controllo(pagina, dopo, "da una pagina vecchia la prima decisione resta e lo dice", "admin"):
        nav.ammetti("404")
        premi(vecchia, dopo)
        expect(vecchia.get_by_text("già gestita")).to_be_visible()
        assert salvato() == stato and vino(db, bozza)["status"] == "bozza"


def prova_crediti_con_dati_sbagliati_e_doppio_clic(nav, dsn, db, admin, cantina):
    page, pagina = nav.page, "/admin/credits"
    entra(nav, admin)

    def movimenti():
        return [r["delta"] for r in db.execute("SELECT delta FROM credit_ledger WHERE user_id=%s AND reason LIKE 'admin_manual%%' ORDER BY id", (cantina["id"],))]

    def premi(quantita, clic=1):
        page.goto(f"{pagina}?q={cantina['id']}")
        modulo = page.locator("form", has=page.locator(f'input[name=target_user_id][value="{cantina["id"]}"]'))
        modulo.locator("input[name=delta]").fill(quantita)
        pulsante = modulo.get_by_role("button", name="Salva movimento")
        if clic == 1:
            pulsante.click()
            return
        # Server lento: il secondo clic arriva mentre il primo invio aspetta ancora il database.
        pulsante.scroll_into_view_if_needed()
        area = pulsante.bounding_box()
        with psycopg.connect(dsn) as blocco:
            blocco.execute("LOCK TABLE credit_ledger IN SHARE ROW EXCLUSIVE MODE")
            for in_attesa in (1, 2):
                page.mouse.click(area["x"] + area["width"] / 2, area["y"] + area["height"] / 2)
                aspetta_richieste_ferme(db, in_attesa)

    nav.ammetti("400")
    nav.ammetti("422")
    for quantita, messaggio in (("", "Controlla i dati inseriti"), ("dieci", "Quantità non valida"), ("0", "La quantità non può essere zero"),
                                ("99999999999", "Quantità non valida")):
        with nav.controllo(pagina, "Salva movimento", f"quantità «{quantita or 'vuota'}»: spiegazione e nessun movimento", "admin"):
            premi(quantita)
            expect(page.get_by_text(messaggio)).to_be_visible()
            assert movimenti() == []
    with nav.controllo(pagina, "Salva movimento", "due clic ravvicinati: un solo movimento", "admin"):
        premi("5", clic=2)
        expect(page.get_by_role("status")).to_contain_text("Movimento")
        assert movimenti() == [5]
    with nav.controllo(pagina, "Salva movimento", "una quantità negativa toglie crediti e il saldo mostrato è giusto", "admin"):
        premi("-2")
        expect(page.get_by_text("Movimento salvato")).to_be_visible()
        assert movimenti() == [5, -2]
        expect(page.locator(".note", has_text="Saldo attuale")).to_contain_text("QR vino: 6")
    with nav.controllo(pagina, "Salva movimento", "più crediti di quelli disponibili: dice quanti sono e non salva", "admin"):
        premi("-7")
        expect(page.get_by_role("alert")).to_contain_text("disponibili: 6")
        assert movimenti() == [5, -2]
    with nav.controllo(pagina, "Salva movimento", "con la sessione scaduta torna all'accesso e non salva", "admin"):
        page.goto(f"{pagina}?q={cantina['id']}")
        scade_la_sessione(db, admin)
        page.get_by_role("button", name="Salva movimento").click()
        expect(page).to_have_url(re.compile("/login"))
        assert movimenti() == [5, -2]


def prova_azioni_vietate_alla_cantina(nav, db, cantina, segnalazione, richiesta_studio, sblocco, ordine, posta):
    page, numero = nav.page, ordine()
    entra(nav, cantina)
    nav.ammetti("403")
    azioni = {
        f"/admin/abuse-reports/{segnalazione['id']}/handled": "", f"/admin/payouts/{richiesta_studio['id']}/mark-paid": "note=x",
        f"/admin/payouts/{richiesta_studio['id']}/reject": "note=x", f"/admin/override-requests/{sblocco}/mark-reviewed": "",
        f"/admin/override-requests/{sblocco}/reject": "", f"/admin/invoices/{numero}/send": "",
        "/admin/credits/load": f"target_user_id={cantina['id']}&credit_type=wine&delta=9",
    }
    with nav.controllo("/admin", "azioni di amministrazione", "la cantina riceve un rifiuto e nulla cambia"):
        for indirizzo, corpo in azioni.items():
            stato = page.evaluate("([u, b]) => fetch(u, {method: 'POST', body: new URLSearchParams(b)}).then(r => r.status)", [indirizzo, corpo])
            assert stato == 403, indirizzo
        assert richiesta_studio["stato"]() == ("requested", None, ["requested"]) and email_ordine(posta, numero) == []
        assert db.execute("SELECT status FROM publish_override_requests WHERE id=%s", (sblocco,)).fetchone()["status"] == "pending"
        assert db.execute("SELECT handled_at FROM abuse_reports WHERE id=%s", (segnalazione["id"],)).fetchone()["handled_at"] is None
        assert db.execute("SELECT count(*) AS n FROM credit_ledger WHERE user_id=%s", (cantina["id"],)).fetchone()["n"] == 1


def prova_stato_del_sistema(nav, db, admin):
    page, pagina = nav.page, "/admin/system"
    entra(nav, admin)
    page.goto(pagina)
    with nav.controllo(pagina, "Aggiorna", "ambiente e versione veri, database raggiungibile, tempo aggiornato", "admin"):
        tempo = page.locator(".card", has=page.get_by_text("Uptime applicazione", exact=True)).locator(".card-value")
        prima = tempo.inner_text()
        time.sleep(1.2)
        page.get_by_role("link", name="Aggiorna", exact=True).click()
        expect(tempo).not_to_have_text(prima)
        expect(page.locator(".subtitle")).to_contain_text("Ambiente test")
        expect(page.locator(".card", has=page.get_by_text("Versione Git", exact=True)).locator(".card-value")).to_have_text(os.environ["GITHUB_SHA"][:12])
        expect(page.locator(".card", has=page.get_by_text("Database PostgreSQL", exact=True)).locator(".card-value")).to_contain_text("OK")
        expect(page.get_by_role("row").filter(has_text="Nome database")).to_contain_text("qrfacile_test_browser")


def prova_pagine_storiche(nav, db, admin):
    page, pagina, codice = nav.page, "/admin/legacy", admin["codice"]
    for slug, attiva in ((f"vino-{codice}", True), (f"spenta-{codice}", False)):
        db.execute("INSERT INTO legacy_pages (slug, title, content_html, source_url, active) VALUES (%s,%s,'<p>Scheda storica</p>',%s,%s)",
                   (slug, f"Pagina {slug}", f"{SITO_FINTO}/{slug}", attiva))
    entra(nav, admin)
    page.goto(pagina)
    riga, spenta = page.locator(".legacyRow", has_text=f"/vino-{codice}/"), page.locator(".legacyRow", has_text=f"/spenta-{codice}/")

    def cerca(testo):
        page.locator("input[name=q]").fill(testo)
        page.get_by_role("button", name="Cerca", exact=True).click()

    with nav.controllo(pagina, "Cerca", "trova solo le pagine con quel testo e conta quelle attive", "admin"):
        cerca(codice.upper())
        expect(page.locator(".legacyRow")).to_have_count(2)
        expect(page.locator(".legacyHeroBox b")).to_have_text("1")
        cerca("nessuna-con-questo-nome")
        expect(page.get_by_text("Nessun risultato")).to_be_visible()
    with nav.controllo(pagina, "Reset", "torna l'elenco completo", "admin"):
        page.locator(".legacySearch").get_by_role("link", name="Reset").click()
        expect(page).to_have_url(re.compile("/admin/legacy$"))
        expect(riga).to_be_visible()
        expect(page.locator("input[name=q]")).to_have_value("")
    with nav.controllo(pagina, "Apri nuovo", "si apre la pagina storica con il suo contenuto", "admin"):
        with page.context.expect_page() as attesa:
            riga.get_by_role("link", name="Apri nuovo").click()
        expect(attesa.value.get_by_role("heading", level=1)).to_have_text(f"Pagina vino-{codice}")
        expect(attesa.value.get_by_text("Scheda storica")).to_be_visible()
    with nav.controllo(pagina, "Apri vecchio", "si apre l'indirizzo di origine", "admin"):
        with page.context.expect_page() as attesa:
            riga.get_by_role("link", name="Apri vecchio").click()
        expect(attesa.value).to_have_url(f"{SITO_FINTO}/vino-{codice}")
        expect(attesa.value.get_by_role("heading", level=1)).to_have_text(f"Listino /vino-{codice}")
    with nav.controllo(pagina, "pagina disattivata", "non offre un collegamento che non funziona", "admin"):
        expect(spenta.get_by_text("Disattivata")).to_be_visible()
        expect(spenta.get_by_role("link", name="Apri nuovo")).to_have_count(0)
