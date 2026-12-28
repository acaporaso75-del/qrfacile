"""Area 2: dal login al primo QR pubblicato, letto con un decoder e riaperto."""
from __future__ import annotations

import io
import re
import time
import zipfile

import pypdfium2
import pytest
import zxingcpp
from ambiente import BASE
from PIL import Image, ImageDraw
from playwright.sync_api import expect

pytestmark = pytest.mark.area("primo_qr")
VINO = "Falanghina Colle Alto"


def figura(formato, colore):
    immagine = Image.new("RGB", (900, 1200), colore)
    ImageDraw.Draw(immagine).rectangle((150, 300, 750, 900), fill="white")
    uscita = io.BytesIO()
    immagine.save(uscita, formato)
    return uscita.getvalue()


def leggi_qr(immagine):
    trovati = zxingcpp.read_barcodes(immagine.convert("RGB"))
    assert len(trovati) == 1, f"QR trovati: {len(trovati)}"
    return trovati[0].text


def leggi_pdf(dati):
    documento = pypdfium2.PdfDocument(dati)
    try:
        assert len(documento) == 1
        return leggi_qr(documento[0].render(scale=4).to_pil())
    finally:
        documento.close()


def leggi_svg(nav, dati):
    page = nav.nuovo_contesto().new_page()
    page.set_content(f"<body style='margin:20px;background:#fff'>{dati.decode().split('?>', 1)[-1]}</body>")
    page.locator("svg").evaluate("e => { e.setAttribute('width', '340'); e.setAttribute('height', '340'); }")
    return leggi_qr(Image.open(io.BytesIO(page.locator("body").screenshot())))


def scarica(page, elemento):
    with page.expect_download() as attesa:
        elemento.click()
    scaricato = attesa.value
    assert scaricato.failure() is None
    with open(scaricato.path(), "rb") as file:
        return scaricato.suggested_filename, file.read()


def vino(db, wine_id):
    return db.execute(
        "SELECT q.*, i.slug, i.status FROM qr_wines q JOIN qr_items i ON i.id=q.qr_item_id WHERE q.id=%s", (wine_id,)
    ).fetchone()


def crediti(db, cantina):
    return db.execute(
        "SELECT sum(delta) AS n FROM available_credit_ledger WHERE user_id=%s AND credit_type='wine'", (cantina["id"],)
    ).fetchone()["n"]


@pytest.fixture
def bozza(db, cantina):
    """Lotto vuoto inserito nel database, per le prove che partono da una bozza."""
    adesso = int(time.time())
    slug = f"PROVA{cantina['id']:05d}"
    qr = db.execute(
        """INSERT INTO qr_items (owner_user_id, winery_id, qr_type, status, slug, title, has_back, public_path, created_at, updated_at)
           VALUES (%s,%s,'cantina','bozza',%s,%s,1,%s,%s,%s) RETURNING id""",
        (cantina["id"], cantina["cantina_id"], slug, VINO, f"/e/{slug}", adesso, adesso),
    ).fetchone()["id"]
    return db.execute(
        """INSERT INTO qr_wines (qr_item_id, winery_id, wine_name, vintage, lot, alcohol, volume_ml, expires_at, created_at, updated_at)
           VALUES (%s,%s,%s,'2025','L01','13,5',750,%s,%s,%s) RETURNING id""",
        (qr, cantina["cantina_id"], VINO, adesso + 10 * 365 * 86400, adesso, adesso),
    ).fetchone()["id"]


def entra(nav, cantina):
    nav.entra(cantina["email"], cantina["parola"])
    expect(nav.page).to_have_url(re.compile("/app/dashboard"))


def sezione(page, chiave):
    scheda = page.locator(f"[data-tab={chiave}]")
    scheda.click()
    expect(scheda).to_have_attribute("aria-selected", "true")


def compila_nutrizione(page):
    sezione(page, "nutrition")
    page.get_by_label("Gradazione alcolica (% vol)*").fill("13,5")
    page.get_by_label("Zuccheri residui (g/l)*").fill("2")
    page.get_by_role("button", name="Calcola", exact=True).click()
    expect(page.locator("[data-est-result]")).to_contain_text("312 kJ / 75 kcal")
    page.get_by_role("button", name="Usa questi valori").click()
    expect(page.locator("#nutrition-energy-kj")).to_have_value("312")
    expect(page.locator("#nutrition-energy-kcal")).to_have_value("75")


def compila_riciclo(page):
    sezione(page, "recycling")
    page.get_by_role("button", name=re.compile("^Bottiglia verde \\+ tappo in sughero")).click()
    expect(page.locator("input[name=rec_bottle_code]")).to_have_value("GL 71")
    expect(page.locator("input[name=rec_closure_code]")).to_have_value("FOR 51")


def carica(page, lato, nome, tipo, dati):
    page.locator(f"#image-upload-{lato}").set_input_files({"name": nome, "mimeType": tipo, "buffer": dati})
    page.locator("form.imagesUploadForm", has=page.locator(f"#image-upload-{lato}")).locator("button[type=submit]").click()


def carica_fronte(nav, wine_id):
    nav.page.goto(f"/app/wine/{wine_id}/images")
    carica(nav.page, "front", "fronte.png", "image/png", figura("PNG", "#7a1230"))
    expect(nav.page.get_by_text("Caricato", exact=False).first).to_be_visible()


def prova_dal_login_al_qr_pubblicato(nav, app, db, cantina):
    page = nav.page
    with nav.controllo("/login", "Entra", "dashboard della cantina"):
        entra(nav, cantina)

    with nav.controllo("/app/new-wine-master", "Crea etichetta", "vino salvato e già scelto nel nuovo lotto"):
        page.locator('a[href="/app/new-wine-master"]:visible').first.click()
        page.get_by_label("Nome etichetta/prodotto", exact=True).fill(VINO)
        page.get_by_role("button", name="Crea etichetta", exact=True).click()
        expect(page).to_have_url(re.compile("/app/new-wine\\?"))
        master = db.execute("SELECT id, name FROM wines_master WHERE winery_id=%s", (cantina["cantina_id"],)).fetchall()
        assert [m["name"] for m in master] == [VINO]
        expect(page.locator("#wine-master-id")).to_have_value(str(master[0]["id"]))

    with nav.controllo("/app/new-wine", "Crea lotto + QR", "lotto salvato, QR assegnato, un credito usato"):
        page.get_by_label("Annata (se dichiarata in etichetta)").fill("2025")
        page.get_by_label("Codice lotto").fill("L001/7")
        page.get_by_label("Grado alcolico (% vol)").fill("13,5")
        page.get_by_role("button", name="Crea lotto + QR").click()
        expect(page).to_have_url(re.compile(r"/app/wine/\d+$"))
        wine_id = int(page.url.rsplit("/", 1)[1])
        riga = vino(db, wine_id)
        assert (riga["wine_name"], riga["vintage"], riga["lot"], riga["alcohol"], riga["volume_ml"]) == (VINO, "2025", "L001/7", "13,5", 750)
        assert riga["status"] == "bozza" and riga["slug"]
        assert crediti(db, cantina) == 2
    indirizzo = f"{BASE}/e/{riga['slug']}"

    with nav.controllo("/e/…", "pagina pubblica prima della pubblicazione", "non mostra i dati del vino", "consumatore"):
        esterno = nav.nuovo_contesto().new_page()
        esterno.goto(indirizzo)
        expect(esterno.get_by_text("Etichetta non ancora pubblicata", exact=True)).to_be_visible()
        expect(esterno.get_by_text(VINO)).to_have_count(0)

    page.goto(f"/app/wine/{wine_id}/compliance")
    for nome in ("Uva", "Anidride solforosa"):
        with nav.controllo("/app/wine/…/compliance", "Aggiungi ingrediente", f"«{nome}» salvato e visibile"):
            page.get_by_role("textbox", name="Aggiungi ingrediente").fill(nome)
            page.get_by_role("button", name="Aggiungi ingrediente").click()
            expect(page.locator(".complianceChip", has_text=nome)).to_be_visible()
            assert db.execute(
                """SELECT 1 FROM wine_ingredients w JOIN ingredients_master m ON m.id=w.ingredient_id
                   WHERE w.wine_id=%s AND m.name=%s""", (wine_id, nome)).fetchone()
    with nav.controllo("/app/wine/…/compliance", "Aggiungi allergene", "«Solfiti» salvato e visibile"):
        page.get_by_role("textbox", name="Aggiungi allergene").fill("Solfiti")
        page.get_by_role("button", name="Aggiungi allergene").click()
        expect(page.locator(".complianceChip", has_text="Solfiti")).to_be_visible()
        assert db.execute("SELECT count(*) AS n FROM wine_allergens WHERE wine_id=%s", (wine_id,)).fetchone()["n"] == 1

    with nav.controllo("/app/wine/…/compliance", "Calcola + Usa questi valori", "stima 312 kJ / 75 kcal riportata nel modulo"):
        compila_nutrizione(page)
    with nav.controllo("/app/wine/…/compliance", "scelta rapida dell'imballaggio", "materiali e codici compilati"):
        compila_riciclo(page)
    with nav.controllo("/app/wine/…/compliance", "Salva", "nutrizione e riciclo salvati nel database"):
        page.get_by_role("button", name="Salva", exact=True).click()
        expect(page.get_by_text("Dati salvati correttamente")).to_be_visible()
        valori = db.execute("SELECT * FROM wine_nutrition WHERE wine_id=%s", (wine_id,)).fetchone()
        assert [float(valori[c]) for c in ("energy_kj", "energy_kcal", "carbs", "sugars", "salt")] == [312, 75, 0.2, 0.2, 0]
        codici = db.execute("SELECT component, code FROM wine_recycle_items WHERE wine_id=%s", (wine_id,)).fetchall()
        assert {c["component"]: c["code"] for c in codici} == {"bottle": "GL 71", "closure": "FOR 51", "capsule": "ALU 41", "label": "PAP 22"}

    page.goto(f"/app/wine/{wine_id}/images")
    for lato, titolo, nome, tipo, dati in (
        ("front", "Fronte", "fronte.png", "image/png", figura("PNG", "#7a1230")),
        ("back", "Retro", "retro.jpg", "image/jpeg", figura("JPEG", "#1f4d3a")),
    ):
        with nav.controllo("/app/wine/…/images", f"Carica e mostra anteprima ({titolo})", "file validi salvati e anteprima visibile"):
            carica(page, lato, nome, tipo, dati)
            miniatura = page.locator(f'.imagesPreviewBox img[alt="{titolo}"]')
            expect(miniatura).to_be_visible()
            page.wait_for_function("e => e.complete && e.naturalWidth > 0", arg=miniatura.element_handle())
            percorsi = db.execute("SELECT * FROM wine_assets WHERE wine_id=%s AND kind=%s", (wine_id, lato)).fetchone()
            assert (app / percorsi["img_original"]).read_bytes() == dati
            for colonna, formato in (("img_optimized", "JPEG"), ("img_thumb", "WEBP")):
                with Image.open(app / percorsi[colonna]) as salvata:
                    assert salvata.format == formato
                    salvata.load()

    with nav.controllo("/app/wine/…/compliance", "Salva e continua", "controllo finale senza dati mancanti"):
        page.get_by_role("link", name="Salva e continua").click()
        expect(page).to_have_url(re.compile("/compliance"))
        page.get_by_role("button", name="Salva e continua").click()
        expect(page).to_have_url(re.compile(f"/app/wine/{wine_id}/review"))
        expect(page.get_by_text("Stato: Pronto per la pubblicazione")).to_be_visible()
        expect(page.get_by_text("Nessun dato mancante.")).to_be_visible()
        for testo in ("Uva", "Anidride solforosa", "Solfiti", "312 kJ · 75 kcal"):
            expect(page.locator(".card", has_text=testo).first).to_be_visible()

    with nav.controllo("/app/wine/…/review", "Mobile / Desktop dell'anteprima", "l'anteprima mostra il vino e cambia larghezza"):
        riquadro = page.locator("[data-preview-frame-wrap]")
        page.get_by_role("button", name="Mobile", exact=True).click()
        assert riquadro.evaluate("e => e.style.maxWidth") == "390px"
        page.get_by_role("button", name="Desktop", exact=True).click()
        assert riquadro.evaluate("e => e.style.maxWidth") == "100%"
        anteprima = page.frame_locator('iframe[title="Anteprima pagina pubblica del vino"]')
        expect(anteprima.get_by_role("heading", level=1)).to_have_text(VINO)

    with nav.controllo("/app/wine/…/review", "Pubblica etichetta", "vino attivo, controllo archiviato e conferma"):
        page.get_by_role("button", name="Pubblica etichetta").first.click()
        expect(page).to_have_url(re.compile(f"/app/wine/{wine_id}/complete"))
        expect(page.get_by_text("Etichetta pubblicata correttamente")).to_be_visible()
        assert vino(db, wine_id)["status"] == "attiva"
        replica = db.execute("SELECT publishable, reason FROM wine_compliance_replays WHERE wine_id=%s", (wine_id,)).fetchall()
        assert [(r["publishable"], r["reason"]) for r in replica] == [(True, "publication")]
        assert crediti(db, cantina) == 2

    with nav.controllo("/app/wine/…/complete", "Apri pagina pubblica", "si apre la pagina pubblica di questo vino"):
        with nav.contesto.expect_page() as attesa:
            page.get_by_role("link", name="Apri pagina pubblica").click()
        attesa.value.wait_for_load_state()
        assert attesa.value.url == indirizzo
        attesa.value.close()

    with nav.controllo("/app/wine/…/complete", "Scarica QR", "PNG valido che porta alla pagina giusta"):
        nome, dati = scarica(page, page.get_by_role("link", name="Scarica QR"))
        assert nome.endswith(".png")
        letto = leggi_qr(Image.open(io.BytesIO(dati)))
        assert letto == indirizzo
    with nav.controllo("/app/wine/…/complete", "Esporta PDF", "PDF valido che porta alla pagina giusta"):
        nome, dati = scarica(page, page.get_by_role("link", name="Esporta PDF"))
        assert nome.endswith(".pdf") and leggi_pdf(dati) == indirizzo

    page.goto(f"/app/wine/{wine_id}/export")
    with nav.controllo("/app/wine/…/export", "Scarica PDF per la tipografia", "PDF valido che porta alla pagina giusta"):
        nome, dati = scarica(page, page.get_by_role("link", name="Scarica PDF per la tipografia"))
        assert nome.endswith("_A4.pdf") and leggi_pdf(dati) == indirizzo
    with nav.controllo("/app/wine/…/export", "ZIP completo", "cinque file validi, tutti con lo stesso QR"):
        page.locator("details.exportAdvanced > summary").click()
        nome, dati = scarica(page, page.locator("a.exportDownloadCard", has_text="ZIP completo"))
        assert nome.endswith(".zip")
        with zipfile.ZipFile(io.BytesIO(dati)) as archivio:
            assert archivio.testzip() is None
            nomi = archivio.namelist()
            assert sorted(n.rsplit(".", 1)[1] for n in nomi) == ["pdf", "pdf", "png", "png", "svg"]
            for voce in nomi:
                contenuto = archivio.read(voce)
                if voce.endswith(".png"):
                    valore = leggi_qr(Image.open(io.BytesIO(contenuto)))
                elif voce.endswith(".pdf"):
                    valore = leggi_pdf(contenuto)
                else:
                    valore = leggi_svg(nav, contenuto)
                assert valore == indirizzo, voce

    with nav.controllo("/e/…", "QR letto dal decoder", "un consumatore vede tutti i dati del vino pubblicato", "consumatore"):
        esterno = nav.nuovo_contesto().new_page()
        risposta = esterno.goto(letto)
        assert risposta.status == 200
        expect(esterno.get_by_role("heading", level=1)).to_have_text(VINO)
        testo = esterno.locator("body").inner_text().lower()
        for atteso in (cantina["nome"], "2025", "L001/7", "13,5%", "750 ml", "Uva", "Anidride solforosa", "Solfiti", "312", "75", "GL 71", "FOR 51", "ALU 41", "PAP 22", "Pagina attiva"):
            assert atteso.lower() in testo, f"manca «{atteso}» nella pagina pubblica"
        assert "informazioni in aggiornamento" not in testo and "in compilazione" not in testo
        esterno.wait_for_load_state("networkidle")
        immagini = esterno.locator('img[src*="/uploads/wine_assets/"]')
        assert immagini.count() >= 2
        for indice in range(immagini.count()):
            immagini.nth(indice).scroll_into_view_if_needed()
            esterno.wait_for_function("e => e.complete && e.naturalWidth > 0", arg=immagini.nth(indice).element_handle())
        larghezza = esterno.evaluate("[document.documentElement.scrollWidth, document.documentElement.clientWidth]")
        assert larghezza[0] <= larghezza[1], f"la pagina pubblica esce dallo schermo: {larghezza}"


def prova_pubblicazione_lascia_traccia_nel_registro(nav, db, cantina, bozza):
    page = nav.page
    db.execute("INSERT INTO wine_meta (wine_id, extra_ingredients) VALUES (%s,'Uva')", (bozza,))
    db.execute("INSERT INTO wine_allergens (wine_id, custom_text) VALUES (%s,'Solfiti')", (bozza,))
    db.execute("INSERT INTO wine_nutrition (wine_id, energy_kj, energy_kcal) VALUES (%s,312,75)", (bozza,))
    db.execute("INSERT INTO wine_recycle_items (wine_id, component, product, code) VALUES (%s,'bottle','Vetro verde','GL 71')", (bozza,))
    entra(nav, cantina)
    page.goto(f"/app/wine/{bozza}/review")
    with nav.controllo("/app/wine/…/review", "Pubblica etichetta", "l'evento wine_published è scritto in audit_log"):
        page.get_by_role("button", name="Pubblica etichetta").first.click()
        expect(page.get_by_text("Etichetta pubblicata correttamente")).to_be_visible()
        azioni = [r["action"] for r in db.execute("SELECT action FROM audit_log WHERE entity_id=%s AND user_id=%s", (bozza, cantina["id"]))]
        assert "wine_published" in azioni, f"eventi trovati: {azioni}"


def prova_bozza_vuota_non_si_pubblica(nav, db, cantina, bozza):
    page = nav.page
    entra(nav, cantina)
    page.goto(f"/app/wine/{bozza}/review")
    with nav.controllo("/app/wine/…/review", "controllo finale di una bozza vuota", "dati mancanti elencati e nessun pulsante Pubblica"):
        expect(page.get_by_text("Stato: Dati da completare")).to_be_visible()
        for regola in ("Ingredienti mancanti", "Valore energetico incompleto", "Informazioni ambientali assenti"):
            expect(page.get_by_text(regola).first).to_be_visible()
        expect(page.get_by_role("button", name="Pubblica etichetta")).to_have_count(0)
    with nav.controllo("/app/wine/…/review", "Correggi dati", "si apre la pagina dei dati e il vino resta bozza"):
        page.get_by_role("link", name="Correggi dati").first.click()
        expect(page).to_have_url(re.compile(f"/app/wine/{bozza}/compliance"))
        assert vino(db, bozza)["status"] == "bozza"


def prova_ingrediente_libero_non_si_perde(nav, db, cantina, bozza):
    page = nav.page
    entra(nav, cantina)
    page.goto(f"/app/wine/{bozza}/compliance")
    with nav.controllo("/app/wine/…/compliance", "Aggiungi ingrediente", "un ingrediente fuori catalogo viene salvato come testo libero"):
        page.get_by_role("textbox", name="Aggiungi ingrediente").fill("Tannino di castagno")
        page.get_by_role("button", name="Aggiungi ingrediente").click()
        expect(page.get_by_text("Ingrediente aggiunto")).to_be_visible()
        meta = db.execute("SELECT extra_ingredients FROM wine_meta WHERE wine_id=%s", (bozza,)).fetchone()
        assert meta["extra_ingredients"] == "Tannino di castagno"
    with nav.controllo("/app/wine/…/compliance", "Salva", "l'ingrediente libero resta salvato dopo aver completato gli altri dati"):
        compila_nutrizione(page)
        page.get_by_role("button", name="Salva", exact=True).click()
        expect(page.get_by_text("Dati salvati correttamente")).to_be_visible()
        meta = db.execute("SELECT extra_ingredients FROM wine_meta WHERE wine_id=%s", (bozza,)).fetchone()
        assert meta["extra_ingredients"] == "Tannino di castagno", f"salvato: {meta['extra_ingredients']!r}"


def prova_aggiungere_un_ingrediente_non_chiede_di_uscire(nav, cantina, bozza):
    page = nav.page
    entra(nav, cantina)
    page.goto(f"/app/wine/{bozza}/compliance")
    with nav.controllo("/app/wine/…/compliance", "Aggiungi ingrediente", "nessuna finestra «modifiche non salvate» mentre si salva"):
        page.get_by_role("textbox", name="Aggiungi ingrediente").press_sequentially("Uva")
        page.get_by_role("button", name="Aggiungi ingrediente").click()
        expect(page.locator(".complianceChip", has_text="Uva")).to_be_visible()
        assert nav.finestre == [], f"finestre comparse: {nav.finestre}"


def prova_ingredienti_liberi_e_scheda_vino_concordi(nav, db, cantina, bozza):
    page = nav.page
    entra(nav, cantina)
    page.goto(f"/app/wine/{bozza}/compliance")
    page.get_by_role("textbox", name="Aggiungi allergene").fill("Solfiti")
    page.get_by_role("button", name="Aggiungi allergene").click()
    expect(page.locator(".complianceChip", has_text="Solfiti")).to_be_visible()
    page.get_by_label("Extra ingredienti", exact=True).fill("Uva, conservanti: anidride solforosa")
    compila_nutrizione(page)
    compila_riciclo(page)
    page.get_by_role("button", name="Salva", exact=True).click()
    expect(page.get_by_text("Dati salvati correttamente")).to_be_visible()
    carica_fronte(nav, bozza)
    with nav.controllo("/app/wine/…/review", "controllo finale", "con gli ingredienti in testo libero il vino è pronto"):
        page.goto(f"/app/wine/{bozza}/review")
        expect(page.get_by_text("Stato: Pronto per la pubblicazione")).to_be_visible()
    with nav.controllo("/app/wine/…", "Stato etichetta", "anche la scheda vino dice che è pronto e offre Pubblica"):
        page.goto(f"/app/wine/{bozza}")
        expect(page.get_by_text("Etichetta pronta per la pubblicazione")).to_be_visible()
        expect(page.get_by_role("button", name="Pubblica", exact=True)).to_be_visible()


def _energia_sbagliata(nav, cantina, wine_id):
    page = nav.page
    entra(nav, cantina)
    page.goto(f"/app/wine/{wine_id}/compliance")
    sezione(page, "nutrition")
    page.locator("#nutrition-energy-kj").fill("300")
    page.locator("#nutrition-energy-kcal").fill("300")
    page.get_by_role("button", name="Salva", exact=True).click()
    return page.locator(".note", has_text="kJ e kcal non sono coerenti")


def prova_energia_incoerente_non_si_salva(nav, db, cantina, bozza):
    with nav.controllo("/app/wine/…/compliance", "Salva", "kJ e kcal incoerenti: messaggio chiaro e niente salvato"):
        expect(_energia_sbagliata(nav, cantina, bozza)).to_be_visible()
        assert db.execute("SELECT 1 FROM wine_nutrition WHERE wine_id=%s", (bozza,)).fetchone() is None


def prova_energia_incoerente_non_dice_ok(nav, cantina, bozza):
    with nav.controllo("/app/wine/…/compliance", "Salva", "l'errore non è presentato come «OK»"):
        avviso = _energia_sbagliata(nav, cantina, bozza)
        expect(avviso).to_be_visible()
        expect(avviso).not_to_contain_text("OK:", timeout=1000)


def _immagine_finta(nav, cantina, wine_id):
    entra(nav, cantina)
    nav.page.goto(f"/app/wine/{wine_id}/images")
    carica(nav.page, "front", "finta.png", "image/png", b"questo non e' un file immagine " * 10)
    return nav.page.locator(".note", has_text="Immagine non valida")


def prova_immagine_finta_rifiutata(nav, db, cantina, bozza):
    with nav.controllo("/app/wine/…/images", "Carica e mostra anteprima (Fronte)", "un file che non è un'immagine viene rifiutato"):
        expect(_immagine_finta(nav, cantina, bozza)).to_be_visible()
        assert db.execute("SELECT 1 FROM wine_assets WHERE wine_id=%s", (bozza,)).fetchone() is None


def prova_immagine_finta_non_dice_ok(nav, cantina, bozza):
    with nav.controllo("/app/wine/…/images", "Carica e mostra anteprima (Fronte)", "l'errore non è presentato come «OK»"):
        avviso = _immagine_finta(nav, cantina, bozza)
        expect(avviso).to_be_visible()
        expect(avviso).not_to_contain_text("OK:", timeout=1000)
