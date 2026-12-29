"""Cantina: invio del QR alla tipografia e stampa GS1, con ritorni, secondi invii ed errori. Posta finta, nessun sito vero."""
from __future__ import annotations

import re

import pytest
from aiuti_cantina import chiudi_sessioni, sessione_scaduta
from aiuti_etichette import EXPORT, PRIMO_VINO, RICERCA, SCHEDA, collegamento_a, entra, prepara, testo_pagina  # noqa: F401
from ambiente import BASE, VINO
from playwright.sync_api import expect
from prova_stampa_gs1 import STAMPA, app, lotto  # noqa: F401 - app con la stampa GS1 accesa e lotto con l'EAN
from sito import siti_esterni
from strumenti import vino

pytestmark = pytest.mark.area("cantina_stampa")
INVIO = "/app/print/send"


def spedisci(page, email):
    page.get_by_label("Email tipografia").fill(email)
    page.get_by_role("button", name="Invia", exact=True).click()
    expect(page.get_by_role("status")).to_contain_text("Email inviata alla tipografia")


# ------------------------------------------------------------------ invio alla tipografia


def prova_invio_senza_etichetta(nav, cantina, prepara):  # noqa: F811
    dati, page = prepara("bozza"), nav.page
    entra(nav, cantina)
    page.goto(INVIO)
    expect(page.get_by_role("button", name="Invia", exact=True)).to_have_count(0)
    with nav.controllo(INVIO, "Cerca un’etichetta", "si apre la ricerca con le etichette della cantina"):
        page.get_by_role("link", name="Cerca un’etichetta", exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/labels/search")
        expect(testo_pagina(page)).to_contain_text(RICERCA)
        expect(page.locator(f'a[href="/app/label/{dati["l"]}"]').first).to_be_visible()


@pytest.mark.parametrize("ritorno,arrivo,testo", [
    ("/app/labels/search", "/app/labels/search", RICERCA), ("/app/wine/{w}", "/app/wine/{w}", SCHEDA),
    ("", "/app/dashboard", PRIMO_VINO), ("https://altrove.example.test/", "/app/dashboard", PRIMO_VINO),
], ids=["dalla-ricerca", "dal-vino", "senza-ritorno", "ritorno-non-valido"])
def prova_ritorni_dall_invio(nav, posta, cantina, prepara, ritorno, arrivo, testo):  # noqa: F811
    dati, page, email = prepara("bozza"), nav.page, f"ritorno-{cantina['codice']}@example.test"
    arrivo, casa = arrivo.format(**dati), f"{INVIO}?slug={dati['slug']}" + (f"&back={ritorno.format(**dati)}" if ritorno else "")
    entra(nav, cantina)
    page.goto(casa)
    with nav.controllo(INVIO, "Indietro", f"si torna a {arrivo} senza spedire nulla", destinazione="{back}"):
        page.get_by_label("Email tipografia").fill(email)
        page.locator(".topbar-actions").get_by_role("link", name="Indietro", exact=True).click()
        expect(page).to_have_url(BASE + arrivo)
        expect(testo_pagina(page)).to_contain_text(testo, use_inner_text=True, ignore_case=True)
        assert posta.per(email) == []
    page.goto(casa)
    spedisci(page, email)
    with nav.controllo(INVIO, "Torna indietro", f"dopo l'invio si torna a {arrivo}", destinazione="{back}"):
        page.get_by_role("link", name="Torna indietro", exact=True).click()
        expect(page).to_have_url(BASE + arrivo)
        expect(testo_pagina(page)).to_contain_text(testo, use_inner_text=True, ignore_case=True)
        assert len(posta.per(email)) == 1


def prova_invia_di_nuovo(nav, posta, cantina, prepara):  # noqa: F811
    dati, page = prepara("bozza"), nav.page
    prima, seconda = (f"{n}-{cantina['codice']}@example.test" for n in ("prima", "seconda"))
    entra(nav, cantina)
    page.goto(f"{INVIO}?slug={dati['slug']}&back=/app/labels/search")
    spedisci(page, prima)
    with nav.controllo(INVIO, "ricarica", "ricaricando la conferma non parte una seconda email"):
        page.reload()
        expect(page.get_by_role("link", name="Invia di nuovo", exact=True)).to_be_visible()
        assert len(posta.per(prima)) == 1
    with nav.controllo(INVIO, "Invia di nuovo", "si riapre il modulo della stessa etichetta, vuoto e senza aver spedito nulla"):
        page.get_by_role("link", name="Invia di nuovo", exact=True).click()
        expect(page.get_by_label("Codice pagina")).to_have_value(dati["slug"])
        expect(page.get_by_label("Email tipografia")).to_have_value("")
        assert len(posta.per(prima)) == 1
    with nav.controllo(INVIO, "Invia", "il secondo invio arriva solo al nuovo indirizzo e ricorda da dove si era partiti"):
        spedisci(page, seconda)
        assert len(posta.attendi(seconda)) == 1 and len(posta.per(prima)) == 1
        expect(page.get_by_role("link", name="Torna indietro", exact=True)).to_have_attribute("href", "/app/labels/search")


def prova_dashboard_dall_invio(nav, db, cantina, prepara):  # noqa: F811
    dati, page = prepara("bozza"), nav.page
    casa = f"{INVIO}?slug={dati['slug']}"
    entra(nav, cantina)
    page.goto(casa)
    with nav.controllo(INVIO, "Dashboard", "si apre il cruscotto della cantina", destinazione="/app/dashboard"):
        page.locator(".topbar-actions").get_by_role("link", name="Dashboard", exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/dashboard")
        expect(testo_pagina(page)).to_contain_text(PRIMO_VINO)
    page.go_back()
    with nav.controllo(INVIO, "Dashboard", "con la sessione scaduta chiede di entrare di nuovo", destinazione="/app/dashboard"):
        chiudi_sessioni(db, cantina)
        page.locator(".topbar-actions").get_by_role("link", name="Dashboard", exact=True).click()
        expect(page).to_have_url(re.compile("/login"))
        sessione_scaduta(page)


def prova_invio_chiuso_agli_altri(nav, cantina, nuovo_studio, prepara):  # noqa: F811
    dati, page = prepara("bozza"), nav.page
    entra(nav, nuovo_studio())
    nav.ammetti("403")
    with nav.controllo(INVIO, "permesso mancante", "uno studio non collegato non può inviare il QR della cantina", "studio"):
        assert page.goto(f"{INVIO}?slug={dati['slug']}").status == 403
        expect(page.get_by_role("button", name="Invia", exact=True)).to_have_count(0)
        expect(testo_pagina(page)).not_to_contain_text(cantina["nome"])


def prova_salto_all_invio_dei_file(nav, cantina, prepara):  # noqa: F811
    dati, page = prepara("pubblicato"), nav.page
    casa = f"/app/wine/{dati['w']}/export"
    entra(nav, cantina)
    page.goto(casa)
    campo = page.get_by_label("Email destinatario")
    with nav.controllo("/app/wine/…/export", "Invialo per email alla tipografia", "porta al modulo di invio, che senza indirizzo non spedisce",
                       destinazione="#invio-tipografia"):
        collegamento_a(page, "Invialo per email alla tipografia", "#invio-tipografia").click()
        expect(page).to_have_url(f"{BASE}{casa}#invio-tipografia")
        expect(campo).to_be_in_viewport()
        page.get_by_role("button", name="Invia alla tipografia", exact=True).press("Enter")
        assert campo.evaluate("e => e.validity.valueMissing")
        expect(testo_pagina(page)).to_contain_text(EXPORT)


# ------------------------------------------------------------------ stampa GS1


def prova_accedi_a_codifico(nav, cantina, lotto):  # noqa: F811
    page = nav.page
    siti_esterni(nav)
    entra(nav, cantina)
    page.goto("/app/wine-formats")
    with nav.controllo("/app/wine-formats", "Accedi a Codifico", "porta al sito di GS1 Italy e con Indietro si ritorna ai formati",
                       destinazione="https://codifico.gs1it.org/"):
        page.get_by_role("link", name="Accedi a Codifico", exact=True).click()
        expect(page).to_have_url("https://codifico.gs1it.org/")
        expect(page).to_have_title("Sito esterno finto")
        page.go_back()
        expect(page.get_by_role("heading", name="Formati ed EAN")).to_be_visible()


def prova_stampa_dell_anteprima(nav, cantina, lotto):  # noqa: F811
    page = nav.page
    entra(nav, cantina)
    page.goto(lotto["stampa"])
    page.locator("#print-copies").fill("3")
    page.get_by_role("button", name="Anteprima e stampa").click()
    expect(page.get_by_role("heading", name="Anteprima di stampa")).to_be_visible()
    page.evaluate("() => { window.stampe = 0; window.print = () => { window.stampe += 1; }; }")
    pulsante = page.get_by_role("button", name="Stampa", exact=True)
    with nav.controllo("/app/wine/…/stampa/file", "Stampa", "si apre la stampa del browser e la pagina resta pronta per rifarla"):
        pulsante.click()
        assert page.evaluate("window.stampe") == 1
        expect(page.get_by_alt_text("Etichetta")).to_have_count(3)
    with nav.controllo("/app/wine/…/stampa/file", "foglio stampato", "sul rotolo vanno solo le etichette, una per pagina, senza titolo e pulsante"):
        page.emulate_media(media="print")
        expect(pulsante).to_be_hidden()
        expect(page.get_by_alt_text("Etichetta").first).to_be_visible()
        assert page.get_by_alt_text("Etichetta").evaluate_all("es => es.map(e => getComputedStyle(e).breakAfter)") == ["page", "page", "auto"]


def prova_etichetta_pubblicata_dalla_stampa(nav, db, cantina, lotto):  # noqa: F811
    page = nav.page
    entra(nav, cantina)
    page.goto(lotto["stampa"])
    with nav.controllo("/app/wine/…/stampa", "Apri l’etichetta pubblicata", "si apre l'indirizzo stampato nel QR, leggibile anche senza accesso",
                       destinazione="{url}"):
        page.get_by_role("link", name="Apri l’etichetta pubblicata", exact=True).click()
        expect(page).to_have_url(re.compile(f"^{re.escape(BASE)}/(01/0{lotto['ean']}/10/L01|e/{lotto['slug']})"))
        expect(page.get_by_role("heading", level=1)).to_have_text(VINO)
        fuori = nav.nuovo_contesto().new_page()
        fuori.goto(lotto["url"])
        expect(fuori.get_by_role("heading", level=1)).to_have_text(VINO)
    nav.ammetti("409")
    with nav.controllo("/app/wine/…/stampa", "vino tolto dalla pubblicazione", "la stampa si ferma e dice che cosa serve"):
        db.execute("UPDATE qr_items SET status='bozza' WHERE id=%s", (vino(db, lotto["w"])["qr_item_id"],))
        assert page.goto(lotto["stampa"]).status == 409
        # Questa prova la usano anche studio e collaboratore: a loro si dice chi pubblica.
        aiuta = page.locator(".sidebarUserRole").inner_text().strip().lower() in ("studio grafico", "collaboratore")
        detto, altrui = ("lo pubblica la cantina", "Prima pubblica questo lotto")[::1 if aiuta else -1]
        expect(testo_pagina(page)).to_contain_text(detto)
        expect(testo_pagina(page)).not_to_contain_text(altrui)
        expect(page.get_by_role("link", name="Apri l’etichetta pubblicata")).to_have_count(0)
