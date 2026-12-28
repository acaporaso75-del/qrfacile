"""QR Link di prima dei moduli (modulo Link spento) e attivazione di Wine da un account azienda."""
from __future__ import annotations

import re

import pytest
from ambiente import BASE, SITO_FINTO, crea_account
from biglietti_comuni import doppio_invio
from playwright.sync_api import expect
from strumenti import leggi_file, scarica
from strumenti_moduli import larghezza_in_piu, riga

pytestmark = pytest.mark.area("altri_moduli")


def entra(nav, account):
    nav.entra(account["email"], account["parola"])
    expect(nav.page).to_have_url(re.compile("/app/(dashboard|start)"))


def esterni(db, account):
    return db.execute("SELECT * FROM qr_items WHERE owner_user_id=%s AND qr_type='external' ORDER BY id", (account["id"],)).fetchall()


def crea(page, indirizzo):
    page.goto("/app/new-external")
    page.get_by_label("Indirizzo a cui porta il QR").fill(indirizzo)
    page.get_by_role("button", name="Crea QR Link", exact=True).click()


def prova_crea_qr_link(nav, db, cantina):
    page = nav.page
    entra(nav, cantina)
    with nav.controllo("/app/new-external", "Crea QR Link", "campo vuoto: il browser lo segnala"):
        crea(page, "")
        assert page.get_by_label("Indirizzo a cui porta il QR").evaluate("e => e.validity.valueMissing")
        assert larghezza_in_piu(nav, page) == 0
    with nav.controllo("/app/new-external", "Crea QR Link", "indirizzo non valido: avviso e nessun QR"):
        crea(page, "javascript:alert(1)")
        expect(page.get_by_role("alert")).to_contain_text("Indirizzo non valido")
        assert esterni(db, cantina) == []
    with nav.controllo("/app/new-external", "Crea QR Link", "QR attivo con la destinazione scritta"):
        crea(page, f"{SITO_FINTO}/estate")
        expect(page).to_have_url(re.compile(r"/app/external/\d+\?msg="))
        expect(page.get_by_text("QR creato")).to_be_visible()
        creato = esterni(db, cantina)[0]
        assert (creato["status"], creato["payload"]["url"]) == ("attiva", f"{SITO_FINTO}/estate")
        assert larghezza_in_piu(nav, page) == 0
    pagina, pubblico = f"/app/external/{creato['id']}", f"{BASE}/d/{creato['slug']}"
    with nav.controllo("/app/external/…", "Scarica PDF per la stampa", "file valido con il QR giusto"):
        nome, dati = scarica(page, page.get_by_role("link", name="Scarica PDF per la stampa", exact=True))
        assert nome.endswith(".pdf") and leggi_file(nav, nome, dati) == pubblico
    with nav.controllo("/app/external/…", "Scarica immagine PNG", "file valido con il QR giusto"):
        nome, dati = scarica(page, page.get_by_role("link", name="Scarica immagine PNG", exact=True))
        assert nome.endswith(".png") and leggi_file(nav, nome, dati) == pubblico
    for nome in ("Prova il QR", pubblico):
        with nav.controllo("/app/external/…", nome, "si apre la destinazione in un'altra scheda"):
            with nav.contesto.expect_page() as nuova:
                page.get_by_role("link", name=nome, exact=True).click()
            expect(nuova.value.get_by_role("heading", level=1)).to_have_text("Listino /estate")
            nuova.value.close()
    with nav.controllo("/app/external/…", "Salva la nuova destinazione", "indirizzo non valido: avviso e destinazione invariata"):
        page.get_by_label("Dove porta il QR").fill("ftp://listino")
        page.get_by_role("button", name="Salva la nuova destinazione", exact=True).click()
        expect(page.get_by_role("alert")).to_contain_text("Indirizzo non valido")
        assert riga(db, creato["id"])["payload"]["url"] == f"{SITO_FINTO}/estate"
    with nav.controllo("/app/external/…", "Salva la nuova destinazione", "lo stesso QR porta al nuovo indirizzo"):
        page.get_by_label("Dove porta il QR").fill(f"{SITO_FINTO}/inverno")
        page.get_by_role("button", name="Salva la nuova destinazione", exact=True).click()
        expect(page.get_by_text("Destinazione aggiornata")).to_be_visible()
        telefono = nav.nuovo_contesto().new_page()
        telefono.goto(pubblico)
        expect(telefono.get_by_role("heading", level=1)).to_have_text("Listino /inverno")
    altro = nav.altro_accesso(crea_account(db, "winery"))
    with nav.controllo("/app/external/…", "indirizzo del QR altrui", "accesso negato, destinazione non visibile"):
        nav.ammetti("status of 403")
        altro.goto(pagina)
        expect(altro.get_by_role("heading", level=1)).to_have_text("Accesso non consentito")
        expect(altro.get_by_text("inverno")).to_have_count(0)


def pulsante_in_alto(page, nome):
    return page.locator(".topbar-actions").get_by_role("link", name=nome, exact=True)


ARRIVI = {"Crediti": ("/app/billing", "QRFACILE · Crediti e acquisti"), "Dashboard": ("/app/dashboard", "QRFACILE · Dashboard"),
          "Nuovo lotto": ("/app/new-wine", None), "Nuovo QR Link": ("/app/new-external", "QRFACILE")}


def prova_collegamenti_del_qr_link(nav, db, cantina):
    page = nav.page
    entra(nav, cantina)
    crea(page, f"{SITO_FINTO}/estate")
    expect(page.get_by_text("QR creato")).to_be_visible()
    scheda = f"/app/external/{esterni(db, cantina)[0]['id']}"
    for nome in ("Crediti", "Dashboard", "Nuovo lotto"):
        percorso, titolo = ARRIVI[nome]
        with nav.controllo("/app/new-external", nome, f"si apre {percorso}"):
            page.goto("/app/new-external")
            pulsante_in_alto(page, nome).click()
            expect(page).to_have_url(f"{BASE}{percorso}")
            if titolo:
                expect(page).to_have_title(titolo)
            else:
                expect(page.get_by_role("button", name=re.compile("Crea"))).not_to_have_count(0)
    with nav.controllo("/app/new-external", "Torna alla dashboard", "si torna alla dashboard"):
        page.goto("/app/new-external")
        page.get_by_role("link", name="Torna alla dashboard", exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/dashboard")
        expect(page).to_have_title("QRFACILE · Dashboard")
    for nome in ("Nuovo QR Link", "Crediti", "Dashboard"):
        percorso, titolo = ARRIVI[nome]
        with nav.controllo("/app/external/…", nome, f"si apre {percorso}"):
            page.goto(scheda)
            pulsante_in_alto(page, nome).click()
            expect(page).to_have_url(f"{BASE}{percorso}")
            expect(page).to_have_title(titolo)


def prova_qr_link_doppio_clic(nav, db, cantina):
    page = nav.page
    entra(nav, cantina)
    page.goto("/app/new-external")
    with nav.controllo("/app/new-external", "Crea QR Link", "doppio clic con la rete lenta: un solo QR"):
        page.get_by_label("Indirizzo a cui porta il QR").fill(f"{SITO_FINTO}/estate")
        doppio_invio(page, page.get_by_role("button", name="Crea QR Link", exact=True), "/app/new-external/create")
        expect(page.get_by_text("QR creato")).to_be_visible()
        assert len(esterni(db, cantina)) == 1


def prova_attiva_wine(nav, db):
    page, azienda = nav.page, crea_account(db, "business")
    db.execute("UPDATE users SET display_name='Podere Prova' WHERE id=%s", (azienda["id"],))
    entra(nav, azienda)
    page.goto("/app/modules/wine/activate")
    assert larghezza_in_piu(nav, page) == 0
    with nav.controllo("/app/modules/wine/activate", "Attiva Wine", "nome vuoto: il browser lo segnala", "business"):
        page.get_by_label("Nome della cantina").fill("")
        page.get_by_role("button", name="Attiva Wine", exact=True).click()
        assert page.get_by_label("Nome della cantina").evaluate("e => e.validity.valueMissing")
    with nav.controllo("/app/modules/wine/activate", "Attiva Wine", "nome di soli spazi: avviso e nessuna cantina", "business"):
        page.get_by_label("Nome della cantina").fill("   ")
        page.get_by_role("button", name="Attiva Wine", exact=True).click()
        expect(page.get_by_role("alert")).to_contain_text("Indica il nome della cantina")
        expect(page.get_by_label("Nome della cantina")).to_have_value("Podere Prova")
    with nav.controllo("/app/modules/wine/activate", "Attiva Wine", "doppio clic: una cantina, tre crediti, dashboard aperta", "business"):
        page.get_by_role("button", name="Attiva Wine", exact=True).click(click_count=2)
        expect(page).to_have_url(re.compile("/app/dashboard"))
        cantine = db.execute("SELECT name FROM wineries WHERE owner_user_id=%s", (azienda["id"],)).fetchall()
        crediti = db.execute("SELECT credit_type, delta FROM credit_ledger WHERE user_id=%s", (azienda["id"],)).fetchall()
        assert [c["name"] for c in cantine] == ["Podere Prova"]
        assert [(c["credit_type"], c["delta"]) for c in crediti] == [("wine", 3)]
        assert db.execute("SELECT role FROM users WHERE id=%s", (azienda["id"],)).fetchone()["role"] == "winery"
