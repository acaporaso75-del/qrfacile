"""Area studio, inviti, acquisti e moduli: pagine leggibili, niente dati persi, menu raggiungibile dal telefono."""
from __future__ import annotations

import re

import pytest
from ambiente import USCITA, VINO, crea_account
from playwright.sync_api import expect

pytestmark = pytest.mark.area("studio_acquisti")


def controlla_larghezza(nav, page, nome):
    """Nessuno scorrimento laterale; la schermata resta tra le prove per chi vuole guardarla."""
    cartella = USCITA / "schermate"
    cartella.mkdir(exist_ok=True)
    page.screenshot(path=str(cartella / f"{nome}-{nav.vista}.png"), full_page=True)
    page.wait_for_load_state()  # senza lo stile la larghezza non vale
    contenuto, finestra = page.evaluate("[document.documentElement.scrollWidth, document.documentElement.clientWidth]")
    assert contenuto <= finestra, (nome, contenuto, finestra)


def entra(nav, account):
    nav.entra(account["email"], account["parola"])
    nav.page.wait_for_url(re.compile("/app/"))


def prova_pagine_della_cantina(nav, db, cantina, vino_completo):
    page = nav.page
    db.execute("""INSERT INTO invites (token_hash, invite_type, inviter_user_id, inviter_role, invitee_email, target_role,
                    winery_id, status, expires_at) VALUES (%s,'studio',%s,'winery','studio-prova@example.test','studio',%s,
                    'pending', now()+interval '14 days')""", (cantina["codice"].ljust(64, "0"), cantina["id"], cantina["cantina_id"]))
    entra(nav, cantina)
    for nome, indirizzo, titolo in (
        ("moduli", "/app/start", "Centro Moduli"), ("acquisti", "/app/billing", "Crediti e acquisti"),
        ("impostazioni", "/app/winery/settings", "Impostazioni cantina"), ("inviti", "/app/invitations", "Centro inviti"),
        ("qr-link", "/app/new-external", "QR Link"), ("dashboard", "/app/dashboard?view=full", None),
        ("scheda-vino", f"/app/wine/{vino_completo}", None), ("dati", f"/app/wine/{vino_completo}/compliance", None),
    ):
        with nav.controllo(indirizzo.split("?")[0].replace(str(vino_completo), "…"), "pagina intera", "niente scorrimento orizzontale"):
            page.goto(indirizzo)
            if titolo:
                expect(page.get_by_role("heading", level=1, name=titolo)).to_be_visible()
            controlla_larghezza(nav, page, nome)


def prova_menu_dal_telefono(nav, cantina):
    page = nav.page
    entra(nav, cantina)
    page.goto("/app/billing")
    salto, menu = page.locator('a[href="#menu"]'), page.locator("#menu")
    if nav.vista == "desktop":
        with nav.controllo("/app/billing", "Menu", "sul computer il menu è già accanto: il pulsante non serve"):
            expect(salto).to_be_hidden()
            expect(menu).to_be_in_viewport()
        return
    with nav.controllo("/app/billing", "Menu", "un tocco in alto porta al menu, con le impostazioni della cantina"):
        expect(salto).to_be_in_viewport()
        assert page.locator(".app-topbar a:visible", has_text=re.compile("^Menu$")).count() == 1
        expect(menu).not_to_be_in_viewport()
        salto.click()
        expect(menu).to_be_in_viewport()
        page.get_by_role("link", name="Impostazioni cantina").click()
        expect(page.get_by_role("heading", level=1, name="Impostazioni cantina")).to_be_visible()


def prova_campo_attivo_visibile(nav):
    page = nav.page
    page.goto("/login")
    with nav.controllo("/login", "Email", "il campo attivo ha un contorno evidente", "visitatore"):
        page.get_by_label("Email", exact=True).focus()
        page.keyboard.press("Shift+Tab")
        page.keyboard.press("Tab")
        contorno = page.get_by_label("Email", exact=True).evaluate(
            "e => { const s = getComputedStyle(e); return [s.outlineStyle, s.outlineWidth, s.outlineColor]; }")
        assert contorno == ["solid", "3px", "rgb(180, 83, 9)"]


def prova_dati_fiscali_sbagliati_restano_scritti(nav, db, cantina):
    page = nav.page
    entra(nav, cantina)
    page.goto("/app/winery/settings")
    valori = {"Partita IVA": "123", "Codice SDI": "0000000", "Indirizzo di fatturazione": "Via di Prova 1",
              "Città": "Benevento", "CAP": "82100", "Provincia": "BN"}
    nav.ammetti("422")
    with nav.controllo("/app/winery/settings", "Salva profilo fiscale", "partita IVA errata: errore accanto al campo, dati conservati"):
        for campo, valore in valori.items():
            page.get_by_label(campo, exact=True).fill(valore)
        page.get_by_role("button", name="Salva profilo fiscale").click()
        expect(page.get_by_text("La partita IVA non è valida")).to_be_visible()
        expect(page.get_by_label("Partita IVA", exact=True)).to_be_focused()
        for campo, valore in valori.items():
            expect(page.get_by_label(campo, exact=True)).to_have_value(valore)
        controlla_larghezza(nav, page, "dati-fiscali-errore")
        assert db.execute("SELECT vat FROM wineries WHERE id=%s", (cantina["cantina_id"],)).fetchone()["vat"] is None
    with nav.controllo("/app/winery/settings", "Salva profilo fiscale", "corretta la partita IVA, i dati sono salvati"):
        page.get_by_label("Partita IVA", exact=True).fill("12345678903")
        page.get_by_role("button", name="Salva profilo fiscale").click()
        expect(page.get_by_text("Profilo fiscale aggiornato")).to_be_visible()
        assert db.execute("SELECT vat FROM wineries WHERE id=%s", (cantina["cantina_id"],)).fetchone()["vat"] == "12345678903"


def prova_area_studio(nav, db, posta, cantina, nuovo_studio, vino_completo):
    page, studio = nav.page, nuovo_studio()
    db.execute("""INSERT INTO studio_clients (studio_user_id, winery_id, can_view, can_edit, can_create, created_at)
                  VALUES (%s,%s,TRUE,TRUE,FALSE,1)""", (studio["id"], cantina["cantina_id"]))
    entra(nav, studio)
    with nav.controllo("/studio", "Apri cantina", "i totali contano solo le etichette assegnate allo studio", "studio"):
        page.goto("/studio")
        expect(page.locator(".studioClientMetrics b")).to_have_text(["0", "0", "0", "0"])
        controlla_larghezza(nav, page, "studio")
        page.get_by_role("link", name="Apri cantina").click()
        expect(page.get_by_text("Può vedere e modificare")).to_be_visible()
        expect(page.get_by_text(VINO)).to_have_count(0)
        controlla_larghezza(nav, page, "studio-cantina")
    ospite = crea_account(db, "winery")
    page.goto("/studio")
    with nav.controllo("/studio", "Copia link", "il collegamento si vede e si copia una volta, l'elenco mostra l'invito", "studio"):
        page.get_by_label("Email della cantina da invitare").fill(ospite["email"])
        page.get_by_role("button", name="Invita una cantina").click()
        link = page.get_by_label("Link di invito").input_value()
        assert link in posta.attendi(ospite["email"])[0].get_content()
        controlla_larghezza(nav, page, "studio-link-invito")
        page.get_by_role("button", name="Copia link").click()
        expect(page.get_by_role("button", name="Link copiato")).to_be_visible()
        page.goto("/studio")
        riga = page.get_by_role("row").filter(has_text=ospite["email"])
        expect(riga).to_contain_text("In attesa")
        assert link not in page.content()
