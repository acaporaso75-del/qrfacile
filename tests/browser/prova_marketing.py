"""Marketing: campagna, anteprima, pubblicazione, buono, statistiche e pagina aperta dal QR."""
from __future__ import annotations

import csv
import io
import re
import subprocess

import pytest
from ambiente import BASE, crea_account
from biglietti_comuni import doppio_invio
from playwright.sync_api import expect
from strumenti import leggi_file, pulsante_uscita, scarica
from strumenti_moduli import attendi, compila, immagine, indirizzo_pubblico, larghezza_in_piu, siti_finti

pytestmark = pytest.mark.area("marketing")
PUBBLICO = "https://campagne.example.test"
ESTERNI = ("sito.example.test", "wa.me")
SOCIAL = {"Instagram": "instagram", "Facebook": "facebook", "LinkedIn": "linkedin", "YouTube": "youtube", "TikTok": "tiktok"}
DATI = {"brand": "Bar Centrale", "title": "Aperitivo d'estate", "body": "Due calici <al prezzo> di uno"}
COMPLETI = {**DATI, "cta": "Prenota ora", "url": "https://sito.example.test/prenota", "coupon": "ESTATE15",
            "conditions": "Valido il giovedì", "whatsapp": "+39 333 1234567",
            **{k: f"https://sito.example.test/{k}" for k in SOCIAL.values()}}


@pytest.fixture(scope="session", autouse=True)
def app_con_indirizzo_https(dsn):
    """Marketing accetta solo un indirizzo pubblico https, come in produzione.

    Le variabili di base non si cambiano da area_marketing.py: solo qui l'app parte con
    un APP_BASE_URL https inventato. Resta in ascolto e chiusa alla rete come nelle altre aree.
    """
    class Avvio(subprocess.Popen):
        def __init__(self, comando, *resto, **opzioni):
            if isinstance(comando, list):
                comando = [f"APP_BASE_URL={PUBBLICO}" if str(v).startswith("APP_BASE_URL=") else v for v in comando]
            super().__init__(comando, *resto, **opzioni)

    with pytest.MonkeyPatch.context() as cambio:
        cambio.setattr(subprocess, "Popen", Avvio)
        yield


def prepara(contesto):
    indirizzo_pubblico(contesto, PUBBLICO)
    siti_finti(contesto, *ESTERNI)
    contesto.grant_permissions(["clipboard-read", "clipboard-write"])


def entra(nav, account):
    prepara(nav.contesto)
    nav.entra(account["email"], account["parola"])
    expect(nav.page).to_have_url(re.compile("/app/(dashboard|start)"))


def visitatore(nav):
    contesto = nav.nuovo_contesto()
    prepara(contesto)
    return contesto.new_page()


def campagne(db, account):
    return db.execute("SELECT * FROM marketing_campaigns WHERE owner_id=%s ORDER BY updated_at", (account["id"],)).fetchall()


def aperture(db, slug):
    return db.execute("SELECT coalesce(sum(openings),0)::int AS n FROM marketing_days WHERE campaign=%s", (slug,)).fetchone()["n"]


def premi(page, nome):
    page.get_by_role("button", name=nome, exact=True).click()


def campagna_pubblicata(nav, db, account, dati):
    page = nav.page
    page.goto("/app/marketing/new")
    compila(page, dati)
    premi(page, "Pubblica")
    expect(page).to_have_url(re.compile("/app/marketing/[0-9a-f]{24}$"))
    return campagne(db, account)[-1]


def prova_dalla_bozza_alla_scansione(nav, db, cantina):
    page = nav.page
    entra(nav, cantina)
    page.goto("/app/marketing")
    with nav.controllo("/app/marketing", "Crea la prima campagna", "si apre la campagna vuota"):
        page.get_by_role("link", name="Crea la prima campagna", exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/marketing/new")
        expect(page.get_by_text("Nuova campagna", exact=True)).to_be_visible()
        assert larghezza_in_piu(nav, page) == 0
    with nav.controllo("/app/marketing/new", "Pubblica", "campi vuoti: il browser segnala l'azienda e non salva nulla"):
        page.get_by_role("button", name="Pubblica", exact=True).click()
        assert page.locator('[name="brand"]').evaluate("e => e.validity.valueMissing")
        assert campagne(db, cantina) == []
    compila(page, DATI)
    with nav.controllo("/app/marketing/new", "Salva bozza", "bozza salvata con i testi scritti, QR ancora spento"):
        page.get_by_role("button", name="Salva bozza", exact=True).click()
        expect(page).to_have_url(re.compile("/app/marketing/[0-9a-f]{24}$"))
        expect(page.get_by_text("Bozza", exact=True)).to_be_visible()
        salvata = campagne(db, cantina)[0]
        assert salvata["published"] is None and {k: salvata["draft"][k] for k in DATI} == DATI
    slug = salvata["slug"]
    telefono = visitatore(nav)
    with nav.controllo("/m/…", "scansione prima della pubblicazione", "campagna non disponibile", "visitatore"):
        nav.ammetti("status of 404")
        telefono.goto(f"{PUBBLICO}/m/{slug}")
        expect(telefono.get_by_text("Campagna non disponibile.")).to_be_visible()
    for pulsante in ("Anteprima smartphone ↗", "Prova la pagina ↗"):
        with nav.controllo("/app/marketing/…", pulsante, "anteprima con i testi non ancora salvati e nessun conteggio"):
            page.locator('[name="title"]').fill("Titolo in prova")
            with nav.contesto.expect_page() as nuova:
                page.get_by_role("button", name=pulsante, exact=True).click()
            expect(nuova.value.get_by_text("Anteprima privata · nessun conteggio")).to_be_visible()
            expect(nuova.value.get_by_role("heading", level=1)).to_have_text("Titolo in prova")
            assert campagne(db, cantina)[0]["draft"]["title"] == DATI["title"] and aperture(db, slug) == 0
            nuova.value.close()
    page.locator('[name="title"]').fill(DATI["title"])
    with nav.controllo("/app/marketing/…", "Pubblica", "campagna attiva"):
        page.get_by_role("button", name="Pubblica", exact=True).click()
        expect(page.get_by_text("Attiva", exact=True)).to_be_visible()
        assert campagne(db, cantina)[0]["published"]["title"] == DATI["title"]
    for formato in ("PNG", "SVG"):
        with nav.controllo("/app/marketing/…", f"QR {formato}", "file valido con l'indirizzo della campagna"):
            nome, dati = scarica(page, page.get_by_role("link", name=f"QR {formato}", exact=True))
            letto = leggi_file(nav, nome, dati)
            assert letto == f"{PUBBLICO}/m/{slug}"
    with nav.controllo("/m/…", "scansione del QR letto dal file", "pagina con i testi e un'apertura contata", "visitatore"):
        telefono.goto(letto)
        expect(telefono.get_by_role("heading", level=1)).to_have_text(DATI["title"])
        expect(telefono.get_by_text(DATI["body"])).to_be_visible()
        assert aperture(db, slug) == 1 and larghezza_in_piu(nav, telefono) == 0
    with nav.controllo("/app/marketing/…", "Apri pagina", "si apre la pagina pubblica"):
        page.get_by_role("link", name="Apri pagina", exact=True).click()
        expect(page).to_have_url(f"{PUBBLICO}/m/{slug}")
        expect(page.get_by_role("heading", level=1)).to_have_text(DATI["title"])


def prova_collegamenti_fra_le_pagine_e_statistiche(nav, db, cantina):
    page = nav.page
    entra(nav, cantina)
    slug = campagna_pubblicata(nav, db, cantina, DATI)["slug"]
    with nav.controllo("/app/marketing/…", "Statistiche", "campagna mai aperta: si vede zero, senza errori"):
        page.get_by_role("link", name="Statistiche", exact=True).click()
        expect(page.get_by_text("0 aperture negli ultimi 30 giorni · 0 oggi")).to_be_visible()
        page.get_by_role("link", name="← Campagna", exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/marketing/{slug}")
    db.execute("INSERT INTO marketing_days (campaign, day, openings) VALUES (%s, (now() AT TIME ZONE 'Europe/Rome')::date, 7)", (slug,))
    with nav.controllo("/app/marketing/…", "← Tutte le campagne", "elenco con stato e aperture"):
        page.get_by_role("link", name="← Tutte le campagne", exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/marketing")
        expect(page.get_by_text("7 aperture")).to_be_visible()
        assert larghezza_in_piu(nav, page) == 0
    with nav.controllo("/app/marketing", "QR SVG", "file valido con l'indirizzo della campagna"):
        nome, dati = scarica(page, page.get_by_role("link", name="QR SVG", exact=True))
        assert leggi_file(nav, nome, dati) == f"{PUBBLICO}/m/{slug}"
    with nav.controllo("/app/marketing", "Statistiche", "aperture di oggi"):
        page.get_by_role("link", name="Statistiche", exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/marketing/{slug}/stats")
        expect(page.get_by_text("7 aperture negli ultimi 30 giorni · 7 oggi")).to_be_visible()
        assert larghezza_in_piu(nav, page) == 0
    with nav.controllo("/app/marketing/…/stats", "Scarica CSV", "30 giorni e totale giusto"):
        nome, dati = scarica(page, page.get_by_role("link", name="Scarica CSV", exact=True))
        tabella = list(csv.reader(io.StringIO(dati.decode()), delimiter=";"))
        assert nome == "aperture.csv" and tabella[0] == ["Data", "Aperture"]
        assert len(tabella) == 31 and sum(int(r[1]) for r in tabella[1:]) == 7
    with nav.controllo("/app/marketing/…/stats", "← Campagna", "si torna alla campagna"):
        page.get_by_role("link", name="← Campagna", exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/marketing/{slug}")
        expect(page.locator('[name="title"]')).to_have_value(DATI["title"])
    with nav.controllo("/app/marketing/…", "Statistiche", "statistiche della stessa campagna"):
        page.get_by_role("link", name="Statistiche", exact=True).click()
        expect(page.get_by_role("heading", name=DATI["title"], exact=True)).to_be_visible()
    with nav.controllo("/app/marketing", "Gestisci", "si apre la campagna"):
        page.goto("/app/marketing")
        page.get_by_role("link", name="Gestisci", exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/marketing/{slug}")
        expect(page.locator('[name="title"]')).to_have_value(DATI["title"])
    with nav.controllo("/app/marketing", "+ Nuova campagna", "campagna vuota"):
        page.goto("/app/marketing")
        page.get_by_role("link", name="+ Nuova campagna", exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/marketing/new")
        expect(page.locator('[name="title"]')).to_have_value("")
    with nav.controllo("/app/marketing", "← Centro moduli", "si torna al centro moduli"):
        page.goto("/app/marketing")
        page.get_by_role("link", name="← Centro moduli", exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/start")
        expect(page).to_have_title("QRFACILE · Centro Moduli")


@pytest.mark.parametrize("pagina, indirizzo", [
    ("/app/marketing", "/app/marketing"), ("/app/marketing/new", "/app/marketing/new"),
    ("/app/marketing/…", "/app/marketing/{slug}"), ("/app/marketing/…/stats", "/app/marketing/{slug}/stats"),
])
def prova_uscita_dalle_pagine_private(nav, db, cantina, pagina, indirizzo):
    page = nav.page
    entra(nav, cantina)
    partenza = indirizzo.format(slug=campagna_pubblicata(nav, db, cantina, DATI)["slug"])
    page.goto(partenza)
    with nav.controllo(pagina, "Logout", "sessione chiusa: né Indietro né l'indirizzo riaprono la pagina"):
        with page.expect_response(lambda r: r.request.method == "POST" and r.url == f"{BASE}/logout") as risposta:
            pulsante_uscita(page, "Logout", ".sidebar").click()
        assert risposta.value.status == 303
        expect(page).to_have_url(f"{BASE}/login")
        assert db.execute("SELECT count(*) AS n FROM sessions WHERE user_id=%s", (cantina["id"],)).fetchone()["n"] == 0
        assert not [c for c in nav.contesto.cookies() if c["name"] == "session_token"]
        page.go_back()
        expect(page).to_have_url(re.compile(r"/login\?next="))
        page.goto(partenza)
        expect(page).to_have_url(re.compile(r"/login\?next="))


def prova_pagina_pubblica(nav, db, cantina):
    entra(nav, cantina)
    slug = campagna_pubblicata(nav, db, cantina, COMPLETI)["slug"]
    telefono = visitatore(nav)
    telefono.goto(f"{PUBBLICO}/m/{slug}")
    assert larghezza_in_piu(nav, telefono) == 0
    with nav.controllo("/m/…", "Copia codice", "il codice del buono è negli appunti", "visitatore"):
        telefono.get_by_role("button", name="Copia codice", exact=True).click()
        expect(telefono.locator("#copy-state")).to_have_text("Codice copiato")
        assert telefono.evaluate("navigator.clipboard.readText()") == "ESTATE15"
    attesi = {"Prenota ora": COMPLETI["url"], "Scrivi su WhatsApp": "https://wa.me/393331234567",
              **{nome: COMPLETI[chiave] for nome, chiave in SOCIAL.items()}}
    for nome, arrivo in attesi.items():
        with nav.controllo("/m/…", nome, f"si apre {arrivo}", "visitatore"):
            telefono.goto(f"{PUBBLICO}/m/{slug}")
            telefono.get_by_role("link", name=nome, exact=True).click()
            expect(telefono).to_have_url(arrivo)
            expect(telefono.get_by_role("heading", level=1)).to_have_text(arrivo)
    page = nav.page
    compila(page, {"cta": ""})
    premi(page, "Pubblica")
    expect(page.locator('[name="cta"]')).to_have_value("")
    with nav.controllo("/m/…", "Scopri di più", "senza testo proprio il pulsante si chiama così e porta alla destinazione", "visitatore"):
        telefono.goto(f"{PUBBLICO}/m/{slug}")
        telefono.get_by_role("link", name="Scopri di più", exact=True).click()
        expect(telefono).to_have_url(COMPLETI["url"])
        expect(telefono.get_by_role("heading", level=1)).to_have_text(COMPLETI["url"])


ERRORI = {
    "indirizzo http": ({"url": "http://sito.example.test"}, "Destinazione del pulsante richiede un indirizzo HTTPS valido."),
    "pulsante senza destinazione": ({"cta": "Vai"}, "Manca la destinazione del pulsante."),
    "condizioni senza codice": ({"conditions": "Solo oggi"}, "Inserisci il codice del buono."),
    "telefono senza prefisso": ({"whatsapp": "333 1234567"}, "Usa il prefisso internazionale, per esempio +39."),
    "date al contrario": ({"start": "2027-05-02T10:00", "end": "2027-05-01T10:00"}, "La fine deve essere successiva all’inizio."),
}


def prova_dati_sbagliati(nav, db, cantina):
    page = nav.page
    entra(nav, cantina)
    nav.ammetti("status of 422")
    for caso, (campi, messaggio) in ERRORI.items():
        page.goto("/app/marketing/new")
        with nav.controllo("/app/marketing/new", "Pubblica", f"{caso}: avviso, dati conservati e niente di salvato"):
            compila(page, {**DATI, **campi})
            page.get_by_role("button", name="Pubblica", exact=True).click()
            expect(page.get_by_role("alert")).to_contain_text(messaggio)
            for nome, valore in {**DATI, **campi}.items():
                expect(page.locator(f'[name="{nome}"]')).to_have_value(valore)
            assert campagne(db, cantina) == []
    with nav.controllo("/app/marketing/new", "Salva bozza", "file che non è un'immagine: avviso e niente di salvato"):
        page.goto("/app/marketing/new")
        compila(page, DATI)
        page.locator('[name="logo"]').set_input_files({"name": "logo.png", "mimeType": "image/png", "buffer": b"non e' un'immagine"})
        page.get_by_role("button", name="Salva bozza", exact=True).click()
        expect(page.get_by_role("alert")).to_contain_text("Usa un file PNG, JPEG o WebP statico")
        assert campagne(db, cantina) == []


def prova_immagini_e_modello(nav, db, cantina):
    page = nav.page
    entra(nav, cantina)
    page.goto("/app/marketing/new")
    with nav.controllo("/app/marketing/new", "Pubblica", "logo, copertina, modello e colore arrivano sulla pagina pubblica"):
        compila(page, {**DATI, "theme": "pop", "color": "#aa3300"})
        for campo in ("logo", "cover"):
            page.locator(f'[name="{campo}"]').set_input_files({"name": f"{campo}.jpg", "mimeType": "image/jpeg", "buffer": immagine("JPEG")})
        page.get_by_role("button", name="Pubblica", exact=True).click()
        expect(page.get_by_text("Attiva", exact=True)).to_be_visible()
        slug = campagne(db, cantina)[0]["slug"]
        telefono = visitatore(nav)
        telefono.goto(f"{PUBBLICO}/m/{slug}")
        expect(telefono.locator("main.pop img")).to_have_count(2)
        assert telefono.locator("main img").evaluate_all("i => i.every(x => x.complete && x.naturalWidth > 0)")
        assert telefono.locator("main").evaluate("e => e.style.getPropertyValue('--accent')") == "#aa3300"
    with nav.controllo("/app/marketing/…", "Pubblica", "logo tolto, copertina conservata"):
        page.get_by_label("Rimuovi logo").check()
        page.get_by_role("button", name="Pubblica", exact=True).click()
        expect(page.get_by_label("Rimuovi logo")).to_have_count(0)
        telefono.reload()
        expect(telefono.locator("main img")).to_have_count(1)


def prova_sospendi_e_riattiva(nav, db, cantina):
    page = nav.page
    entra(nav, cantina)
    slug = campagna_pubblicata(nav, db, cantina, DATI)["slug"]
    telefono = visitatore(nav)
    with nav.controllo("/app/marketing/…", "Sospendi", "il QR non apre più la pagina"):
        nav.ammetti("status of 404")
        page.get_by_role("button", name="Sospendi", exact=True).click()
        expect(page.get_by_text("Sospesa", exact=True)).to_be_visible()
        telefono.goto(f"{PUBBLICO}/m/{slug}")
        expect(telefono.get_by_text("Campagna non disponibile.")).to_be_visible()
    with nav.controllo("/app/marketing/…", "Riattiva", "il QR riapre la stessa pagina"):
        page.get_by_role("button", name="Riattiva", exact=True).click()
        expect(page.get_by_text("Attiva", exact=True)).to_be_visible()
        telefono.goto(f"{PUBBLICO}/m/{slug}")
        expect(telefono.get_by_role("heading", level=1)).to_have_text(DATI["title"])
    with nav.controllo("/app/marketing/…", "Salva bozza", "la pagina pubblica resta quella di prima, con avviso"):
        compila(page, {"title": "Testo non pubblicato"})
        page.get_by_role("button", name="Salva bozza", exact=True).click()
        expect(page.get_by_text("Modifiche non pubblicate")).to_be_visible()
        telefono.reload()
        expect(telefono.get_by_role("heading", level=1)).to_have_text(DATI["title"])


@pytest.mark.parametrize("pulsante", ["Salva bozza", "Pubblica"])
def prova_doppio_clic(nav, db, cantina, pulsante):
    page = nav.page
    entra(nav, cantina)
    page.goto("/app/marketing/new")
    compila(page, DATI)
    with nav.controllo("/app/marketing/new", pulsante, "doppio clic con la rete lenta: una sola campagna"):
        doppio_invio(page, page.get_by_role("button", name=pulsante, exact=True), "/app/marketing/new")
        expect(page).to_have_url(re.compile("/app/marketing/[0-9a-f]{24}$"))
        page.wait_for_timeout(500)
        assert len(campagne(db, cantina)) == 1
    indirizzo = f"/app/marketing/{campagne(db, cantina)[0]['slug']}"
    with nav.controllo("/app/marketing/…", pulsante, "doppio clic con la rete lenta su una campagna esistente: salvata, nessuna pagina d'errore"):
        compila(page, {"title": "Titolo nuovo"})
        doppio_invio(page, page.get_by_role("button", name=pulsante, exact=True), indirizzo)
        attendi(page, lambda: campagne(db, cantina)[0]["draft"]["title"] == "Titolo nuovo")
        page.wait_for_timeout(500)
        expect(page.locator('[name="title"]')).to_have_value("Titolo nuovo")
    if pulsante == "Pubblica":
        with nav.controllo("/app/marketing/…", "Sospendi", "doppio clic con la rete lenta: sospesa, nessuna pagina d'errore"):
            doppio_invio(page, page.get_by_role("button", name="Sospendi", exact=True), f"{indirizzo}/status")
            expect(page.get_by_role("button", name="Riattiva", exact=True)).to_be_visible()
            page.wait_for_timeout(500)
            expect(page.get_by_text("Sospesa", exact=True)).to_be_visible()


def prova_campagna_altrui_e_vecchia(nav, db, cantina):
    page = nav.page
    entra(nav, cantina)
    slug = campagna_pubblicata(nav, db, cantina, DATI)["slug"]
    altro = nav.altro_accesso(crea_account(db, "business"))
    with nav.controllo("/app/marketing/…", "indirizzo della campagna altrui", "un altro account non vede nulla", "business"):
        nav.ammetti("status of 404")
        for indirizzo in (f"/app/marketing/{slug}", f"/app/marketing/{slug}/stats"):
            altro.goto(indirizzo)
            expect(altro.get_by_role("heading", level=1)).to_have_text("Pagina non trovata")
            expect(altro.get_by_text(DATI["title"])).to_have_count(0)
    seconda = nav.contesto.new_page()
    seconda.goto(f"/app/marketing/{slug}")
    compila(page, {"title": "Prima scheda"})
    premi(page, "Salva bozza")
    expect(page.get_by_text("Modifiche non pubblicate")).to_be_visible()
    with nav.controllo("/app/marketing/…", "Salva bozza", "scheda rimasta aperta: avviso e modifiche recenti non sovrascritte"):
        nav.ammetti("status of 409")
        compila(seconda, {"title": "Scheda vecchia"})
        seconda.get_by_role("button", name="Salva bozza", exact=True).click()
        expect(seconda.get_by_text("La campagna è cambiata. Riaprila prima di salvare.")).to_be_visible()
        assert campagne(db, cantina)[0]["draft"]["title"] == "Prima scheda"
    with nav.controllo("/app/marketing/…", "Salva bozza", "sessione scaduta: si torna al login e nulla cambia"):
        db.execute("DELETE FROM sessions WHERE user_id=%s", (cantina["id"],))
        compila(page, {"title": "Non deve arrivare"})
        page.get_by_role("button", name="Salva bozza", exact=True).click()
        expect(page).to_have_url(re.compile("/login"))
        assert campagne(db, cantina)[0]["draft"]["title"] == "Prima scheda"
