"""Controllo finale e storico delle verifiche: una riga per dato, date italiane, parole semplici. 390 px e desktop, cantina e studio."""
from __future__ import annotations

import json
import re
from zoneinfo import ZoneInfo

import pytest
from aiuti_etichette import DATI, RIGA_NUTRIZIONE, Errori, arrivo, collegamento_a, prepara, testo_pagina  # noqa: F401 - prepara e' una fixture
from ambiente import BASE, VINO
from area_g7_ruoli_b_comuni import al_lavoro  # noqa: F401 - al_lavoro e' una fixture
from area_g8_aspetto_scatti import scatta
from playwright.sync_api import expect
from prova_primo_qr import compila_nutrizione
from strumenti import scarica, vino

pytestmark = pytest.mark.area("g9_dati")
RUOLI = ("cantina", "studio")
CONTROLLO, COMPILA = "/app/wine/…/review", "/app/wine/…/compliance"
STORICO, DETTAGLIO = "/app/wine/…/compliance-replays", "/app/compliance-replays/…"
PIANO = "/app/wine/…/compliance-advisor"
SALVA = "Salva verifica corrente nello storico"


def senza_scorrere(page):
    page.wait_for_load_state()  # senza lo stile la larghezza non vale
    assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")


def tabella_tutta_in_vista(page, tabella):
    """Ogni cella sta dentro lo schermo e la tabella non si scorre di lato."""
    larga = page.evaluate("document.documentElement.clientWidth")
    celle = page.locator(f"{tabella} tbody td").all()
    assert celle
    for cella in celle:
        r = cella.bounding_box()
        assert r and r["x"] >= 0 and r["x"] + r["width"] <= larga, (cella.inner_text(), r, larga)
    assert page.locator(tabella).evaluate("e => e.scrollWidth <= e.clientWidth + 1")


def righe(page):
    return page.locator("main .card ul li > a")


@pytest.mark.parametrize("ruolo", RUOLI)
def prova_g9_valori_nutrizionali_una_riga(nav, db, al_lavoro, ruolo):  # noqa: F811
    dati, page = al_lavoro(ruolo, "completo"), nav.page
    w = dati["w"]
    db.execute("DELETE FROM wine_nutrition WHERE wine_id=%s", (w,))
    page.goto(f"/app/wine/{w}/review")
    with Errori() as errori:
        scatta(nav, errori, ruolo, "controllo-finale")
    expect(righe(page)).to_have_count(1)
    expect(page.get_by_text("Prima di pubblicare completa: valori nutrizionali.", exact=True)).to_be_visible()
    senza_scorrere(page)
    for elemento, destinazione in ((RIGA_NUTRIZIONE, "{links[item['step']]}"), ("Completa i dati", "{step_links(wine_id)[problems[0]['step']]}")):
        with nav.controllo(CONTROLLO, elemento, "si aprono i valori nutrizionali", ruolo, destinazione):
            page.goto(f"/app/wine/{w}/review")
            page.get_by_role("link", name=elemento, exact=True).first.click()
            expect(page).to_have_url(arrivo(f"/app/wine/{w}/compliance#nutrizione"))
            expect(page.locator("#nutrition-salt")).to_be_visible()
            expect(page.locator(".qrfScoreBig")).to_have_text("Manca 1 dato obbligatorio")
    compila_nutrizione(page)
    with nav.controllo(COMPILA, "Salva", "scritti i valori, la riga del controllo finale sparisce", ruolo):
        page.get_by_role("button", name="Salva", exact=True).click()
        expect(page.get_by_text("Dati salvati correttamente")).to_be_visible()
        page.goto(f"/app/wine/{w}/review")
        expect(page.get_by_text("Tutti i dati obbligatori sono presenti").first).to_be_visible()
        expect(righe(page)).to_have_count(0)
    if ruolo == "cantina":
        with nav.controllo(CONTROLLO, "Pubblica etichetta", "il server pubblica davvero", ruolo):
            page.get_by_role("button", name="Pubblica etichetta").first.click()
            expect(page.get_by_text("Etichetta pubblicata correttamente")).to_be_visible()
            assert vino(db, w)["status"] == "attiva"
    else:
        expect(page.get_by_role("button", name="Pubblica etichetta")).to_have_count(0)


@pytest.mark.parametrize("ruolo", RUOLI)
def prova_g9_ingrediente_senza_nome(nav, db, al_lavoro, ruolo):  # noqa: F811
    dati, page = al_lavoro(ruolo, "completo"), nav.page
    w = dati["w"]
    db.execute("INSERT INTO ingredients_master (name) VALUES ('') ON CONFLICT DO NOTHING")
    db.execute("UPDATE wine_ingredients SET ingredient_id=(SELECT id FROM ingredients_master WHERE name='') WHERE wine_id=%s", (w,))
    page.goto(f"/app/wine/{w}/review")
    expect(page.get_by_role("button", name="Pubblica etichetta")).to_have_count(0)
    with nav.controllo(CONTROLLO, "Ingredienti", "un ingrediente senza nome conta come mancante", ruolo):
        page.get_by_role("link", name="Ingredienti", exact=True).click()
        expect(page).to_have_url(arrivo(f"/app/wine/{w}/compliance#ingredienti"))
        expect(testo_pagina(page)).to_contain_text(DATI)
        expect(page.locator(".complianceHero .complianceStatusChip.todo")).to_have_count(1)
        expect(page.locator(".complianceHero .complianceStatusChip.todo")).to_contain_text("Ingredienti")
    with nav.controllo(COMPILA, "Aggiungi ingrediente", "scritto il nome, il controllo finale non trova più nulla", ruolo):
        page.get_by_role("textbox", name="Aggiungi ingrediente").fill("Uva")
        page.get_by_role("button", name="Aggiungi ingrediente", exact=True).click()
        expect(page.get_by_text("Ingrediente aggiunto")).to_be_visible()
        page.goto(f"/app/wine/{w}/review")
        expect(righe(page)).to_have_count(0)


@pytest.mark.parametrize("ruolo", RUOLI)
def prova_g9_storico(nav, db, al_lavoro, ruolo):  # noqa: F811
    dati, page = al_lavoro(ruolo, "bozza"), nav.page
    w = dati["w"]
    page.goto(f"/app/wine/{w}/compliance-replays")
    with nav.controllo(STORICO, SALVA, "la verifica entra nell'elenco con data italiana e completezza", ruolo):
        page.get_by_role("button", name=SALVA).click()
        expect(page.get_by_text("Verifica salvata nello storico")).to_be_visible()
        riga = db.execute("SELECT replay_id::text AS id, created_at, score FROM wine_compliance_replays WHERE wine_id=%s", (w,)).fetchall()
        assert len(riga) == 1
        codice, data = riga[0]["id"], riga[0]["created_at"].astimezone(ZoneInfo("Europe/Rome")).strftime("%d/%m/%Y alle %H:%M")
        celle = page.locator(".rpTable tbody td")
        expect(celle.nth(0)).to_have_text(data)
        expect(celle.nth(1)).to_have_text(f"{riga[0]['score']}/100")
        expect(page.locator(".rpTable th").nth(1)).to_have_text("Completezza")
        expect(testo_pagina(page)).to_contain_text(VINO)
        with Errori() as errori:
            scatta(nav, errori, ruolo, "storico")
        assert not re.search("Score|Hash|Replay", page.locator("main").inner_text(), re.I)
        senza_scorrere(page)
    with nav.controllo(STORICO, "Esporta JSON", "si scarica il file di questa verifica", ruolo):
        nome, contenuto = scarica(page, collegamento_a(page, "Esporta JSON", f"/api/compliance-replays/{codice}/download"))
        assert nome == f"compliance-replay-{codice}.json" and json.loads(contenuto)["wine_id"] == w
    with nav.controllo(STORICO, "Apri dettaglio", "si vede tutto senza scorrere di lato, né la pagina né la tabella", ruolo):
        page.goto(f"/app/wine/{w}/compliance-replays")
        apri = page.get_by_role("link", name="Apri dettaglio", exact=True)
        r = apri.bounding_box()
        assert r["x"] >= 0 and r["x"] + r["width"] <= page.evaluate("document.documentElement.clientWidth") and r["height"] >= 32, r
        tabella_tutta_in_vista(page, ".rpTable")
    with nav.controllo(STORICO, "Dettagli tecnici", "aperti, i codici lunghi restano dentro lo schermo", ruolo):
        page.get_by_text("Dettagli tecnici", exact=True).click()
        expect(page.get_by_text(codice)).to_be_visible()
        with Errori() as errori:
            scatta(nav, errori, ruolo, "storico-aperto")
        tabella_tutta_in_vista(page, ".rpTable")
    with nav.controllo(STORICO, "Apri dettaglio", "la stessa data, leggibile, nel dettaglio e nel report", ruolo):
        page.get_by_role("link", name="Apri dettaglio", exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/compliance-replays/{codice}")
        expect(page.get_by_text(f"Data: {data}")).to_be_visible()
        expect(page.get_by_text(f"Verifica del {data}.")).to_be_visible()
        with Errori() as errori:
            scatta(nav, errori, ruolo, "storico-dettaglio")
        assert "UTC" not in page.locator("main").inner_text()
        senza_scorrere(page)
    with nav.controllo(DETTAGLIO, "Dettagli tecnici", "il codice della verifica compare solo su richiesta", ruolo):
        expect(page.get_by_text(codice)).to_be_hidden()
        page.get_by_text("Dettagli tecnici", exact=True).click()
        expect(page.get_by_text(codice)).to_be_visible()
        with Errori() as errori:
            scatta(nav, errori, ruolo, "storico-dettaglio-aperto")
        senza_scorrere(page)
    with nav.controllo(DETTAGLIO, "Esporta JSON", "anche dal dettaglio si scarica lo stesso file", ruolo):
        nome, contenuto = scarica(page, page.get_by_role("link", name="Esporta JSON", exact=True))
        assert json.loads(contenuto)["replay_id"] == codice


@pytest.mark.parametrize("ruolo", RUOLI)
def prova_g9_piano_in_parole_semplici(nav, al_lavoro, ruolo):  # noqa: F811
    dati, page = al_lavoro(ruolo, "bozza"), nav.page
    w, tecnici = dati["w"], "Dettagli tecnici (per l’assistenza)"
    page.goto(f"/app/wine/{w}")
    with nav.controllo("/app/wine/…", "Piano di correzione", "si apre il piano, senza nomi interni", ruolo):
        collegamento_a(page, "Piano di correzione", f"/app/wine/{w}/compliance-advisor").click()
        expect(page).to_have_url(f"{BASE}/app/wine/{w}/compliance-advisor")
        testo = page.locator("main").inner_text()
        assert not re.search(r"Compliance|Advisor|BLOCKING|HIGH|MEDIUM|QRF-|nutrition|recycle", testo, re.I), testo
        assert "Da correggere" in testo and VINO in testo
        with Errori() as errori:
            scatta(nav, errori, ruolo, "piano")
        # «Azione» dice che cosa fare: si legge senza scorrere la tabella di lato.
        expect(page.locator(".caTable tbody tr").first).to_contain_text("Inserire gli ingredienti applicabili")
        tabella_tutta_in_vista(page, ".caTable")
    with nav.controllo(PIANO, tecnici, "i codici per l'assistenza compaiono solo su richiesta", ruolo):
        codice = page.get_by_text("QRF-ELABEL-ING-001")
        expect(codice).to_be_hidden()
        page.get_by_text(tecnici, exact=True).click()
        expect(codice).to_be_visible()
        senza_scorrere(page)


@pytest.mark.parametrize("ruolo", RUOLI)
def prova_g9_cruscotto_ingrediente_senza_nome(nav, db, al_lavoro, ruolo):  # noqa: F811
    dati, page = al_lavoro(ruolo, "foto"), nav.page
    w = dati["w"]
    db.execute("INSERT INTO ingredients_master (name) VALUES ('') ON CONFLICT DO NOTHING")
    db.execute("UPDATE wine_ingredients SET ingredient_id=(SELECT id FROM ingredients_master WHERE name='') WHERE wine_id=%s", (w,))
    with nav.controllo("/app/dashboard", "Completa i dati obbligatori", "ingrediente senza nome: il vino è da completare, come per il server", ruolo):
        page.goto("/app/dashboard?view=full")
        expect(page.locator(f"#wine-{w}")).to_contain_text("Manca: ingredienti")
        expect(page.get_by_text("Dati obbligatori completi")).to_have_count(0)
        page.get_by_role("link", name="Completa i dati obbligatori", exact=True).first.click()
        expect(page).to_have_url(re.compile(f"/app/wine/{w}/compliance"))
        expect(page.locator(".qrfScoreBig")).to_have_text("Manca 1 dato obbligatorio")
