"""QR Link di prima dei moduli (modulo Link spento): amministratore, studio, collaboratore ed errori."""
from __future__ import annotations

import re

import pytest
from ambiente import BASE, SITO_FINTO
from biglietti_comuni import doppio_invio
from moduli2_comuni import al_login, entrato, negata, scade_la_sessione
from playwright.sync_api import expect
from strumenti import leggi_file, scarica
from strumenti_moduli import larghezza_in_piu, riga

pytestmark = pytest.mark.area("moduli2_link_esterno")
NUOVO, SCHEDA = "/app/new-external", "/app/external/…"
# Destinazione come scritta nella matrice: qui l'indirizzo pubblico dell'app e' sempre impostato.
PUBBLICO = "{str(getattr(request.app.state, 'app_base_url', '') or '').rstrip('/')}/d/{r.get('slug')}"


def crea(page, indirizzo=f"{SITO_FINTO}/estate"):
    page.goto(NUOVO)
    page.get_by_label("Indirizzo a cui porta il QR").fill(indirizzo)
    page.get_by_role("button", name="Crea QR Link", exact=True).click()
    expect(page).to_have_url(re.compile(r"/app/external/\d+\?msg="))
    return int(re.search(r"/external/(\d+)", page.url).group(1))


def quanti(db, account):
    return db.execute("SELECT count(*) AS n FROM qr_items WHERE owner_user_id=%s", (account["id"],)).fetchone()["n"]


@pytest.mark.parametrize("ruolo", ["cantina", "studio", "collaboratore", "admin"])
def prova_m2_esterno_completo(nav, db, ruolo):
    page = nav.page
    account = entrato(nav, db, ruolo)
    page.goto(NUOVO)
    with nav.controllo(NUOVO, "Crea QR Link", "indirizzo non valido: avviso e nessun QR", ruolo):
        page.get_by_label("Indirizzo a cui porta il QR").fill("listino senza indirizzo")
        page.get_by_role("button", name="Crea QR Link", exact=True).click()
        expect(page.get_by_role("alert")).to_contain_text("Indirizzo non valido")
        assert quanti(db, account) == 0
    with nav.controllo(NUOVO, "Crea QR Link", "QR attivo con la destinazione scritta", ruolo):
        page.get_by_label("Indirizzo a cui porta il QR").fill(f"{SITO_FINTO}/estate")
        page.get_by_role("button", name="Crea QR Link", exact=True).click()
        expect(page.get_by_text("QR creato")).to_be_visible()
        assert quanti(db, account) == 1 and larghezza_in_piu(nav, page) == 0
    numero = int(re.search(r"/external/(\d+)", page.url).group(1))
    pubblico = f"{BASE}/d/{riga(db, numero)['slug']}"
    for nome in ("Prova il QR", pubblico):
        with nav.controllo(SCHEDA, nome, "si apre la destinazione in un'altra scheda", ruolo, destinazione=PUBBLICO):
            with nav.contesto.expect_page() as nuova:
                page.get_by_role("link", name=nome, exact=True).click()
            expect(nuova.value.get_by_role("heading", level=1)).to_have_text("Listino /estate")
            nuova.value.close()
    for nome in ("Scarica PDF per la stampa", "Scarica immagine PNG"):
        with nav.controllo(SCHEDA, nome, "file valido con il QR giusto", ruolo):
            file, dati = scarica(page, page.get_by_role("link", name=nome, exact=True))
            assert leggi_file(nav, file, dati) == pubblico
    with nav.controllo(SCHEDA, "Salva la nuova destinazione", "indirizzo non valido: avviso e destinazione invariata", ruolo):
        page.get_by_label("Dove porta il QR").fill("ftp://listino")
        page.get_by_role("button", name="Salva la nuova destinazione", exact=True).click()
        expect(page.get_by_role("alert")).to_contain_text("Indirizzo non valido")
        assert riga(db, numero)["payload"]["url"] == f"{SITO_FINTO}/estate"
    with nav.controllo(SCHEDA, "Salva la nuova destinazione", "doppio clic con la rete lenta: lo stesso QR porta al nuovo indirizzo", ruolo):
        page.get_by_label("Dove porta il QR").fill(f"{SITO_FINTO}/inverno")
        doppio_invio(page, page.get_by_role("button", name="Salva la nuova destinazione", exact=True), f"/app/external/{numero}/target")
        expect(page.get_by_text("Destinazione aggiornata")).to_be_visible()
        telefono = nav.nuovo_contesto().new_page()
        telefono.goto(pubblico)
        expect(telefono.get_by_role("heading", level=1)).to_have_text("Listino /inverno")
    with nav.controllo(SCHEDA, "Nuovo QR Link", "modulo vuoto; il tasto Indietro riapre il QR con l'indirizzo nuovo", ruolo):
        page.locator(".topbar-actions").get_by_role("link", name="Nuovo QR Link", exact=True).click()
        expect(page).to_have_url(f"{BASE}{NUOVO}")
        expect(page.get_by_label("Indirizzo a cui porta il QR")).to_have_value("")
        page.go_back()
        expect(page.get_by_label("Dove porta il QR")).to_have_value(f"{SITO_FINTO}/inverno")


def prova_m2_esterno_collegamenti_admin(nav, db):
    page = nav.page
    entrato(nav, db, "admin")
    scheda = f"/app/external/{crea(page)}"
    for partenza, pagina in ((NUOVO, NUOVO), (scheda, SCHEDA)):
        for nome, percorso, titolo in (("Crediti", "/app/billing", "QRFACILE · Crediti e acquisti"),
                                       ("Dashboard", "/app/dashboard", "QRFACILE · Dashboard")):
            page.goto(partenza)
            with nav.controllo(pagina, nome, f"si apre {percorso}", "admin"):
                page.locator(".topbar-actions").get_by_role("link", name=nome, exact=True).click()
                expect(page).to_have_url(f"{BASE}{percorso}")
                expect(page).to_have_title(titolo)
    page.goto(NUOVO)
    with nav.controllo(NUOVO, "Torna alla dashboard", "si torna alla dashboard", "admin"):
        page.get_by_role("link", name="Torna alla dashboard", exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/dashboard")
        expect(page).to_have_title("QRFACILE · Dashboard")


def prova_m2_esterno_permessi_e_sessione(nav, db):
    page = nav.page
    cantina = entrato(nav, db, "cantina")
    numero = crea(page)
    scheda = f"/app/external/{numero}"
    aiuto, altra, ospite = (nav.nuovo_contesto().new_page() for _ in range(3))
    entrato(nav, db, "admin", aiuto)
    aiuto.goto(scheda)
    with nav.controllo(SCHEDA, "Salva la nuova destinazione", "l'amministratore corregge il QR di un cliente, che resta del cliente", "admin"):
        aiuto.get_by_label("Dove porta il QR").fill(f"{SITO_FINTO}/corretto")
        aiuto.get_by_role("button", name="Salva la nuova destinazione", exact=True).click()
        expect(aiuto.get_by_text("Destinazione aggiornata")).to_be_visible()
        assert (riga(db, numero)["payload"]["url"], riga(db, numero)["owner_user_id"]) == (f"{SITO_FINTO}/corretto", cantina["id"])
    entrato(nav, db, "business", altra)
    nav.ammetti("status of 403")
    for indirizzo, pagina in ((scheda, SCHEDA), (NUOVO, NUOVO)):
        with nav.controllo(pagina, "indirizzo aperto da un account azienda", "accesso negato con una spiegazione", "business"):
            altra.goto(indirizzo)
            negata(altra)
            expect(altra.get_by_text("corretto")).to_have_count(0)
        with nav.controllo(pagina, "indirizzo senza accesso", "si chiede di entrare", "visitatore"):
            ospite.goto(indirizzo)
            al_login(ospite)
    page.goto(scheda)
    scade_la_sessione(db, cantina)
    with nav.controllo(SCHEDA, "Salva la nuova destinazione", "sessione scaduta: si torna al login e il QR non cambia", "cantina"):
        page.get_by_label("Dove porta il QR").fill(f"{SITO_FINTO}/perso")
        page.get_by_role("button", name="Salva la nuova destinazione", exact=True).click()
        expect(page).to_have_url(re.compile("/login"))
        assert riga(db, numero)["payload"]["url"] == f"{SITO_FINTO}/corretto"
