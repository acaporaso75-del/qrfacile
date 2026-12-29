"""Area amministrazione: link e filtri di ogni pagina, seguiti fino alla pagina giusta."""
from __future__ import annotations

import re
import time

import psycopg
import pytest
from ambiente import VINO, crea_account
from passi_admin_studio import COMMISSIONI, arrivato, entra, nome, segui, uscito
from playwright.sync_api import expect
from prova_admin2_uscita import scritta_uscita
from strumenti import pulsante_uscita

pytestmark = pytest.mark.area("admin_link")
IN_ALTO = ".topbar-actions"


@pytest.fixture(scope="session", autouse=True)
def commissioni(dsn):
    with psycopg.connect(dsn, autocommit=True) as db:
        db.execute(COMMISSIONI)


@pytest.fixture
def admin(db):
    return crea_account(db, "admin")


LINK = {
    "/admin": [("Menu", "menu"), ("Dashboard", "bacheca-admin"), ("Eventi PayPal", "paypal"), ("Fatturazione", "fatture"),
               ("Moduli", "moduli"), ("Segnalazioni", "segnalazioni")],
    "/admin/credits": [("Admin", "admin"), ("Dashboard", "bacheca-admin")],
    "/admin/invoices": [("Admin", "admin"), ("Eventi PayPal", "paypal")],
    "/admin/legacy": [("Admin", "admin"), ("Menu", "menu")],
    "/admin/modules": [("Admin", "admin")],
    "/admin/abuse-reports": [("Admin", "admin"), ("Moduli", "moduli")],
    "/admin/override-requests": [("Admin", "admin"), ("Dashboard", "bacheca-admin")],
    "/admin/payouts": [("Admin", "admin"), ("Dashboard", "bacheca-admin")],
    "/admin/paypal-webhooks": [("Admin", "admin")],
}
CON_USCITA = {"/admin", "/admin/credits", "/admin/legacy", "/admin/override-requests", "/admin/payouts"}


@pytest.mark.parametrize("pagina", LINK)
def prova_link_in_alto(nav, db, admin, pagina):
    entra(nav, admin)
    for elemento, arrivo in LINK[pagina]:
        with nav.controllo(pagina, elemento, f"apre la pagina giusta: {nome(arrivo)}", "admin"):
            assert arrivato(segui(nav.page, pagina, elemento, IN_ALTO), arrivo)
    if pagina in CON_USCITA:
        with nav.controllo(pagina, scritta_uscita(pagina), "sessione chiusa: la pagina non si riapre, nemmeno con Indietro", "admin"):
            nav.page.goto(pagina)
            pulsante_uscita(nav.page, scritta_uscita(pagina), ".topbar-actions").click()
            assert uscito(nav.page, db, admin)


def prova_link_della_scheda_cliente(nav, db, admin, cantina):
    da, pagina = f"/admin/customer/{cantina['cantina_id']}", "/admin/customer/…"
    entra(nav, admin)
    for elemento, arrivo, zona in (("Admin", "admin", IN_ALTO), ("Dashboard", "bacheca-admin", IN_ALTO),
                                   ("Crediti", "crediti-admin", IN_ALTO), ("Torna ad Admin", "admin", "section")):
        with nav.controllo(pagina, elemento, f"apre la pagina giusta: {nome(arrivo)}", "admin"):
            assert arrivato(segui(nav.page, da, elemento, zona), arrivo)
    with nav.controllo(pagina, "Logout", "sessione chiusa: la pagina non si riapre, nemmeno con Indietro", "admin"):
        assert uscito(segui(nav.page, da, "Logout", ".topbar-actions"), db, admin)


def prova_link_dello_stato_del_sistema(nav, admin):
    entra(nav, admin)
    for elemento, arrivo in (("Amministrazione", "admin"), ("Menu", "menu")):
        with nav.controllo("/admin/system", elemento, f"apre la pagina giusta: {nome(arrivo)}", "admin"):
            assert arrivato(segui(nav.page, "/admin/system", elemento, "body"), arrivo)


def prova_link_alla_coda_di_revisione(nav, admin):
    entra(nav, admin)
    pagina = "/admin/compliance/ai-systems"
    with nav.controllo(pagina, "Coda revisione output AI", "apre la coda di revisione", "admin"):
        assert arrivato(segui(nav.page, pagina, "Coda revisione output AI"), "revisione-ai")


def prova_link_con_una_cantina_scelta(nav, db, admin, cantina, bozza):
    db.execute("UPDATE users SET admin_active_winery_id=%s WHERE id=%s", (cantina["cantina_id"], admin["id"]))
    entra(nav, admin)
    for elemento, arrivo in (("Apri Dashboard filtrata", "bacheca-vini"), ("Apri Ricerca etichette filtrata", "ricerca")):
        with nav.controllo("/admin", elemento, f"apre la pagina giusta: {nome(arrivo)}", "admin"):
            assert arrivato(segui(nav.page, "/admin", elemento), arrivo)


def prova_reset_delle_ricerche(nav, admin, cantina):
    page = nav.page
    entra(nav, admin)
    for pagina, testo, arrivo in (("/admin", cantina["nome"], "admin"), ("/admin/credits", cantina["email"], "crediti-admin")):
        page.goto(pagina)
        page.locator("main input[name=q]").fill(testo)
        page.get_by_role("button", name="Cerca", exact=True).click()
        expect(page.locator("main")).to_contain_text(testo)
        with nav.controllo(pagina, "Svuota ricerca", "ricerca svuotata e risultati tolti", "admin"):
            page.locator("main form[method=get]").get_by_role("link", name="Svuota ricerca").click()
            arrivato(page, arrivo)
            expect(page.locator("main input[name=q]")).to_have_value("")
            expect(page.locator("main")).not_to_contain_text(testo)


def prova_filtri_dei_pagamenti_agli_studi(nav, db, admin):
    page, pagina, studi = nav.page, "/admin/payouts", {}
    for stato in ("requested", "paid", "rejected"):
        studi[stato] = crea_account(db, "studio")["email"]
        db.execute("INSERT INTO payout_requests (studio_user_id, amount_eur, status) SELECT id, 200, %s FROM users WHERE email=%s", (stato, studi[stato]))
    entra(nav, admin)
    for elemento, visti in (("Pagate", {"paid"}), ("Rifiutate", {"rejected"}), ("In attesa", {"requested"}), ("Tutte", set(studi))):
        page.goto(pagina)
        with nav.controllo(pagina, elemento, f"mostra solo le richieste {', '.join(sorted(visti))}", "admin"):
            page.locator("main, body").first.get_by_role("link", name=elemento, exact=True).click()
            expect(page).to_have_url(re.compile(rf"status={visti.copy().pop() if len(visti) == 1 else 'all'}$"))
            for stato, email in studi.items():
                expect(page.get_by_role("article").filter(has_text=email)).to_have_count(int(stato in visti))


def prova_filtri_degli_eventi_paypal(nav, db, admin):
    page, pagina, casi = nav.page, "/admin/paypal-webhooks", {}
    for nome, stato, gestito in (("aperto", "manual_review", False), ("gestito", "failed", True), ("elaborato", "processed", False)):
        casi[nome] = db.execute(
            """INSERT INTO paypal_webhook_events (event_id, event_type, verification_status, payload_sha256, reviewed_at)
               VALUES (%s,'PROVA',%s,repeat('b',64),CASE WHEN %s THEN now() END) RETURNING id""", (f"EV-{time.time_ns()}", stato, gestito)).fetchone()["id"]
    entra(nav, admin)
    for elemento, vista, visti in (("Gestiti", "resolved", {"gestito"}), ("Tutti", "all", set(casi)), ("Aperti", "open", {"aperto"})):
        page.goto(pagina)
        with nav.controllo(pagina, elemento, f"mostra solo i casi giusti: {', '.join(sorted(visti))}", "admin"):
            page.locator(IN_ALTO).get_by_role("link", name=elemento, exact=True).click()
            expect(page).to_have_url(re.compile(rf"view={vista}$"))
            for nome, numero in casi.items():
                expect(page.locator("article").filter(has_text=re.compile(rf"Caso interno {numero} ·"))).to_have_count(int(nome in visti))


def prova_filtri_e_link_degli_sblocchi(nav, db, admin, cantina, bozza):
    page, pagina, motivi = nav.page, "/admin/override-requests", {}
    for stato in ("pending", "reviewed", "rejected"):
        motivi[stato] = f"motivo-{stato}-{cantina['codice']}"
        db.execute("""INSERT INTO publish_override_requests (wine_id, winery_id, requested_by_user_id, status, reason, created_at, updated_at)
                      VALUES (%s,%s,%s,%s,%s,%s,%s)""", (bozza, cantina["cantina_id"], cantina["id"], stato, motivi[stato], int(time.time()), int(time.time())))
    entra(nav, admin)
    for elemento, stato, visti in (("Gestite", "reviewed", {"reviewed"}), ("Rifiutate", "rejected", {"rejected"}),
                                   ("In attesa", "pending", {"pending"}), ("Tutte", "all", set(motivi))):
        page.goto(pagina)
        with nav.controllo(pagina, elemento, f"mostra solo le richieste {', '.join(sorted(visti))}", "admin"):
            page.locator(".overrideTabs").get_by_role("link", name=elemento, exact=True).click()
            expect(page).to_have_url(re.compile(rf"status={stato}$"))
            for quale, motivo in motivi.items():
                expect(page.locator(".overrideCard", has_text=motivo)).to_have_count(int(quale in visti))
    for elemento, arrivo in (("Apri lotto", (f"/app/wine/{bozza}", "QRFACILE · Lotto vino", VINO)),
                             ("Dati obbligatori", (f"/app/wine/{bozza}/compliance", "QRFACILE · Dati obbligatori", VINO))):
        db.execute("UPDATE users SET admin_active_winery_id=NULL WHERE id=%s", (admin["id"],))
        page.goto(pagina)
        with nav.controllo(pagina, elemento, "apre il vino della richiesta e lavora sulla sua cantina", "admin"):
            page.locator(".overrideCard", has_text=motivi["pending"]).get_by_role("button", name=elemento, exact=True).click()
            arrivato(page, arrivo)
            assert db.execute("SELECT admin_active_winery_id AS id FROM users WHERE id=%s", (admin["id"],)).fetchone()["id"] == cantina["cantina_id"]
