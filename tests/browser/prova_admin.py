"""Area admin: accesso, pagine principali e azioni con effetto. Nessun pagamento."""
from __future__ import annotations

import re
import time

import pytest
from ambiente import VINO, crea_account
from playwright.sync_api import expect
from strumenti import vino

pytestmark = pytest.mark.area("admin")
PAGINE = ("/admin", "/admin/credits", "/admin/modules", "/admin/override-requests", "/admin/abuse-reports",
          "/admin/legacy", "/admin/invoices", "/admin/paypal-webhooks", "/admin/payouts")


@pytest.fixture
def admin(db):
    return crea_account(db, "admin")


def entra_admin(nav, admin):
    nav.entra(admin["email"], admin["parola"])
    nav.page.wait_for_url(re.compile("/app/"))


def cerca_cantina(page, cantina):
    page.goto("/admin")
    page.get_by_label("Cerca cantina per nome o ID").fill(cantina["nome"])
    page.get_by_role("button", name="Cerca", exact=True).click()
    expect(page.get_by_role("cell", name=cantina["nome"])).to_be_visible()


@pytest.mark.parametrize("pagina", PAGINE)
def prova_pagina_solo_per_admin(nav, admin, cantina, pagina):
    page = nav.page
    with nav.controllo(pagina, "apertura della pagina", "si apre per l'amministratore", "admin"):
        entra_admin(nav, admin)
        assert page.goto(pagina).status == 200
        expect(page.locator("main")).to_contain_text(re.compile(r"\w{3}"))
    with nav.controllo(pagina, "apertura della pagina", "è chiusa per la cantina e per chi non è entrato"):
        nav.ammetti("403")
        altra = nav.altro_accesso(cantina)
        assert altra.goto(pagina).status == 403
        fuori = nav.nuovo_contesto().new_page()
        fuori.goto(pagina)
        expect(fuori).to_have_url(re.compile("/login"))


def prova_ricerca_e_scheda_cliente(nav, admin, cantina, bozza):
    page = nav.page
    entra_admin(nav, admin)
    with nav.controllo("/admin", "Cerca", "trova la cantina per nome", "admin"):
        cerca_cantina(page, cantina)
        expect(page.get_by_role("link", name="Scheda cliente")).to_be_visible()
    with nav.controllo("/admin", "Scheda cliente", "mostra proprietario, crediti e vini della cantina", "admin"):
        page.get_by_role("link", name="Scheda cliente").click()
        expect(page).to_have_url(re.compile(f"/admin/customer/{cantina['cantina_id']}$"))
        expect(page.locator("main")).to_contain_text(cantina["email"])
        expect(page.get_by_role("cell", name=VINO)).to_be_visible()


def prova_contesto_cantina(nav, db, admin, cantina, bozza):
    page = nav.page
    entra_admin(nav, admin)
    cerca_cantina(page, cantina)
    with nav.controllo("/admin", "Imposta contesto", "la dashboard dell'amministratore mostra i vini della cantina scelta", "admin"):
        page.get_by_role("button", name="Imposta contesto").click()
        page.wait_for_load_state()
        page.goto("/app/dashboard")
        expect(page.locator("main").get_by_text(VINO).first).to_be_visible()
        riga = db.execute("SELECT entity_id FROM audit_log WHERE action='admin_winery_context_set' AND user_id=%s", (admin["id"],)).fetchone()
        assert riga["entity_id"] == cantina["cantina_id"]
    with nav.controllo("/admin", "Reset contesto", "la cantina scelta viene tolta e la scelta registrata", "admin"):
        page.goto("/admin")
        page.get_by_role("button", name="Reset contesto").click()
        expect(page.get_by_role("button", name="Reset contesto")).to_have_count(0)
        assert db.execute("SELECT admin_active_winery_id AS id FROM users WHERE id=%s", (admin["id"],)).fetchone()["id"] is None
        assert db.execute("SELECT 1 FROM audit_log WHERE action='admin_winery_context_cleared' AND user_id=%s", (admin["id"],)).fetchone()


def prova_crediti_a_mano(nav, db, admin, cantina):
    page = nav.page
    entra_admin(nav, admin)
    page.goto("/admin/credits")
    with nav.controllo("/admin/credits", "Cerca", "trova l'utente per email", "admin"):
        page.locator("input[name=q]").fill(cantina["email"])
        page.get_by_role("button", name="Cerca", exact=True).click()
        expect(page.locator("main")).to_contain_text(cantina["email"])
    with nav.controllo("/admin/credits", "Salva movimento", "saldo aggiornato e nota conservata", "admin"):
        page.locator("select[name=credit_type]").select_option("wine")
        page.locator("input[name=delta]").fill("4")
        page.locator("input[name=note]").fill("omaggio fiera")
        page.get_by_role("button", name="Salva movimento").click()
        page.wait_for_url(re.compile("msg="))
        riga = db.execute("SELECT delta, reason FROM credit_ledger WHERE user_id=%s ORDER BY id DESC LIMIT 1", (cantina["id"],)).fetchone()
        assert riga["delta"] == 4 and riga["reason"].endswith("omaggio fiera")
        altra = nav.altro_accesso(cantina)
        expect(altra.locator("main")).to_contain_text("7")


def prova_interruttore_di_un_modulo(nav, db, admin):
    page = nav.page
    entra_admin(nav, admin)

    def acceso():
        return db.execute("SELECT enabled FROM module_switches WHERE key='quiz'").fetchone()["enabled"]

    riquadro = page.locator("article", has=page.locator('form[action="/admin/modules/quiz"]'))
    page.goto("/admin/modules")
    assert acceso() is False
    with nav.controllo("/admin/modules", "Accendi", "modulo acceso e modifica registrata", "admin"):
        riquadro.get_by_role("button", name="Accendi").click()
        expect(page.get_by_text("Interruttore aggiornato")).to_be_visible()
        assert acceso() is True
        assert db.execute("SELECT 1 FROM audit_log WHERE action='module_switch_changed' AND user_id=%s", (admin["id"],)).fetchone()
    with nav.controllo("/admin/modules", "Spegni", "modulo di nuovo spento", "admin"):
        riquadro.get_by_role("button", name="Spegni").click()
        expect(riquadro.get_by_role("button", name="Accendi")).to_be_visible()
        assert acceso() is False


@pytest.mark.parametrize("esito", ["reviewed", "rejected"])
def prova_richiesta_di_assistenza_alla_pubblicazione(nav, db, admin, cantina, bozza, esito):
    page = nav.page
    altra = nav.altro_accesso(cantina)
    altra.goto(f"/app/wine/{bozza}/compliance")
    with nav.controllo("/app/wine/…/compliance", "Invia richiesta all’assistenza", "richiesta salvata con il motivo"):
        modulo = altra.locator("form.complianceOverrideRequest").first
        modulo.locator("summary").click()
        modulo.get_by_label("Spiega cosa ti serve").fill("aspetto le analisi")
        altra.get_by_role("button", name="Invia richiesta all’assistenza").first.click()
        expect(altra.get_by_text("Richiesta di sblocco inviata")).to_be_visible()

    def richiesta():
        return db.execute("SELECT * FROM publish_override_requests WHERE wine_id=%s", (bozza,)).fetchone()

    assert (richiesta()["status"], richiesta()["reason"]) == ("pending", "aspetto le analisi")
    entra_admin(nav, admin)
    page.goto("/admin/override-requests")
    numero = richiesta()["id"]
    if esito == "reviewed":
        with nav.controllo("/admin/override-requests", "Segna gestita", "richiesta gestita e vino ancora in bozza", "admin"):
            page.locator(f'form[action$="/{numero}/mark-reviewed"]').get_by_role("button", name="Segna gestita").click()
            expect(page.locator(f'form[action$="/{numero}/mark-reviewed"]')).to_have_count(0)
            assert (richiesta()["status"], richiesta()["reviewed_by_user_id"]) == ("reviewed", admin["id"])
    else:
        with nav.controllo("/admin/override-requests", "Rifiuta", "richiesta rifiutata e vino ancora in bozza", "admin"):
            page.locator(f'form[action$="/{numero}/reject"]').get_by_role("button", name="Rifiuta").click()
            expect(page.locator(f'form[action$="/{numero}/reject"]')).to_have_count(0)
            assert (richiesta()["status"], richiesta()["reviewed_by_user_id"]) == ("rejected", admin["id"])
    assert vino(db, bozza)["status"] == "bozza"


def prova_segnalazione_e_sospensione(nav, db, admin):
    page, azienda, adesso = nav.page, crea_account(db, "business"), int(time.time())
    slug = f"SEGN{azienda['id']:05d}"
    numero = db.execute(
        """INSERT INTO qr_items (owner_user_id, qr_type, module, status, slug, title, public_path, payload, created_at, updated_at)
           VALUES (%s,'external','link','attiva',%s,'Listino',%s,
                   '{"type":"link","url":"http://listino.example.test/x","content":{"link":{"url":"http://listino.example.test/x"}}}',%s,%s)
           RETURNING id""", (azienda["id"], slug, f"/d/{slug}", adesso, adesso)).fetchone()["id"]
    fuori = nav.nuovo_contesto().new_page()
    fuori.goto(f"/d/{slug}")
    expect(fuori.get_by_role("heading", level=1)).to_have_text("Listino /x")
    with nav.controllo("/segnala/…", "Invia segnalazione", "segnalazione salvata con la descrizione", "visitatore"):
        fuori.goto(f"/segnala/{slug}")
        fuori.get_by_label(re.compile("^Descrizione")).fill("contenuto non corretto")
        fuori.get_by_role("button", name="Invia segnalazione").click()
        expect(fuori.get_by_text("Grazie della segnalazione")).to_be_visible()
        riga = db.execute("SELECT * FROM abuse_reports WHERE qr_item_id=%s", (numero,)).fetchone()
        assert riga["details"] == "contenuto non corretto" and riga["handled_at"] is None
    entra_admin(nav, admin)
    page.goto("/admin/abuse-reports")
    with nav.controllo("/admin/abuse-reports", "Sospendi il QR e chiudi", "segnalazione chiusa e QR non più attivo", "admin"):
        page.locator(f'form[action="/admin/abuse-reports/{riga["id"]}/handled"]').get_by_role("button", name="Sospendi il QR e chiudi").click()
        page.wait_for_url(re.compile("msg="))
        chiusa = db.execute("SELECT * FROM abuse_reports WHERE id=%s", (riga["id"],)).fetchone()
        assert chiusa["handled_at"] and chiusa["handled_by"] == admin["id"]
        assert db.execute("SELECT status FROM qr_items WHERE id=%s", (numero,)).fetchone()["status"] == "sospesa"
        nav.ammetti("404")
        assert fuori.goto(f"/d/{slug}").status == 404
        expect(fuori.get_by_role("heading", name="QR non attivo")).to_be_visible()
