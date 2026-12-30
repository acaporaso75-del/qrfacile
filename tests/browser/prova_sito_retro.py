"""Area sito, sesta parte: home, guida e retroetichetta con la stampa GS1 accesa."""
from __future__ import annotations

import os
import re
import secrets
import subprocess
import sys
import time
import urllib.request

import pypdfium2
import pytest
import zxingcpp
from ambiente import BASE, PORTA, RADICE, USCITA, VINO
from playwright.sync_api import expect
from sito import (ARRIVI, CORNICE, LINGUE, assoluto, attendi_file, collegamenti, controlla_contenuto, nomi, premi,
                  raccogli_file, siti_esterni)
from strumenti import menu_dal_telefono, vino

pytestmark = pytest.mark.area("sito_retro")
GTIN = "09506000134352"  # codice di esempio di GS1


@pytest.fixture(scope="session")
def app(dsn, posta):
    """Come la fixture ``app`` di ambiente.py, senza uscita di rete, ma avvia ``app_con_gs1``."""
    carichi = USCITA.parent / "prove-uploads"
    carichi.mkdir(parents=True, exist_ok=True)
    variabili = {
        "PATH": os.environ["PATH"], "PYTHONUNBUFFERED": "1", "PYTHONPATH": f"{RADICE}:{RADICE / 'tests/browser'}", "APP_ENV": "test",
        "APP_ROOT": str(RADICE), "UPLOADS_DIR": str(carichi), "TEMPLATES_DIR": str(RADICE / "templates"),
        "STATIC_DIR": str(RADICE / "static"), "APP_BASE_URL": BASE, "DATABASE_URL": dsn,
        "CSRF_SECRET": secrets.token_urlsafe(32), "PAYPAL_MODE": "sandbox",
        "SMTP_HOST": "127.0.0.1", "SMTP_PORT": str(posta.porta), "SMTP_USER": posta.credenziali[0],
        "SMTP_PASS": posta.credenziali[1], "SMTP_FROM": "prove@example.invalid", "SSL_CERT_FILE": posta.certificato,
    }
    with (USCITA / "app.log").open("wb") as registro:
        processo = subprocess.Popen(
            ["sudo", "-n", "setpriv", f"--reuid={os.getuid()}", f"--regid={os.environ['PROVE_GRUPPO_SENZA_RETE']}", "--clear-groups",
             "env", "-i", *(f"{nome}={valore}" for nome, valore in variabili.items()),
             sys.executable, "-m", "uvicorn", "app_con_gs1:app", "--host", "127.0.0.1", "--port", str(PORTA)],
            cwd=RADICE, stdout=registro, stderr=subprocess.STDOUT)
        try:
            for _ in range(60):
                try:
                    with urllib.request.urlopen(f"{BASE}/healthz", timeout=2) as risposta:
                        if risposta.status == 200:
                            break
                except OSError:
                    time.sleep(0.5)
            else:
                pytest.exit("L'app non risponde su /healthz: vedi app.log", returncode=3)
            yield carichi
        finally:
            subprocess.run(["pkill", "-TERM", "-u", str(os.getuid()), "-f", "uvicorn app_con_gs1:app"], check=False)
            try:
                processo.wait(timeout=15)
            except subprocess.TimeoutExpired:
                pass


RETRO = "/guide/retroetichetta"
ARRIVI_QUI = {**ARRIVI, "/": (ARRIVI["/"][0], "Dal tuo EAN alla retroetichetta, in cantina."),
              RETRO: ("QRFacile · Prova la retroetichetta", "Prepara la retroetichetta")}
SNAPWEB = "https://www.snapweb.net/scheda-prodotto/"
STAMPANTI = [f"{SNAPWEB}zd4a042-30ee00ez-zebra-mod-zd421-stampante-di-etichette-92529",
             f"{SNAPWEB}zd4a043-30ee00ez-zebra-mod-zd421-stampante-di-etichette-92535",
             f"{SNAPWEB}c31ck03102bk-epson-mod-colorworks-c4000-stampante-di-etichette-98254"]
GS1 = "https://gs1it.org/servizi/"
VERIFICHE = {**CORNICE, "Torna alle guide": "/guide", "Guida retroetichetta": "/guide#retroetichetta",
             "Confronta le stampanti Snapweb": "/guide#stampanti-cantina",
             "Chiedi il preventivo": "/support?subject=Preventivo+retroetichetta+-+Mercato+generale"}
EUROPA = "https://eur-lex.europa.eu/eli/reg/"


def bevanda(nome, regolamento):
    return {**VERIFICHE, "Consulta il regolamento europeo": EUROPA + regolamento,
            "Chiedi informazioni per il tuo prodotto": f"/support?subject=Retroetichetta+-+{nome}"}


VOCI = {
    "/": {**CORNICE, **LINGUE, "Prezzi": "/pricing", "Accedi": "/login", "Scegli il tuo QR": "#scegli",
          "Prova la retroetichetta": RETRO, "Apri QRFacile Wine": "/login?next=/app/modules/wine/activate", "Importa l’EAN": "/guide#ean-cantina",
          "Stampanti Snapweb": "/guide#stampanti-cantina", "Tutti i moduli": "#scegli-title",
          "Liquori e distillati": f"{RETRO}?bevanda=liquori", "Birra": f"{RETRO}?bevanda=birra",
          "Bevande analcoliche": f"{RETRO}?bevanda=analcoliche", "Registra una cantina": "/register-winery", "Scopri Wine": "/wine",
          "Scopri Link": "/link", "Scopri Menu": "/menu", "Scopri Quiz e formazione": "/quiz", "Scopri Magazzino": "/warehouse",
          "Scopri Eventi": "/events", "Scopri gli otto moduli QRFacile": "/static/scopri/index.html"},
    "/guide": {**CORNICE, "Home": "/", "Prezzi": "/pricing", "Supporto": "/support", "Accedi": "/login",
               "Inizia gratis": "/register-winery", "Guida EAN e Codifico": "#ean-cantina",
               "richiedili a GS1 Italy": "https://gs1it.org/iscriviti/", "Codifico": "https://codifico.gs1it.org/",
               "la bozza della retroetichetta": "#retroetichetta", "Guida ufficiale Codifico": f"{GS1}codifico/",
               "Verifica un codice su GS1 Italy": f"{GS1}verified-by-gs1/", "Apri Formati ed EAN": "/login?next=/app/wine-formats",
               "Salva o importa il tuo EAN": "#ean-cantina",
               "Verifica GS1 Italy dei codici stampati": f"{GS1}verifica-certificazione-codici-a-barre/",
               "Prova i modelli con un lotto di esempio": RETRO, "liquori e distillati": f"{RETRO}?bevanda=liquori",
               "birra": f"{RETRO}?bevanda=birra", "bevande analcoliche": f"{RETRO}?bevanda=analcoliche",
               "Richiedi un preventivo": "/support?subject=Preventivo%20retroetichetta",
               "Apri Zebra ZD421 su Snapweb": "stampante", "Apri Epson ColorWorks C4000 su Snapweb": "stampante",
               "Scarica PDF": "pdf"},
    RETRO: {**VERIFICHE, "Gestisci i tuoi formati ed EAN": "/login?next=/app/wine-formats"},
    f"{RETRO}?bevanda=liquori": bevanda("Liquori+e+distillati", "2019/787"),
    f"{RETRO}?bevanda=birra": bevanda("Birra", "2011/1169"),
    f"{RETRO}?bevanda=analcoliche": bevanda("Bevande+analcoliche", "2011/1169"),
}


@pytest.mark.parametrize("pagina", VOCI)
def prova_collegamenti(nav, pagina):
    page, voci, stampanti = nav.page, VOCI[pagina], iter(STAMPANTI)
    siti_esterni(nav)
    page.goto(pagina)
    trovati = nomi(page)
    assert set(trovati) == set(voci), f"collegamenti diversi: {set(trovati) ^ set(voci)}"
    for indice, nome in enumerate(trovati):
        arrivo = voci[nome]
        if arrivo == "pdf":  # gia' provato nell'area sito
            continue
        if arrivo == "stampante":
            arrivo = next(stampanti)
        with nav.controllo(pagina.split("?")[0], nome, f"apre {arrivo}", "visitatore"):
            page.goto(pagina)
            premi(page, collegamenti(page).nth(indice))
            expect(page).to_have_url(assoluto(pagina, arrivo))
            controlla_contenuto(page, arrivo, ARRIVI_QUI)


def immagini_visibili(page):
    page.wait_for_function("() => [...document.images].every(i => i.complete && i.naturalWidth > 0)")


SCELTE = [("vino", "salvia", "gdo", "Preparazione GDO", "Verde salvia"),
          ("liquori", "lineare", "su-misura", "Progetto su misura", "Bianco lineare"),
          ("birra", "avorio", "base", "Mercato generale", "Avorio classica"),
          ("analcoliche", "salvia", "base", "Mercato generale", "Verde salvia")]


@pytest.mark.parametrize("prodotto,stile,percorso,stima,modello", SCELTE)
def prova_configuratore(nav, prodotto, stile, percorso, stima, modello):
    page = nav.page
    with nav.controllo(RETRO, "Aggiorna anteprima e stima", f"{prodotto}, {stile}, {percorso}: scelta mantenuta, stima e immagine nuove", "visitatore"):
        page.goto(RETRO)
        prima = page.locator(".retro-flat img").get_attribute("src")
        page.get_by_label("Tipo di prodotto").select_option(prodotto)
        page.get_by_label("Modello grafico").select_option(stile)
        page.get_by_label("Dove la userai").select_option(percorso)
        page.get_by_role("button", name="Aggiorna anteprima e stima").click()
        expect(page).to_have_url(f"{BASE}{RETRO}?bevanda={prodotto}&stile={stile}&percorso={percorso}")
        expect(page.locator("#retro-estimate")).to_have_text(stima)
        expect(page.get_by_label("Tipo di prodotto")).to_have_value(prodotto)
        expect(page.get_by_label("Modello grafico")).to_have_value(stile)
        expect(page.get_by_label("Dove la userai")).to_have_value(percorso)
        expect(page.get_by_alt_text(f"Bozza della retroetichetta, modello {modello}")).to_be_visible()
        dopo = page.locator(".retro-flat img").get_attribute("src")
        assert (dopo == prima) == ((prodotto, stile) == ("vino", "avorio"))
        immagini_visibili(page)


@pytest.mark.parametrize("sbagliata", ["stile=inesistente", "percorso=inesistente", "bevanda=inesistente"])
def prova_scelta_inesistente(nav, sbagliata):
    page = nav.page
    nav.ammetti("422")
    with nav.controllo(RETRO, "Assistenza", f"{sbagliata}: messaggio chiaro, non un errore del server", "visitatore"):
        assert page.goto(f"{RETRO}?{sbagliata}").status == 422
        expect(page.get_by_text("non disponibile").first).to_be_visible()
        page.get_by_role("link", name="Assistenza").click()
        expect(page).to_have_url(f"{BASE}/support")


@pytest.fixture
def lotto(nav, db, cantina, vino_completo):
    """Vino pubblicato dalla cantina e associato a un GTIN."""
    nav.entra(cantina["email"], cantina["parola"])
    expect(nav.page).to_have_url(re.compile("/app/dashboard"))
    nav.page.goto(f"/app/wine/{vino_completo}/review")
    nav.page.get_by_role("button", name="Pubblica etichetta").first.click()
    expect(nav.page.get_by_text("Etichetta pubblicata correttamente")).to_be_visible()
    codice = f"L{vino_completo}"
    db.execute("INSERT INTO wine_gs1_lots (wine_id, gtin, lot) VALUES (%s,%s,%s)", (vino_completo, GTIN, codice))
    return {"id": vino_completo, "indirizzo": f"/01/{GTIN}/10/{codice}", "slug": vino(db, vino_completo)["slug"]}


def prova_retro_di_un_lotto(nav, lotto):
    page, radice, scaricati = nav.page, f"/app/wine/{lotto['id']}/retro", raccogli_file(nav)
    with nav.controllo("/app/wine/…/retro", "Aggiorna anteprima e stima", "modello salvia applicato al lotto"):
        page.goto(radice)
        page.get_by_label("Modello grafico").select_option("salvia")
        page.get_by_role("button", name="Aggiorna anteprima e stima").click()
        expect(page).to_have_url(f"{BASE}{radice}?stile=salvia&percorso=base")
        expect(page.get_by_alt_text("Bozza della retroetichetta, modello Verde salvia")).to_be_visible()
        immagini_visibili(page)
    with nav.controllo("/app/wine/…/retro", "Scarica bozza PDF", "PDF 75 x 95 mm con nome del vino, QR del lotto ed EAN giusti"):
        page.get_by_role("link", name="Scarica bozza PDF").click()
        dati = attendi_file(page, scaricati)
        assert scaricati[0].suggested_filename == "retroetichetta-bozza.pdf"
        documento = pypdfium2.PdfDocument(dati)
        foglio = documento[0]
        assert len(documento) == 1 and [round(x / 72 * 25.4) for x in foglio.get_size()] == [75, 95]
        assert VINO in foglio.get_textpage().get_text_range()
        codici = {c.text for c in zxingcpp.read_barcodes(foglio.render(scale=5).to_pil().convert("RGB"))}
        documento.close()
        assert codici == {BASE + lotto["indirizzo"], GTIN[1:]}
    with nav.controllo("/app/wine/…/retro", "QR letto dal PDF", "apre la pagina pubblica di questo vino", "visitatore"):
        telefono = nav.nuovo_contesto().new_page()
        telefono.goto(BASE + lotto["indirizzo"])
        expect(telefono.get_by_text(VINO).first).to_be_visible()


def prova_collegamenti_dal_lotto(nav, lotto):
    page, radice = nav.page, f"/app/wine/{lotto['id']}/retro"
    for nome, arrivo in {
        "Guida retroetichetta": "/guide#retroetichetta", "Confronta le stampanti Snapweb": "/guide#stampanti-cantina",
        "Chiedi il preventivo": "/support?subject=Preventivo+retroetichetta+-+Mercato+generale",
    }.items():
        with nav.controllo("/app/wine/…/retro", nome, f"apre {arrivo}"):
            page.goto(radice)
            page.get_by_role("link", name=nome, exact=True).click()
            expect(page).to_have_url(BASE + arrivo)
            controlla_contenuto(page, arrivo, ARRIVI_QUI)
    with nav.controllo("/app/wine/…/retro", "Apri il report del lotto", "si apre il report di questo vino"):
        page.goto(radice)
        page.get_by_role("link", name="Apri il report del lotto").click()
        expect(page).to_have_url(f"{BASE}/app/wine/{lotto['id']}/compliance-report")
        expect(page.locator("main").get_by_text(VINO).first).to_be_visible()
    for pagina, segnata in ((radice, "/app/wine/…/retro"), ("/app/wine-formats", "/app/wine-formats")):
        for nome, arrivo, testo in (("Menu", "/app/start", "Centro Moduli"), ("Dashboard", "/app/dashboard", "Etichette e lotti")):
            with nav.controllo(segnata, nome, f"dalla testata apre {arrivo}", destinazione=arrivo):
                page.goto(pagina)
                link = page.locator(".topbar-actions").get_by_role("link", name=nome, exact=True)
                if nome == "Menu":
                    link = menu_dal_telefono(page) or link
                link.click()
                expect(page).to_have_url(BASE + arrivo)
                expect(page.locator("main").get_by_text(testo).first).to_be_visible()


def prova_lotto_non_pronto(nav, cantina, bozza):
    page = nav.page
    nav.ammetti("409")
    nav.entra(cantina["email"], cantina["parola"])
    expect(page).to_have_url(re.compile("/app/dashboard"))
    with nav.controllo("/app/wine/…/retro", "Torna al lotto", "una bozza senza EAN spiega che cosa manca e riapre il lotto"):
        assert page.goto(f"/app/wine/{bozza}/retro").status == 409
        expect(page.get_by_text("Questo lotto non ha un codice a barre (EAN)")).to_be_visible()
        page.get_by_role("link", name="Torna al lotto", exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/wine/{bozza}")


def prova_lingue_dal_qr_gs1(nav, lotto):
    telefono = nav.nuovo_contesto().new_page()
    telefono.goto(lotto["indirizzo"])
    for sigla, lingua, parola in (("EN", "en", "Ingredients"), ("IT", "it", "Ingredienti")):
        with nav.controllo("/01/…/10/…", sigla, f"stessa pagina in {lingua}", "visitatore"):
            telefono.locator(".languageSwitch").get_by_role("link", name=sigla, exact=True).click()
            expect(telefono).to_have_url(f"{BASE}{lotto['indirizzo']}?lang={lingua}")
            expect(telefono.locator("html")).to_have_attribute("lang", lingua)
            expect(telefono.get_by_text(parola, exact=True).first).to_be_visible()
