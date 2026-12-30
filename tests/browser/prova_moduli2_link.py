"""QR Link acceso per ogni ruolo: condizioni, contenuti, anteprime, file, elenco, registrazione ed errori."""
from __future__ import annotations

import io
import re

import pytest
from ambiente import BASE, SITO_FINTO
from biglietti_comuni import doppio_invio
from moduli2_comuni import RUOLI, al_login, entrato, negata, scade_la_sessione
from PIL import Image
from playwright.sync_api import expect
from prova_link import accetta, modulo_link  # noqa: F401 - accende il modulo
from prova_link_pagine import PAGINE, pdf
from strumenti import leggi_file, leggi_qr, scarica
from strumenti_moduli import attendi, immagine, larghezza_in_piu, riga, righe

pytestmark = pytest.mark.area("moduli2_link")
ELENCO, NUOVO, SCHEDA = "/app/link", "/app/link/new", "/app/link/…"
WIFI = "QR Wi-Fi diretto (si collega da solo, non modificabile)"


def premi(page, nome):
    page.get_by_role("button", name=nome, exact=True).click()


def accetta_se_serve(page, ruolo):
    """L'amministratore non deve accettare le condizioni."""
    if ruolo != "admin":
        accetta(page)


def crea(page, nome="Listino"):
    page.goto(NUOVO)
    page.get_by_label("Nome del QR (lo vedi solo tu)").fill(nome)
    premi(page, "Crea il QR")
    expect(page).to_have_url(re.compile(r"/app/link/\d+$"))
    return int(page.url.rsplit("/", 1)[1])


def salva_indirizzo(page, indirizzo):
    page.get_by_label("Indirizzo a cui porta il QR").fill(indirizzo)
    premi(page, "Usa Link e salva")
    expect(page.get_by_text("Contenuto salvato")).to_be_visible()


def contenuto(db, numero):
    dati = riga(db, numero)["payload"]
    return dati["type"], dati["content"]


@pytest.mark.parametrize("ruolo", ["cantina", "studio", "collaboratore", "admin"])
def prova_m2_link_condizioni_e_pubblicazione(nav, db, ruolo):
    page = nav.page
    account = entrato(nav, db, ruolo)
    page.goto(ELENCO)
    if ruolo == "admin":
        with nav.controllo(ELENCO, "condizioni d'uso", "l'amministratore vede subito i passi per il primo QR", ruolo):
            expect(page.get_by_text("Il tuo primo QR in 3 passi")).to_be_visible()
            expect(page.locator("#link-accept")).to_have_count(0)
    else:
        for nome, (percorso, titolo) in PAGINE.items():
            with nav.controllo(ELENCO, nome, f"si apre {percorso} in un'altra scheda", ruolo, destinazione=percorso):
                with nav.contesto.expect_page() as nuova:
                    page.locator("#main-content").get_by_role("link", name=nome, exact=True).click()
                expect(nuova.value).to_have_url(f"{BASE}{percorso}")
                expect(nuova.value).to_have_title(titolo)
                nuova.value.close()
        with nav.controllo(ELENCO, "Accetto e continuo", "senza la spunta il browser lo segnala e non si entra", ruolo):
            page.get_by_role("button", name="Accetto e continuo", exact=True).click()
            assert page.locator("#link-accept").evaluate("e => e.validity.valueMissing")
            expect(page.get_by_role("link", name="Crea un QR", exact=True)).to_have_count(0)
        with nav.controllo(ELENCO, "Accetto e continuo", "condizioni accettate e passi per il primo QR", ruolo):
            page.locator("#link-accept").check()
            page.get_by_role("button", name="Accetto e continuo", exact=True).click()
            expect(page.get_by_text("Condizioni accettate")).to_be_visible()
            expect(page.get_by_text("Il tuo primo QR in 3 passi")).to_be_visible()
    with nav.controllo(ELENCO, "Crea un QR", "si apre il modulo del nuovo QR", ruolo):
        page.get_by_role("link", name="Crea un QR", exact=True).click()
        expect(page).to_have_url(f"{BASE}{NUOVO}")
        assert larghezza_in_piu(nav, page) == 0
    with nav.controllo(NUOVO, "Crea il QR", "nome vuoto: il browser lo segnala e non crea nulla", ruolo):
        page.get_by_role("button", name="Crea il QR", exact=True).click()
        assert page.get_by_label("Nome del QR (lo vedi solo tu)").evaluate("e => e.validity.valueMissing")
        assert righe(db, account, "link") == []
    with nav.controllo(NUOVO, "Crea il QR", "QR in bozza con il nome scritto", ruolo):
        page.get_by_label("Nome del QR (lo vedi solo tu)").fill("Listino <estivo>")
        page.get_by_role("button", name="Crea il QR", exact=True).click()
        expect(page).to_have_url(re.compile(r"/app/link/\d+$"))
        creato, = righe(db, account, "link")
        assert (creato["title"], creato["status"]) == ("Listino <estivo>", "bozza")
    numero, pubblico = creato["id"], f"{BASE}/d/{creato['slug']}"
    with nav.controllo(SCHEDA, "Compila il contenuto", "la pagina scorre fino al contenuto da compilare", ruolo, destinazione="#link-edit-link"):
        page.get_by_role("link", name="Compila il contenuto", exact=True).click()
        expect(page).to_have_url(re.compile("#link-edit-link$"))
        expect(page.locator("#link-edit-link")).to_be_in_viewport()
    with nav.controllo(SCHEDA, "Usa Link e salva", "indirizzo non valido: avviso e niente di salvato", ruolo):
        page.get_by_label("Indirizzo a cui porta il QR").fill("ftp://listino")
        page.get_by_role("button", name="Usa Link e salva", exact=True).click()
        expect(page.get_by_role("alert")).to_contain_text("Inserisci un indirizzo web valido")
        assert contenuto(db, numero) == ("link", {})
    with nav.controllo(SCHEDA, "Usa Link e salva", "destinazione salvata", ruolo):
        page.get_by_label("Indirizzo a cui porta il QR").fill(f"{SITO_FINTO}/estate")
        page.get_by_role("button", name="Usa Link e salva", exact=True).click()
        expect(page.get_by_text("Contenuto salvato")).to_be_visible()
        assert contenuto(db, numero)[1]["link"]["url"] == f"{SITO_FINTO}/estate"
    with nav.controllo(SCHEDA, "Apri il link salvato", "si apre la destinazione, il QR resta in bozza", ruolo):
        with nav.contesto.expect_page() as nuova:
            page.get_by_role("link", name="Apri il link salvato", exact=True).click()
        expect(nuova.value.get_by_role("heading", level=1)).to_have_text("Listino /estate")
        assert riga(db, numero)["status"] == "bozza"
        nuova.value.close()
    with nav.controllo(SCHEDA, "Pubblica", "QR attivo", ruolo):
        page.get_by_role("button", name="Pubblica", exact=True).click()
        expect(page.get_by_text("QR pubblicato")).to_be_visible()
        assert riga(db, numero)["status"] == "attiva"
    with nav.controllo(SCHEDA, "Prova il QR", "il QR porta alla destinazione", ruolo):
        with nav.contesto.expect_page() as nuova:
            page.get_by_role("link", name="Prova il QR", exact=True).click()
        expect(nuova.value.get_by_role("heading", level=1)).to_have_text("Listino /estate")
        nuova.value.close()
    for nome in ("Scarica PDF per la stampa", "Scarica PNG", "Scarica SVG"):
        with nav.controllo(SCHEDA, nome, "file valido con il QR giusto", ruolo):
            file, dati = scarica(page, page.get_by_role("link", name=nome, exact=True))
            assert leggi_file(nav, file, dati) == pubblico
    with nav.controllo(SCHEDA, "Salva scelta statistiche", "scelta salvata e zero scansioni", ruolo):
        page.locator("#stats-counts").check()
        page.get_by_role("button", name="Salva scelta statistiche", exact=True).click()
        expect(page.get_by_text("0 scansioni negli ultimi 30 giorni.")).to_be_visible()
        assert riga(db, numero)["stats_level"] == "counts"
    with nav.controllo(SCHEDA, "Metti in bozza", "il QR smette di funzionare", ruolo):
        nav.ammetti("status of 404")
        page.get_by_role("button", name="Metti in bozza", exact=True).click()
        expect(page.get_by_text("QR messo in bozza")).to_be_visible()
        assert nav.nuovo_contesto().new_page().goto(pubblico).status == 404
    with nav.controllo(SCHEDA, "Torna ai miei QR", "elenco con il proprio QR", ruolo):
        page.get_by_role("link", name="Torna ai miei QR", exact=True).click()
        expect(page).to_have_url(f"{BASE}{ELENCO}")
        expect(page.get_by_text("0 scansioni negli ultimi 30 giorni")).to_be_visible()
        assert larghezza_in_piu(nav, page) == 0
    with nav.controllo(ELENCO, "Listino <estivo>", "dal nome si riapre quel QR", ruolo):
        page.get_by_role("link", name="Listino <estivo>", exact=True).click()
        expect(page).to_have_url(f"{BASE}{ELENCO}/{numero}")
        expect(page.get_by_label("Indirizzo a cui porta il QR")).to_have_value(f"{SITO_FINTO}/estate")
    db.execute("UPDATE qr_items SET title='' WHERE id=%s", (numero,))
    page.goto(ELENCO)
    with nav.controllo(ELENCO, "QR senza nome", "un QR senza nome si apre lo stesso", ruolo):
        page.get_by_role("link", name="QR senza nome", exact=True).click()
        expect(page).to_have_url(f"{BASE}{ELENCO}/{numero}")
        expect(page.get_by_role("heading", name="QR senza nome", exact=True)).to_be_visible()


@pytest.mark.parametrize("ruolo", ["cantina", "business", "admin"])
def prova_m2_link_anteprime(nav, db, ruolo):
    """Lo stesso QR in bozza passa da un contenuto all'altro: ogni volta l'anteprima mostra quello giusto."""
    page = nav.page
    entrato(nav, db, ruolo)
    accetta_se_serve(page, ruolo)
    numero = crea(page)
    scheda = f"{BASE}{ELENCO}/{numero}"

    def nuova_scheda(nome):
        with nav.contesto.expect_page() as nuova:
            page.get_by_role("link", name=nome, exact=True).click()
        return nuova.value

    page.locator("#link-edit-minipage").click()
    page.locator("#mp-title").fill("Bar <Centrale>")
    page.locator("#mp-text").fill("Aperti tutti i giorni")
    with nav.controllo(SCHEDA, "Usa Mini-pagina e salva", "testi salvati e anteprima disponibile", ruolo):
        page.get_by_role("button", name="Usa Mini-pagina e salva", exact=True).click()
        expect(page.get_by_role("link", name="Anteprima della mini-pagina", exact=True)).to_be_visible()
        assert contenuto(db, numero)[1]["minipage"]["title"] == "Bar <Centrale>"
    with nav.controllo(SCHEDA, "Anteprima della mini-pagina", "pagina privata con i testi salvati", ruolo):
        anteprima = nuova_scheda("Anteprima della mini-pagina")
        expect(anteprima.get_by_role("heading", level=1)).to_have_text("Bar <Centrale>")
        expect(anteprima.get_by_text("Aperti tutti i giorni")).to_be_visible()
    with nav.controllo("/app/link/…/preview", "Torna alla bozza", "dall'anteprima si torna al QR", ruolo):
        anteprima.get_by_role("link", name="Torna alla bozza", exact=True).click()
        expect(anteprima).to_have_url(scheda)
        expect(anteprima.locator("#mp-title")).to_have_value("Bar <Centrale>")
        anteprima.close()

    page.locator("#link-edit-gallery").click()
    page.locator('[name="gallery_title"]').fill("La sala")
    page.locator("#gl-image-1").set_input_files({"name": "sala.jpg", "mimeType": "image/jpeg", "buffer": immagine("JPEG")})
    premi(page, "Usa Galleria foto e video e salva")
    expect(page.get_by_role("link", name="Anteprima della galleria", exact=True)).to_be_visible()
    with nav.controllo(SCHEDA, "Anteprima della galleria", "pagina privata con la foto caricata", ruolo):
        anteprima = nuova_scheda("Anteprima della galleria")
        expect(anteprima).to_have_url(f"{scheda}/preview/gallery")
        expect(anteprima.get_by_role("heading", level=1)).to_have_text("La sala")
        attendi(anteprima, lambda: anteprima.locator("img").evaluate_all("i => i.length === 1 && i[0].naturalWidth > 0"), "foto non visibile")
        assert larghezza_in_piu(nav, anteprima) == 0
    with nav.controllo("/app/link/…/preview/gallery", "Torna alla bozza", "dalla galleria si torna al QR", ruolo):
        anteprima.get_by_role("link", name="Torna alla bozza", exact=True).click()
        expect(anteprima).to_have_url(scheda)
        expect(anteprima.locator('[name="gallery_title"]')).to_have_value("La sala")
        anteprima.close()

    documento = pdf()
    page.locator("#link-edit-pdf").click()
    page.locator("#pdf-file").set_input_files({"name": "listino.pdf", "mimeType": "application/pdf", "buffer": documento})
    premi(page, "Usa PDF e salva")
    expect(page.get_by_role("link", name="Anteprima del PDF", exact=True)).to_be_visible()
    with nav.controllo(SCHEDA, "Anteprima del PDF", "si apre il PDF caricato", ruolo):
        with nav.contesto.expect_event("response", lambda r: r.url.endswith("/preview.pdf")) as risposta:
            page.get_by_role("link", name="Anteprima del PDF", exact=True).click()
        assert risposta.value.headers["content-type"].startswith("application/pdf")
        corpo = nav.contesto.request.get(f"{scheda}/preview.pdf").body()
        assert corpo == documento

    page.locator("#link-edit-wifi").click()
    page.locator('[name="wifi_ssid"]').fill("Ospiti")
    page.locator('[name="wifi_password"]').fill("benvenuti2027")
    premi(page, "Usa Wi-Fi e salva")
    expect(page.get_by_role("link", name=WIFI, exact=True)).to_be_visible()
    with nav.controllo(SCHEDA, WIFI, "QR con rete e password scritte", ruolo):
        nome, dati = scarica(page, page.get_by_role("link", name=WIFI, exact=True))
        letto = leggi_qr(Image.open(io.BytesIO(dati)))
        assert nome.endswith(".png") and "S:Ospiti;" in letto and "P:benvenuti2027;" in letto


@pytest.mark.parametrize("ruolo", ["cantina", "business", "admin"])
def prova_m2_link_contenuto_non_piu_disponibile(nav, db, ruolo):
    """Un QR salvato con un tipo che l'app non conosce porta all'elenco di tutti i contenuti."""
    page = nav.page
    entrato(nav, db, ruolo)
    accetta_se_serve(page, ruolo)
    numero = crea(page)
    db.execute("UPDATE qr_items SET payload=jsonb_set(payload, '{type}', '\"vecchio\"') WHERE id=%s", (numero,))
    page.reload()
    with nav.controllo(SCHEDA, "Compila il contenuto", "la pagina scorre fino a tutti i contenuti da scegliere", ruolo, destinazione="#link-contents"):
        page.get_by_role("link", name="Compila il contenuto", exact=True).click()
        expect(page).to_have_url(re.compile("#link-contents$"))
        expect(page.get_by_role("heading", name="Cosa apre il QR", exact=True)).to_be_in_viewport()
    with nav.controllo(SCHEDA, "Usa Link e salva", "scelto un contenuto nuovo, il QR si può pubblicare", ruolo):
        page.locator("#link-edit-link").click()
        page.get_by_label("Indirizzo a cui porta il QR").fill(f"{SITO_FINTO}/nuovo")
        page.get_by_role("button", name="Usa Link e salva", exact=True).click()
        expect(page.get_by_role("button", name="Pubblica", exact=True)).to_be_visible()
        tipo, contenuti = contenuto(db, numero)
        assert tipo == "link" and contenuti["link"]["url"] == f"{SITO_FINTO}/nuovo"


# «Accedi» premuto da chi e' gia' entrato: si apre la sua area.
# Chi e' gia' entrato non trova il modulo: legge quale account e' aperto.
ACCEDI = {"visitatore": "QRFACILE · Accedi", **dict.fromkeys(RUOLI, "QRFACILE · Sei già collegato")}


def prova_m2_link_registrazione_da_ogni_ruolo(nav, db):
    """La pagina di registrazione aperta anche da chi e' gia' entrato."""
    pagine = {"visitatore": nav.page}
    for ruolo in RUOLI:
        pagine[ruolo] = nav.nuovo_contesto().new_page()
        entrato(nav, db, ruolo, pagine[ruolo])
    for ruolo, page in pagine.items():
        page.goto("/register-business")
        for nome, (percorso, titolo) in PAGINE.items():
            with nav.controllo("/register-business", nome, f"si apre {percorso} in un'altra scheda", ruolo, destinazione=percorso):
                with page.context.expect_page() as nuova:
                    page.locator("#main-content").get_by_role("link", name=nome, exact=True).click()
                expect(nuova.value).to_have_url(f"{BASE}{percorso}")
                expect(nuova.value).to_have_title(titolo)
                nuova.value.close()
        for nome, percorso, titolo in (("Registrati come cantina", "/register-winery", "QRFACILE · Registrazione Cantina"),
                                       ("Accedi", "/login", ACCEDI[ruolo])):
            page.goto("/register-business")
            with nav.controllo("/register-business", nome, f"si apre {percorso}", ruolo, destinazione=percorso):
                page.get_by_role("link", name=nome, exact=True).click()
                expect(page).to_have_url(f"{BASE}{percorso}")
                expect(page).to_have_title(titolo)


def prova_m2_link_doppio_clic_e_indietro(nav, db):
    page = nav.page
    entrato(nav, db, "business")
    accetta(page)
    numero = crea(page)
    percorso = f"{ELENCO}/{numero}"
    with nav.controllo(SCHEDA, "Usa Link e salva", "doppio clic con la rete lenta: salvato, nessuna pagina d'errore", "business"):
        page.get_by_label("Indirizzo a cui porta il QR").fill(f"{SITO_FINTO}/estate")
        doppio_invio(page, page.get_by_role("button", name="Usa Link e salva", exact=True), f"{percorso}/content")
        expect(page.get_by_text("Contenuto salvato")).to_be_visible()
        assert contenuto(db, numero)[1]["link"]["url"] == f"{SITO_FINTO}/estate"
    for nome, messaggio, stato in (("Pubblica", "QR pubblicato", "attiva"), ("Metti in bozza", "QR messo in bozza", "bozza")):
        with nav.controllo(SCHEDA, nome, "doppio clic con la rete lenta: stato giusto, nessuna pagina d'errore", "business"):
            doppio_invio(page, page.get_by_role("button", name=nome, exact=True), f"{percorso}/status")
            expect(page.get_by_text(messaggio)).to_be_visible()
            assert riga(db, numero)["status"] == stato
    with nav.controllo(SCHEDA, "Torna ai miei QR", "dal tasto Indietro la scheda mostra lo stato vero", "business"):
        page.get_by_role("link", name="Torna ai miei QR", exact=True).click()
        expect(page).to_have_url(f"{BASE}{ELENCO}")
        page.go_back()
        expect(page.get_by_role("button", name="Pubblica", exact=True)).to_be_visible()


def prova_m2_link_sessione_scaduta_e_permessi(nav, db):
    page = nav.page
    azienda = entrato(nav, db, "business")
    accetta(page)
    numero = crea(page, "Listino riservato")
    salva_indirizzo(page, f"{SITO_FINTO}/estate")
    altra = nav.nuovo_contesto().new_page()
    with nav.controllo(SCHEDA, "indirizzo senza accesso", "si chiede di entrare", "visitatore"):
        altra.goto(f"{ELENCO}/{numero}")
        al_login(altra)
    entrato(nav, db, "cantina", altra)
    with nav.controllo(SCHEDA, "QR di un altro account", "la scheda e i file non si aprono", "cantina"):
        nav.ammetti("status of 403")
        for indirizzo in (f"{numero}", f"{numero}/qr.png"):
            altra.goto(f"{ELENCO}/{indirizzo}")
            negata(altra)
            expect(altra.get_by_text("Listino riservato")).to_have_count(0)
    scade_la_sessione(db, azienda)
    with nav.controllo(SCHEDA, "Pubblica", "sessione scaduta: si torna al login e il QR resta in bozza", "business"):
        page.get_by_role("button", name="Pubblica", exact=True).click()
        expect(page).to_have_url(re.compile("/login"))
        assert riga(db, numero)["status"] == "bozza"
    nav.entra(azienda["email"], azienda["parola"])
    expect(page).to_have_url(re.compile("/app/"))
    page.goto(NUOVO)
    scade_la_sessione(db, azienda)
    with nav.controllo(NUOVO, "Crea il QR", "sessione scaduta: si torna al login e nessun QR nuovo", "business"):
        page.get_by_label("Nome del QR (lo vedi solo tu)").fill("Non deve arrivare")
        page.get_by_role("button", name="Crea il QR", exact=True).click()
        expect(page).to_have_url(re.compile("/login"))
        assert [r["id"] for r in righe(db, azienda, "link")] == [numero]
