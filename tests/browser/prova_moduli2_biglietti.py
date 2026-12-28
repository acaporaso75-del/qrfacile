"""Biglietti da visita per studio, collaboratore e amministratore; permessi, sessione scaduta e doppio clic."""
from __future__ import annotations

import re

import pytest
from ambiente import BASE
from biglietti_comuni import (
    DOMINIO,
    ELENCO,
    SCHEDA,
    biglietti,
    biglietto,
    crea_biglietto,
    doppio_invio,
    immagine,
    siti_finti,
    stato_pubblico,
)
from moduli2_comuni import al_login, entrato, scade_la_sessione
from playwright.sync_api import expect
from strumenti import leggi_file, scarica
from strumenti_moduli import larghezza_in_piu

pytestmark = pytest.mark.area("moduli2_biglietti")
NUOVO, ANTEPRIMA = f"{ELENCO}/new", f"{SCHEDA}/preview"
RIATTIVA = "Riattiva ultima pubblicazione"


@pytest.mark.parametrize("ruolo", ["studio", "collaboratore", "admin"])
def prova_m2_biglietto_completo(nav, db, ruolo):
    page = nav.page
    account = entrato(nav, db, ruolo)
    siti_finti(page)
    page.goto(ELENCO)
    expect(page.get_by_text("Il mio codice collaboratore")).to_have_count(0 if ruolo == "admin" else 1)
    with nav.controllo(ELENCO, "Nuovo biglietto", "si apre il modulo vuoto", ruolo):
        page.get_by_role("link", name="Nuovo biglietto", exact=True).click()
        expect(page).to_have_url(f"{BASE}{NUOVO}")
        expect(page.get_by_label("Nome", exact=True)).to_have_value("")
        assert larghezza_in_piu(nav, page) == 0
    for pulsante in ("Salva bozza", "Salva e pubblica"):
        with nav.controllo(NUOVO, pulsante, "campi vuoti: il browser segnala il nome e non salva nulla", ruolo):
            page.get_by_role("button", name=pulsante, exact=True).click()
            assert page.get_by_label("Nome", exact=True).evaluate("e => e.validity.valueMissing")
            assert biglietti(db, account) == []
    with nav.controllo(NUOVO, "Salva e pubblica", "cellulare sbagliato: dice cosa correggere, tiene i dati e non pubblica", ruolo):
        nav.ammetti("status of 422")
        for nome, valore in {"first_name": "Ada", "last_name": "Prova", "job_title": "Enologa", "job_title_en": "Winemaker",
                             "company": "Cantina Finta", "mobile": "0823 123456"}.items():
            page.locator(f"[name={nome}]").fill(valore)
        page.get_by_role("button", name="Salva e pubblica", exact=True).click()
        expect(page.get_by_role("alert")).to_contain_text("inserire il prefisso internazionale")
        expect(page.get_by_label("Nome", exact=True)).to_have_value("Ada")
        assert biglietti(db, account) == []
    with nav.controllo(NUOVO, "Salva e pubblica", "biglietto pubblicato subito, visibile a chi scansiona", ruolo):
        page.locator("[name=mobile]").fill("+39 333 0000001")
        page.locator("[name=photo]").set_input_files({"name": "foto.png", "mimeType": "image/png", "buffer": immagine("#d9c3ae")})
        page.get_by_role("button", name="Salva e pubblica", exact=True).click()
        expect(page.get_by_role("button", name="Sospendi", exact=True)).to_be_visible()
        creato, = biglietti(db, account)
        assert creato["published"]["mobile"] == "+393330000001" and stato_pubblico(page, creato["slug"]) == 200
    slug = creato["slug"]
    scheda, pubblico = f"{BASE}{ELENCO}/{slug}", f"{DOMINIO}/c/{slug}"
    with nav.controllo(SCHEDA, "Tutti i biglietti", "elenco con il biglietto pubblicato", ruolo):
        page.get_by_role("link", name="Tutti i biglietti", exact=True).click()
        expect(page).to_have_url(f"{BASE}{ELENCO}")
        expect(page.locator("section").filter(has_text="Ada Prova")).to_contain_text("Pubblicato")
    with nav.controllo(ELENCO, "Gestisci", "si riapre il biglietto", ruolo):
        page.get_by_role("link", name="Gestisci", exact=True).click()
        expect(page).to_have_url(scheda)
        expect(page.get_by_label("Nome", exact=True)).to_have_value("Ada")
    with nav.controllo(SCHEDA, "Anteprima bozza", "scheda privata con i dati scritti", ruolo):
        page.get_by_role("link", name="Anteprima bozza", exact=True).click()
        expect(page).to_have_url(f"{scheda}/preview")
        expect(page.get_by_role("heading", level=1)).to_have_text("Ada Prova")
    for nome, lingua, qualifica, contatto in (("English", "en", "Winemaker", "Save contact"), ("Italiano", "it", "Enologa", "Salva in rubrica")):
        with nav.controllo(ANTEPRIMA, nome, "la stessa scheda nella lingua scelta", ruolo):
            page.get_by_role("link", name=nome, exact=True).click()
            expect(page.locator("html")).to_have_attribute("lang", lingua)
            expect(page.get_by_text(qualifica, exact=True)).to_be_visible()
        with nav.controllo(ANTEPRIMA, contatto, "contatto valido con nome e cellulare", ruolo):
            file, dati = scarica(page, page.get_by_role("link", name=contatto, exact=True))
            assert file == "contact.vcf" and "FN:Ada Prova" in dati.decode() and "+393330000001" in dati.decode()
    page.goto(scheda)
    with nav.controllo(SCHEDA, "Apri pubblicazione", "si apre la pagina pubblica", ruolo):
        page.get_by_role("link", name="Apri pubblicazione", exact=True).click()
        expect(page).to_have_url(f"{BASE}/c/{slug}")
        expect(page.get_by_role("heading", level=1)).to_have_text("Ada Prova")
    page.goto(scheda)
    for tipo in ("SVG", "PNG"):
        with nav.controllo(SCHEDA, f"Scarica QR {tipo}", "file valido con l'indirizzo pubblico", ruolo):
            file, dati = scarica(page, page.get_by_role("link", name=f"Scarica QR {tipo}", exact=True))
            assert file.endswith(tipo.lower()) and leggi_file(nav, file, dati) == pubblico
    for nome in ("Anteprima PDF", "Scarica PDF tipografia"):
        # Il browser delle prove non ha un lettore PDF: anche l'anteprima arriva come file.
        with nav.controllo(SCHEDA, nome, "PDF del biglietto giusto", ruolo):
            file, dati = scarica(page, page.get_by_role("link", name=nome, exact=True))
            assert file == f"QRFacile-{slug}.pdf" and dati.startswith(b"%PDF-")
    with nav.controllo(SCHEDA, "SmartCard Social", "senza prova attiva si arriva dove si attiva", ruolo):
        page.get_by_role("link", name="SmartCard Social", exact=True).click()
        expect(page).to_have_url(f"{BASE}{ELENCO}#smartcard")
    with nav.controllo(ELENCO, "Attiva 90 giorni gratis", "una prova di 90 giorni e nessun ordine", ruolo):
        page.get_by_role("button", name="Attiva 90 giorni gratis", exact=True).click()
        expect(page.get_by_text("Prova attiva fino al")).to_be_visible()
        durate = db.execute("SELECT expires_at - started_at AS d FROM smartcard_trials WHERE owner_id=%s", (account["id"],)).fetchall()
        assert [r["d"].days for r in durate] == [90]
        assert db.execute("SELECT count(*) AS n FROM orders WHERE user_id=%s", (account["id"],)).fetchone()["n"] == 0
    with nav.controllo(ELENCO, "SmartCard Social", "si apre il kit del biglietto", ruolo):
        page.get_by_role("link", name="SmartCard Social", exact=True).click()
        expect(page).to_have_url(f"{scheda}/social")
        expect(page.locator(".sc-name")).to_have_text("Ada Prova")
    with nav.controllo(f"{SCHEDA}/social", "Apri il biglietto", "pagina pubblica sul dominio ufficiale", ruolo):
        page.get_by_role("link", name="Apri il biglietto", exact=True).click()
        expect(page).to_have_url(pubblico)
        expect(page.get_by_role("heading", level=1)).to_have_text("Ada Prova")
    page.goto(ELENCO)
    with nav.controllo(ELENCO, "Aggiungi collaboratore con lo stesso stile", "azienda gia' scritta, persona da scrivere", ruolo):
        page.get_by_role("link", name="Aggiungi collaboratore con lo stesso stile", exact=True).click()
        expect(page).to_have_url(f"{scheda}/colleague")
        expect(page.locator("[name=company]")).to_have_value("Cantina Finta")
        expect(page.get_by_label("Nome", exact=True)).to_have_value("")
    with nav.controllo(f"{SCHEDA}/colleague", "Salva e pubblica", "secondo biglietto pubblicato, il primo resta com'era", ruolo):
        page.get_by_label("Nome", exact=True).fill("Bea")
        page.get_by_label("Cognome", exact=True).fill("Collega")
        page.get_by_role("button", name="Salva e pubblica", exact=True).click()
        expect(page.get_by_role("button", name="Sospendi", exact=True)).to_be_visible()
        assert sorted(b["published"]["first_name"] for b in biglietti(db, account)) == ["Ada", "Bea"]
    page.goto(ELENCO)
    with nav.controllo(ELENCO, "Centro moduli", "si apre il Centro moduli", ruolo):
        page.get_by_role("link", name="Centro moduli", exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/start")
        expect(page).to_have_title("QRFACILE · Centro Moduli")


def prova_m2_sospendi_doppio_clic_indietro_e_sessione(nav, db):
    page = nav.page
    studio = entrato(nav, db, "studio")
    slug = crea_biglietto(db, studio)
    page.goto(f"{ELENCO}/{slug}")
    for pulsante, poi, stato in (("Sospendi", RIATTIVA, 404), (RIATTIVA, "Sospendi", 200)):
        with nav.controllo(SCHEDA, pulsante, "doppio clic con la rete lenta: stato giusto, nessuna pagina d'errore", "studio"):
            doppio_invio(page, page.get_by_role("button", name=pulsante, exact=True), f"{ELENCO}/{slug}")
            expect(page.get_by_role("button", name=poi, exact=True)).to_be_visible()
            assert stato_pubblico(page, slug) == stato
    page.get_by_role("button", name="Sospendi", exact=True).click()
    expect(page.get_by_role("button", name=RIATTIVA, exact=True)).to_be_visible()
    with nav.controllo(SCHEDA, "Tutti i biglietti", "elenco con «Sospeso»; il tasto Indietro mostra lo stato vero", "studio"):
        page.get_by_role("link", name="Tutti i biglietti", exact=True).click()
        expect(page.locator("section").filter(has_text="Ada Prova")).to_contain_text("Sospeso")
        page.go_back()
        expect(page.get_by_role("button", name=RIATTIVA, exact=True)).to_be_visible()
    # L'anteprima si carica quando diventa visibile: deve farlo prima che la sessione finisca.
    page.locator("iframe.device").scroll_into_view_if_needed()
    expect(page.frame_locator("iframe.device").get_by_role("heading", level=1)).to_have_text("Ada Prova")
    scade_la_sessione(db, studio)
    with nav.controllo(SCHEDA, RIATTIVA, "sessione scaduta: si torna al login e il biglietto resta sospeso", "studio"):
        page.get_by_role("button", name=RIATTIVA, exact=True).click()
        expect(page).to_have_url(re.compile("/login"))
        assert biglietto(db, slug)["suspended_at"] is not None


def prova_m2_accesso_collaboratore_e_sessione(nav, db, cantina):
    page, slug = nav.page, crea_biglietto(db, cantina)
    nav.entra(cantina["email"], cantina["parola"])
    expect(page).to_have_url(re.compile("/app/"))
    page.goto(f"{ELENCO}/{slug}")
    page.locator("iframe.device").scroll_into_view_if_needed()
    expect(page.frame_locator("iframe.device").get_by_role("heading", level=1)).to_have_text("Ada Prova")
    scade_la_sessione(db, cantina)
    with nav.controllo(SCHEDA, "Salva accesso", "sessione scaduta: si torna al login e nessun accesso dato"):
        page.locator("[name=editor_email]").fill("altro@example.test")
        page.locator("[name=editor_code]").fill("0" * 16)
        page.get_by_role("button", name="Salva accesso", exact=True).click()
        expect(page).to_have_url(re.compile("/login"))
        assert biglietto(db, slug)["editor_user_id"] is None
    nav.entra(cantina["email"], cantina["parola"])
    expect(page).to_have_url(re.compile("/app/"))
    page.goto(ELENCO)
    scade_la_sessione(db, cantina)
    with nav.controllo(ELENCO, "Attiva 90 giorni gratis", "sessione scaduta: si torna al login e la prova non parte"):
        page.get_by_role("button", name="Attiva 90 giorni gratis", exact=True).click()
        expect(page).to_have_url(re.compile("/login"))
        assert db.execute("SELECT 1 FROM smartcard_trials WHERE owner_id=%s", (cantina["id"],)).fetchone() is None


def prova_m2_biglietti_altrui_da_un_azienda(nav, db, cantina):
    """Un'azienda apre i propri biglietti, mai quelli di un altro account."""
    page, slug = nav.page, crea_biglietto(db, cantina)
    ospite = nav.nuovo_contesto().new_page()
    entrato(nav, db, "business")
    nav.ammetti("status of 404")
    indirizzi = {ELENCO: ELENCO, NUOVO: NUOVO, SCHEDA: f"{ELENCO}/{slug}", ANTEPRIMA: f"{ELENCO}/{slug}/preview", f"{SCHEDA}/social": f"{ELENCO}/{slug}/social"}
    for pagina, indirizzo in indirizzi.items():
        propria = pagina in (ELENCO, NUOVO)
        atteso = "si apre la propria pagina, senza dati altrui" if propria else "il biglietto di un altro account non si apre"
        with nav.controllo(pagina, "indirizzo aperto da un account azienda", atteso, "business"):
            assert page.goto(indirizzo).status == (200 if propria else 404)
            expect(page.get_by_text("Ada Prova")).to_have_count(0)
        with nav.controllo(pagina, "indirizzo senza accesso", "si chiede di entrare", "visitatore"):
            ospite.goto(indirizzo)
            al_login(ospite)
