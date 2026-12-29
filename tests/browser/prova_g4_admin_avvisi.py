"""Area g4_admin_avvisi: nessun pulsante che poi viene negato, con QR Link spento."""
from __future__ import annotations

import re

import pytest
from ambiente import BASE
from passi_admin_studio import arrivato, entra
from passi_comuni2 import persona
from playwright.sync_api import expect

pytestmark = pytest.mark.area("g4_admin_avvisi")
SPENTO = "QRFacile Link non è attivo in questo momento"
CENTRO = ("/app/invitations", "Centro inviti", "Gli inviti che hai mandato e ricevuto")


def invito(db, account, stato):
    return db.execute(
        """INSERT INTO invites (token_hash, invite_type, inviter_user_id, inviter_role, invitee_email, target_role,
             permissions_json, status, expires_at)
           VALUES (md5(random()::text)||md5(random()::text),'winery',%s,'studio',%s,'winery','{"can_view":true}',%s,
             now()+interval '1 day') RETURNING id""",
        (account["id"], f"invitata-{account['codice']}@example.test", stato)).fetchone()["id"]


def prova_admin_senza_azioni_negate(nav, db):
    page, admin = nav.page, persona(db, "admin")
    invito(db, admin, "pending")
    entra(nav, admin)
    page.goto("/studio")
    expect(page.get_by_text("Invita una cantina")).to_have_count(0)
    expect(page.locator('form[action="/studio/invite"]')).to_have_count(0)
    with nav.controllo("/studio", "Centro inviti", "l'elenco si apre senza pulsanti che sarebbero negati", "admin"):
        page.locator("main").get_by_role("link", name="Centro inviti", exact=True).click()
        assert arrivato(page, CENTRO)
        expect(page.get_by_text(f"invitata-{admin['codice']}@example.test")).to_be_visible()
        expect(page.locator('main form[action^="/app/invitations/"]')).to_have_count(0)


def prova_studio_conserva_le_azioni(nav, db):
    page, studio = nav.page, persona(db, "studio")
    numero = invito(db, studio, "pending")
    entra(nav, studio)
    page.goto("/studio")
    with nav.controllo("/studio", "Invita una cantina", "lo studio arriva al modulo di invito", "studio", "#studio-invite-form"):
        page.get_by_role("link", name="Invita una cantina", exact=True).click()
        expect(page.get_by_label("Email della cantina da invitare")).to_be_in_viewport()
    page.goto("/app/invitations")
    expect(page.get_by_role("button", name="Reinvia", exact=True)).to_be_visible()
    with nav.controllo("/app/invitations", "Revoca", "lo studio annulla davvero il proprio invito", "studio"):
        page.get_by_role("button", name="Revoca", exact=True).click()
        expect(page.get_by_text("Invito revocato")).to_be_visible()
        assert db.execute("SELECT status FROM invites WHERE id=%s", (numero,)).fetchone()["status"] == "revoked"


def prova_azienda_con_link_spento(nav, db):
    page = nav.page
    entra(nav, persona(db, "business"))
    page.goto("/app/start")
    expect(page.get_by_text(SPENTO)).to_be_visible()
    expect(page.locator("button[name=mode][value=qr_link]")).to_have_count(0)
    with nav.controllo("/app/start", "Chiedi informazioni all'assistenza →", "si apre la pagina di supporto", "business"):
        page.get_by_role("link", name="Chiedi informazioni all'assistenza →", exact=True).click()
        expect(page).to_have_url(f"{BASE}/support")
        expect(page.get_by_role("heading", level=1)).to_have_text("Supporto e assistenza")


def prova_cantina_con_link_spento(nav, cantina):
    page = nav.page
    entra(nav, cantina)
    page.goto("/app/start")
    riquadro = page.locator("button[name=mode][value=qr_link]")
    nome = " ".join(riquadro.inner_text().split())
    with nav.controllo("/app/start", nome, "la cantina crea ancora un QR verso un suo link", destinazione="/app/start/select"):
        riquadro.click()
        expect(page).to_have_url(re.compile(re.escape(BASE) + "/app/new-external$"))


@pytest.mark.parametrize("da, elemento, zona, testo", [
    ("/app/billing", "🧭 I miei moduli Scegli o attiva un modulo", ".sidebar .nav", "I miei moduli"),
    ("/app/billing", "Menu", ".sidebarButtons", "Menu"),
])
def prova_azienda_non_finisce_su_una_pagina_spenta(nav, db, da, elemento, zona, testo):
    page = nav.page
    entra(nav, persona(db, "business"))
    page.goto(da)
    expect(page.locator(".sidebar .nav").get_by_role("link", name="I miei QR")).to_have_count(0)
    with nav.controllo(da, elemento, "con QR Link spento si apre il Centro moduli, che dice perché", "business"):
        page.locator(zona).get_by_role("link", name=testo).click()
        assert arrivato(page, "menu")
        expect(page.get_by_text(SPENTO)).to_be_visible()


def prova_azienda_dalla_testata_dei_crediti(nav, db):
    page = nav.page
    entra(nav, persona(db, "business"))
    page.goto("/app/billing")
    with nav.controllo("/app/billing", "I miei QR", "con QR Link spento si apre il riquadro che dice perché", "business"):
        page.locator(".topbar-actions").get_by_role("link", name="I miei QR", exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/start#link-spento")
        expect(page.get_by_text(SPENTO)).to_be_in_viewport()


@pytest.mark.parametrize("ruolo", ["business", "studio", "collaboratore", "cantina"])
def prova_rientro_dopo_aver_usato_link(nav, db, cantina, ruolo):
    page, account = nav.page, cantina if ruolo == "cantina" else persona(db, ruolo)
    db.execute("UPDATE users SET last_module='link' WHERE id=%s", (account["id"],))
    arrivo = "/app/dashboard" if ruolo == "cantina" else "/app/start"
    with nav.controllo("/login", "Entra", f"ultimo modulo Link, ora spento: si apre {arrivo}", ruolo):
        nav.entra(account["email"], account["parola"])
        expect(page).to_have_url(BASE + arrivo)
        expect(page).to_have_title("QRFACILE · Dashboard" if ruolo == "cantina" else "QRFACILE · Centro Moduli")
        expect(page.get_by_text(SPENTO)).to_have_count(1 if ruolo == "business" else 0)
