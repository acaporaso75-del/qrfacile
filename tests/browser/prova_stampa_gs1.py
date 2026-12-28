"""Area stampa GS1 (accesa solo nello staging): formati ed EAN, stampa in cantina, controllo della bozza e retroetichetta."""
from __future__ import annotations

import io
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
from aiuti_etichette import (  # noqa: F401 - prepara e' una fixture condivisa
    NUOVO_LOTTO, Errori, arrivo, assegna, collega, collegamento_a, crea_vino, entra, prepara, testo_pagina,
)
from ambiente import BASE, PORTA, RADICE, USCITA, VINO
from openpyxl import load_workbook
from playwright.sync_api import expect
from strumenti import leggi_svg, scarica

pytestmark = pytest.mark.area("stampa_gs1")
STAMPA = "Stampa in cantina"


@pytest.fixture(scope="session")
def app(dsn, posta):
    """Come la fixture comune, ma avvia app_gs1: l'ambiente resta "test" e l'app non esce dalla rete locale."""
    carichi = USCITA.parent / "prove-uploads"
    carichi.mkdir(parents=True, exist_ok=True)
    variabili = {
        "PATH": os.environ["PATH"], "PYTHONUNBUFFERED": "1", "PYTHONPATH": str(RADICE / "tests/browser"), "APP_ENV": "test",
        "APP_ROOT": str(RADICE), "UPLOADS_DIR": str(carichi), "TEMPLATES_DIR": str(RADICE / "templates"), "STATIC_DIR": str(RADICE / "static"),
        "APP_BASE_URL": BASE, "DATABASE_URL": dsn, "CSRF_SECRET": secrets.token_urlsafe(32), "PAYPAL_MODE": "sandbox",
        "SMTP_HOST": "127.0.0.1", "SMTP_PORT": str(posta.porta), "SMTP_USER": posta.credenziali[0], "SMTP_PASS": posta.credenziali[1],
        "SMTP_FROM": "prove@example.invalid", "SSL_CERT_FILE": posta.certificato,
    }
    with (USCITA / "app.log").open("wb") as registro:
        processo = subprocess.Popen(
            ["sudo", "-n", "setpriv", f"--reuid={os.getuid()}", f"--regid={os.environ['PROVE_GRUPPO_SENZA_RETE']}", "--clear-groups", "env", "-i",
             *(f"{nome}={valore}" for nome, valore in variabili.items()),
             sys.executable, "-m", "uvicorn", "app_gs1:app", "--host", "127.0.0.1", "--port", str(PORTA)],
            cwd=RADICE, stdout=registro, stderr=subprocess.STDOUT)
        try:
            for _ in range(60):
                try:
                    with urllib.request.urlopen(f"{BASE}/healthz", timeout=2):
                        break
                except OSError:
                    if processo.poll() is not None:
                        pytest.exit("L'app si e' chiusa all'avvio: vedi app.log", returncode=3)
                    time.sleep(0.5)
            else:
                pytest.exit("L'app non risponde su /healthz: vedi app.log", returncode=3)
            yield carichi
        finally:
            subprocess.run(["pkill", "-TERM", "-u", str(os.getuid()), "-f", "uvicorn app_gs1:app"], check=False)
            processo.wait(timeout=15)


def ean(numero: int) -> str:
    """EAN-13 inventato ma valido, diverso per ogni prova: nel database il GTIN e' unico."""
    cifre = f"95060{numero:07d}"
    return cifre + str(-sum(int(c) * (3 if i % 2 else 1) for i, c in enumerate(cifre)) % 10)


@pytest.fixture
def lotto(db, cantina, prepara):  # noqa: F811
    """Lotto pubblicato e abbinato a un EAN, pronto per la stampa."""
    dati = prepara("pubblicato")
    codice = ean(cantina["id"])
    db.execute("INSERT INTO wine_gs1_lots (wine_id, gtin, lot) VALUES (%s,%s,'L01')", (dati["w"], "0" + codice))
    return {**dati, "ean": codice, "url": f"{BASE}/01/0{codice}/10/L01", "stampa": f"/app/wine/{dati['w']}/stampa"}


def codici(pdf: bytes) -> set[str]:
    documento = pypdfium2.PdfDocument(pdf)
    try:
        return {c.text for c in zxingcpp.read_barcodes(documento[0].render(scale=4).to_pil().convert("RGB"))}
    finally:
        documento.close()


# ------------------------------------------------------------------ formati ed EAN


def prova_link_dei_formati(nav, db, cantina):
    page, vino = nav.page, crea_vino(db, cantina)
    entra(nav, cantina)
    casa = f"/app/wine-formats?winery_id={cantina['cantina_id']}&wine_master_id={vino}"
    with nav.controllo("/app/wine-formats", "Guida per ottenere e importare gli EAN", "si apre la guida sulla sezione giusta"):
        page.goto(casa)
        collegamento_a(page, "Guida per ottenere e importare gli EAN", "/guide#ean-cantina").click()
        expect(page).to_have_url(re.compile("/guide#ean-cantina$"))
        expect(page.get_by_role("heading", name="Ottenere e importare gli EAN della cantina")).to_be_in_viewport()
    with nav.controllo("/app/wine-formats", "Crea lotto", "nuovo lotto con il vino già scelto"):
        page.goto(casa)
        collegamento_a(page, "Crea lotto", f"/app/new-wine?winery_id={cantina['cantina_id']}&wine_master_id={vino}").click()
        expect(testo_pagina(page)).to_contain_text(NUOVO_LOTTO)
        expect(page.locator("#wine-master-id")).to_have_value(str(vino))
    with nav.controllo("/app/new-wine", "Gestisci formati ed EAN", "si torna ai formati della cantina"):
        collegamento_a(page, "Gestisci formati ed EAN", casa).click()
        expect(page.get_by_role("heading", name="Formati ed EAN")).to_be_visible()
    with nav.controllo("/app/wine-formats", "Accedi a Codifico", "porta al sito ufficiale di GS1 Italy"):
        nav.ammetti("codifico.gs1it.org")
        nav.ammetti("ERR_FAILED")
        with page.expect_request("https://codifico.gs1it.org/") as richiesta:
            collegamento_a(page, "Accedi a Codifico", "https://codifico.gs1it.org/").click()
        assert richiesta.value.is_navigation_request()


def prova_salva_un_formato(nav, db, cantina):
    page, vino, codice = nav.page, crea_vino(db, cantina), ean(cantina["id"])
    entra(nav, cantina)
    page.goto("/app/wine-formats")

    def salva(capacita, cifre):
        page.get_by_label("Capacità (ml)").fill(capacita)
        page.get_by_label("GTIN/EAN già assegnato (opzionale)").fill(cifre)
        page.get_by_role("button", name="Salva formato").click()

    def salvati():
        return [tuple(r.values()) for r in db.execute("SELECT volume_ml, gtin FROM wine_trade_formats WHERE wine_master_id=%s", (vino,))]

    sbagliato = codice[:-1] + str((int(codice[-1]) + 1) % 10)
    for cifre, messaggio in ((sbagliato, "Cifra di controllo GTIN non valida."), ("123", "Il GTIN deve contenere 8, 12, 13 o 14 cifre.")):
        with nav.controllo("/app/wine-formats", "Salva formato", f"«{messaggio}» e niente salvato"):
            salva("750", cifre)
            expect(page.get_by_text(messaggio)).to_be_visible()
            assert salvati() == []
    with nav.controllo("/app/wine-formats", "Salva formato", "capacità fuori misura: il browser ferma l'invio"):
        salva("9000", codice)
        assert page.get_by_label("Capacità (ml)").evaluate("e => e.validity.rangeOverflow")
        assert salvati() == []
    with nav.controllo("/app/wine-formats", "Salva formato", "formato salvato una volta sola, anche con un doppio clic"):
        page.get_by_label("Capacità (ml)").fill("750")
        page.get_by_role("button", name="Salva formato").dblclick()
        expect(page.get_by_text("Formato salvato.")).to_be_visible()
        expect(page.locator("main li", has_text="0" + codice)).to_contain_text(VINO)
        assert salvati() == [(750, "0" + codice)]


def prova_importa_da_excel(nav, db, cantina, tmp_path):
    page, vino, codice = nav.page, crea_vino(db, cantina), ean(cantina["id"])
    entra(nav, cantina)
    page.goto("/app/wine-formats")
    campo = page.get_by_label("File Excel .xlsx con GTIN, vino, capacità e unità di misura")
    with nav.controllo("/app/wine-formats", "Vedi anteprima", "un file che non è Excel viene rifiutato"):
        campo.set_input_files({"name": "finto.xlsx", "mimeType": "application/octet-stream", "buffer": b"non e' un foglio"})
        page.get_by_role("button", name="Vedi anteprima").click()
        expect(page.get_by_text("Il file non è un Excel .xlsx leggibile.")).to_be_visible()
    with nav.controllo("/app/wine-formats", "Scarica il modello Excel", "foglio valido con il vino già scritto"):
        nome, contenuto = scarica(page, page.get_by_role("link", name="Scarica il modello Excel"))
        assert nome == "qrfacile-formati-ean.xlsx"
        libro = load_workbook(io.BytesIO(contenuto))
        assert [c.value for c in libro.active[2]] == [None, VINO, None, "ml"]
    libro.active["A2"], libro.active["C2"] = codice, 750
    compilato = tmp_path / "compilato.xlsx"
    libro.save(compilato)
    with nav.controllo("/app/wine-formats", "Vedi anteprima", "mostra la riga da importare senza salvarla"):
        campo.set_input_files(compilato)
        page.get_by_role("button", name="Vedi anteprima").click()
        expect(testo_pagina(page)).to_contain_text(f"{VINO} · 750 ml · 0{codice} · Da importare")
        assert db.execute("SELECT count(*) AS n FROM wine_trade_formats WHERE wine_master_id=%s", (vino,)).fetchone()["n"] == 0
    with nav.controllo("/app/wine-formats/import", "Torna ai formati", "si può tornare indietro senza importare"):
        collegamento_a(page, "Torna ai formati", f"/app/wine-formats?winery_id={cantina['cantina_id']}").click()
        expect(testo_pagina(page)).to_contain_text("La cantina non ha ancora salvato formati.")
    campo.set_input_files(compilato)
    page.get_by_role("button", name="Vedi anteprima").click()
    with nav.controllo("/app/wine-formats/import", "Conferma 1 formati", "abbinamento salvato e mostrato"):
        page.get_by_role("button", name="Conferma 1 formati").click()
        expect(page.get_by_text("Formati importati.")).to_be_visible()
        righe = db.execute("SELECT volume_ml, gtin FROM wine_trade_formats WHERE wine_master_id=%s", (vino,)).fetchall()
        assert [tuple(r.values()) for r in righe] == [(750, "0" + codice)]


# ------------------------------------------------------------------ stampa in cantina


def prova_link_della_stampa(nav, cantina, lotto):
    page = nav.page
    entra(nav, cantina)
    with Errori() as errori:
        for pagina, partenza, elemento, href, testo in (
            ("/app/wine/…", f"/app/wine/{lotto['w']}", "Stampa GS1", lotto["stampa"], STAMPA),
            ("/app/wine/…/stampa", lotto["stampa"], "Prepara la retroetichetta", f"/app/wine/{lotto['w']}/retro", "Bozza in piano"),
            ("/app/wine/…/stampa", lotto["stampa"], "Apri l’etichetta pubblicata", lotto["url"], VINO),
        ):
            with errori.voce(elemento), nav.controllo(pagina, elemento, f"si apre {href} con «{testo}»"):
                page.goto(partenza)
                collegamento_a(page, elemento, href).click()
                expect(page).to_have_url(arrivo(href.removeprefix(BASE)))
                expect(testo_pagina(page)).to_contain_text(testo, use_inner_text=True, ignore_case=True)


def prova_profilo_di_stampa(nav, db, cantina, lotto):
    page = nav.page
    entra(nav, cantina)
    page.goto(lotto["stampa"])
    modulo = page.locator("form", has=page.get_by_role("button", name="Salva profilo"))
    with nav.controllo("/app/wine/…/stampa", "Salva profilo", "profilo salvato con le misure scritte e subito scelto"):
        modulo.get_by_label("Larghezza (mm)").fill("90")
        modulo.get_by_label("Altezza (mm)").fill("45")
        modulo.get_by_label("Risoluzione ZPL").select_option("300")
        modulo.get_by_label("Nome del profilo da salvare").fill("Rotolo grande")
        modulo.get_by_role("button", name="Salva profilo").click()
        expect(page).to_have_url(re.compile(r"\?profile=\d+$"))
        riga = db.execute("SELECT id, name, width_mm, height_mm, dpi FROM winery_print_profiles WHERE winery_id=%s", (cantina["cantina_id"],)).fetchone()
        assert tuple(riga.values())[1:] == ("Rotolo grande", 90, 45, 300)
        expect(page.locator("#roll-width")).to_have_value("90")
    with nav.controllo("/app/wine/…/stampa", "Usa profilo", "tornando alla pagina le misure del profilo compilano il modulo"):
        page.goto(lotto["stampa"])
        expect(page.locator("#roll-width")).to_have_value("75")
        page.get_by_label("Profilo rotolo").select_option(label="Rotolo grande")
        page.get_by_role("button", name="Usa profilo").click()
        expect(page).to_have_url(re.compile(f"profile={riga['id']}$"))
        assert [page.locator(f"#roll-{c}").input_value() for c in ("width", "height", "dpi")] == ["90", "45", "300"]


def prova_file_di_stampa(nav, cantina, lotto):
    page = nav.page
    entra(nav, cantina)
    page.goto(lotto["stampa"])
    attesi = {lotto["url"], lotto["ean"]}
    with nav.controllo("/app/wine/…/stampa", "PDF", "una pagina da 75 × 35 mm con QR ed EAN di questo lotto"):
        nome, pdf = scarica(page, page.get_by_role("button", name="PDF", exact=True))
        assert nome == f"qrfacile-{lotto['w']}.pdf" and codici(pdf) == attesi
        documento = pypdfium2.PdfDocument(pdf)
        misure = [round(x * 25.4 / 72) for x in documento[0].get_size()]
        documento.close()
        assert misure == [75, 35]
    with nav.controllo("/app/wine/…/stampa", "ZPL", "comandi di stampa completi, con il numero di copie richiesto"):
        page.locator("#print-copies").fill("3")
        nome, zpl = scarica(page, page.get_by_role("button", name="ZPL", exact=True))
        testo = zpl.decode("ascii")
        assert nome.endswith(".zpl") and testo.startswith("^XA^PW") and testo.rstrip().endswith("^PQ3^XZ")
        assert int(re.search(r"\^PW(\d+)", testo).group(1)) == pytest.approx(75 / 25.4 * 203, abs=2)
    with nav.controllo("/app/wine/…/stampa", "SVG", "disegno valido con il solo QR scelto"):
        page.get_by_label("Simboli").select_option("qr")
        nome, svg = scarica(page, page.get_by_role("button", name="SVG", exact=True))
        assert nome.endswith(".svg") and leggi_svg(nav, svg[svg.index(b"<svg"):]) == lotto["url"]
    with nav.controllo("/app/wine/…/stampa", "PDF", "rotolo troppo piccolo: spiega che cosa cambiare"):
        nav.ammetti("422")
        page.locator("#roll-width").fill("20")
        page.locator("#roll-height").fill("20")
        page.get_by_role("button", name="PDF", exact=True).click()
        expect(testo_pagina(page)).to_contain_text("Rotolo troppo piccolo per i simboli selezionati")
    with nav.controllo("/app/wine/…/stampa/file", "Torna alla stampa", "si torna alle impostazioni di stampa"):
        collegamento_a(page, "Torna alla stampa", lotto["stampa"], "body").click()
        expect(page.get_by_role("heading", name=STAMPA)).to_be_visible()


def prova_anteprima_e_stampa(nav, cantina, lotto):
    page = nav.page
    entra(nav, cantina)
    page.goto(lotto["stampa"])
    with nav.controllo("/app/wine/…/stampa", "Anteprima e stampa", "una immagine per copia, nella misura del rotolo"):
        page.locator("#print-copies").fill("2")
        page.get_by_role("button", name="Anteprima e stampa").click()
        expect(page.get_by_role("heading", name="Anteprima di stampa")).to_be_visible()
        immagini = page.get_by_alt_text("Etichetta")
        expect(immagini).to_have_count(2)
        page.wait_for_function("e => e.complete && e.naturalWidth > 0", arg=immagini.first.element_handle())
        assert immagini.first.evaluate("e => e.clientWidth") == pytest.approx(75 / 25.4 * 96, abs=2)
    with nav.controllo("/app/wine/…/stampa/file", "Stampa", "si apre la stampa del browser"):
        page.evaluate("window.print = () => { document.body.dataset.stampata = 'si'; }")
        page.get_by_role("button", name="Stampa", exact=True).click()
        expect(page.locator("body")).to_have_attribute("data-stampata", "si")


def prova_controllo_della_bozza(nav, cantina, lotto):
    page = nav.page
    entra(nav, cantina)
    page.goto(lotto["stampa"])
    _, giusto = scarica(page, page.get_by_role("button", name="PDF", exact=True))
    page.goto(f"/app/wine/{lotto['w']}/export")
    _, diverso = scarica(page, page.get_by_role("link", name="Scarica PDF per la tipografia"))
    with Errori() as errori:
        for nome, contenuto, attesi in (
            ("la bozza giusta", giusto, ("QR GS1 · Corretto", "EAN-13 · Corretto")),
            ("il QR di un altro indirizzo", diverso, ("QR GS1 · Difformità", "EAN-13 · Non verificabile")),
            ("un file che non è un PDF", b"non e' un PDF", ("Carica una bozza PDF di massimo 5 MB.",)),
        ):
            with errori.voce(nome), nav.controllo("/app/wine/…/stampa", "Controlla QR ed EAN", f"{nome}: esito giusto"):
                page.goto(lotto["stampa"])
                page.get_by_label("Bozza PDF").set_input_files({"name": "bozza.pdf", "mimeType": "application/pdf", "buffer": contenuto})
                page.get_by_role("button", name="Controlla QR ed EAN").click()
                expect(page.get_by_role("heading", name="Controllo bozza PDF")).to_be_visible()
                for atteso in attesi:
                    expect(testo_pagina(page)).to_contain_text(atteso)
    with nav.controllo("/app/wine/…/stampa/controlla", "Torna alla stampa", "si torna alle impostazioni di stampa"):
        collegamento_a(page, "Torna alla stampa", lotto["stampa"]).click()
        expect(page.get_by_role("heading", name=STAMPA)).to_be_visible()


@pytest.mark.parametrize("stile", ["avorio", "lineare", "salvia"])
def prova_retroetichetta(nav, cantina, lotto, stile):
    page = nav.page
    entra(nav, cantina)
    page.goto(f"/app/wine/{lotto['w']}/retro")
    with nav.controllo("/app/wine/…/retro", "Aggiorna anteprima e stima", f"modello {stile}: anteprima visibile"):
        page.get_by_label("Modello grafico").select_option(stile)
        page.get_by_role("button", name="Aggiorna anteprima e stima").click()
        expect(page).to_have_url(re.compile(f"stile={stile}"))
        bozza = page.locator(".retro-flat img")
        page.wait_for_function("e => e.complete && e.naturalWidth > 0", arg=bozza.element_handle())
    with nav.controllo("/app/wine/…/retro", "Scarica bozza PDF", "75 × 95 mm, con il QR e l'EAN di questo lotto"):
        nome, pdf = scarica(page, page.get_by_role("link", name="Scarica bozza PDF"))
        assert nome == "retroetichetta-bozza.pdf" and codici(pdf) == {lotto["url"], lotto["ean"]}
        documento = pypdfium2.PdfDocument(pdf)
        misure = [round(x * 25.4 / 72) for x in documento[0].get_size()]
        documento.close()
        assert misure == [75, 95]


def prova_studio_senza_permesso_di_scaricare(nav, db, cantina, nuovo_studio, lotto):
    page, studio = nav.page, nuovo_studio()
    collega(db, cantina, studio)
    assegna(db, lotto["l"], studio)
    entra(nav, studio)
    with nav.controllo("/app/wine/…", "Stampa GS1", "senza permesso di scaricare il pulsante non c'è e la pagina è chiusa", "studio"):
        page.goto(f"/app/wine/{lotto['w']}")
        expect(page.get_by_text("Per scaricare il QR chiedi il permesso alla cantina.").first).to_be_visible()
        nav.ammetti("403")
        assert page.goto(lotto["stampa"]).status == 403
        page.goto(f"/app/wine/{lotto['w']}")
        assert page.locator(f'main a[href="{lotto["stampa"]}"]').count() == 0


def prova_lotto_non_pronto_per_la_stampa(nav, cantina, prepara):  # noqa: F811
    dati, page = prepara("pubblicato"), nav.page
    entra(nav, cantina)
    with nav.controllo("/app/wine/…", "Stampa GS1", "senza GTIN la pagina dice che cosa manca"):
        nav.ammetti("409")
        page.goto(f"/app/wine/{dati['w']}")
        collegamento_a(page, "Stampa GS1", f"/app/wine/{dati['w']}/stampa").click()
        expect(testo_pagina(page)).to_contain_text("serve un lotto pubblicato associato a un formato con GTIN")
