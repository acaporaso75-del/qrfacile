"""Ricerca etichette: pulsanti per il PDF di stampa e per lo ZIP, con il contenuto vero dei file, per ogni ruolo."""
from __future__ import annotations

import io
import re
import zipfile

import pypdfium2
import pytest
import zxingcpp
from aiuti_collaboratore import crea_lotto
from aiuti_etichette import RICERCA, collegamento_a, crea_etichetta, entra, prepara, testo_pagina  # noqa: F401 - prepara e' una fixture
from ambiente import BASE
from PIL import Image
from passi_comuni2 import assegna, collega, da_lavoro, persona
from playwright.sync_api import expect
from strumenti import leggi_qr, scarica, vino

pytestmark = pytest.mark.area("g5_export")
CERCA, STAMPA, ZIP = "/app/labels/search", "/app/labels/printpack.pdf", "/app/labels/export-zip"
PDF, ARCHIVIO = "Prepara il PDF di stampa", "Scarica lo ZIP dei QR"
NOTA = "LEGGIMI-QR-saltati.txt"
CHIEDI = "Per scaricare il QR chiedi il permesso alla cantina."


def chi_lavora(db, cantina, ruolo):
    return {**cantina, "ruolo": "cantina"} if ruolo == "cantina" else persona(db, ruolo)


def qr_nel_pdf(contenuto):
    """I QR letti, pagina per pagina."""
    documento = pypdfium2.PdfDocument(contenuto)
    try:
        return [[qr.text for qr in zxingcpp.read_barcodes(pagina.render(scale=4).to_pil().convert("RGB"))] for pagina in documento]
    finally:
        documento.close()


def file_nello_zip(contenuto):
    with zipfile.ZipFile(io.BytesIO(contenuto)) as archivio:
        assert archivio.testzip() is None
        return {nome: archivio.read(nome) for nome in archivio.namelist()}


def qr_del_file(contenuto):
    return leggi_qr(Image.open(io.BytesIO(contenuto)))


def cerca(page, testo):
    page.goto(CERCA)
    page.get_by_label("Cerca", exact=True).fill(testo)
    page.get_by_role("button", name="Cerca", exact=True).click()
    expect(page).to_have_url(re.compile(r"/app/labels/search\?q="))


def senza_scorrimento(page):
    page.wait_for_load_state()  # senza lo stile la larghezza non vale
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def pulsante(page, nome):
    return page.get_by_role("link", name=nome, exact=True)


def tante_etichette(db, cantina, w, quante, account=None):
    """Etichette dello stesso vino, con il suo QR e un lotto proprio; la prima e' la piu' vecchia.

    Non sono quelle create da /app/bulk/clone, che hanno un QR nuovo: queste prove non le riguardano."""
    db.execute("""INSERT INTO wine_labels (wine_id, winery_id, qr_item_id, label_type, lot_override, created_at, updated_at)
                  SELECT %s,%s,%s,'back','SERIE-'||n||'-FINE',1,1+n FROM generate_series(1,%s) AS n""",
               (w, cantina["cantina_id"], vino(db, w)["qr_item_id"], quante))
    if account and account["ruolo"] not in ("cantina", "admin"):
        db.execute("""INSERT INTO label_collaborators (wine_label_id, collaborator_user_id, role, can_view, can_export)
                      SELECT id,%s,'studio',TRUE,TRUE FROM wine_labels WHERE wine_id=%s AND lot_override LIKE 'SERIE-%%'""",
                   (account["id"], w))


@pytest.mark.parametrize("ruolo", ["cantina", "collaboratore", "admin"])
def prova_file_dei_risultati(nav, db, cantina, prepara, ruolo):  # noqa: F811
    dati, page, account = prepara("bozza"), nav.page, chi_lavora(db, cantina, ruolo)
    altro = crea_lotto(db, cantina, "Aglianico Scelto", "A7")
    seconda = crea_etichetta(db, cantina, altro)
    if ruolo != "cantina":
        da_lavoro(db, account, cantina, dati["l"])
    if ruolo == "collaboratore":
        assegna(db, seconda, account, export=True)
    primo, scelto = (f"{BASE}/e/{vino(db, w)['slug']}" for w in (dati["w"], altro))
    entra(nav, account)
    for testo, attesi in (("", {primo, scelto}), ("aglianico", {scelto})):
        caso = f"ricerca «{testo or 'tutto'}»: {len(attesi)} QR, proprio quelli dei risultati"
        cerca(page, testo)
        expect(testo_pagina(page)).to_contain_text(f"Etichette scaricabili: {len(attesi)} su {len(attesi)}")
        senza_scorrimento(page)
        with nav.controllo(CERCA, ARCHIVIO, caso, ruolo):
            nome, contenuto = scarica(page, pulsante(page, ARCHIVIO))
            file = file_nello_zip(contenuto)
            assert nome == "labels_qr_bundle.zip" and len(file) == len(attesi) and NOTA not in file
            assert {qr_del_file(immagine) for immagine in file.values()} == attesi
        with nav.controllo(CERCA, PDF, caso, ruolo):
            nome, contenuto = scarica(page, pulsante(page, PDF))
            pagine = qr_nel_pdf(contenuto)
            assert nome == "qrfacile_printpack.pdf" and len(pagine) == 1
            assert len(pagine[0]) == len(attesi) and set(pagine[0]) == attesi


def prova_permesso_di_scaricare(nav, db, cantina, prepara):  # noqa: F811
    dati, page, account = prepara("bozza"), nav.page, persona(db, "collaboratore")
    negata = crea_etichetta(db, cantina, crea_lotto(db, cantina, "Aglianico Scelto", "A7"))
    collega(db, cantina, account)
    assegna(db, dati["l"], account, export=True)
    assegna(db, negata, account, export=False)
    entra(nav, account)
    cerca(page, "")
    expect(testo_pagina(page)).to_contain_text("Etichette scaricabili: 1 su 2")
    expect(testo_pagina(page)).to_contain_text(CHIEDI)
    with nav.controllo(CERCA, ARCHIVIO, "solo il QR permesso, con la spiegazione per l'altro", "collaboratore"):
        file = file_nello_zip(scarica(page, pulsante(page, ARCHIVIO))[1])
        assert CHIEDI in file.pop(NOTA).decode("utf-8")
        assert [qr_del_file(immagine) for immagine in file.values()] == [f"{BASE}/e/{dati['slug']}"]
    with nav.controllo(CERCA, PDF, "prima avvisa dell'etichetta senza permesso", "collaboratore"):
        pulsante(page, PDF).click()
        expect(testo_pagina(page)).to_contain_text("Etichette che puoi vedere ma non scaricare: 1")
    with nav.controllo(STAMPA, "Scarica il PDF", "dopo l'avviso scarica il solo QR permesso", "collaboratore"):
        assert qr_nel_pdf(scarica(page, pulsante(page, "Scarica il PDF"))[1]) == [[f"{BASE}/e/{dati['slug']}"]]
    for testo, caso in (("aglianico", "senza permesso"), ("nome che non esiste", "senza risultati")):
        with nav.controllo(CERCA, "pulsanti del PDF e dello ZIP", f"{caso}: non ci sono{', e la pagina dice perché' if testo == 'aglianico' else ''}", "collaboratore"):
            cerca(page, testo)
            expect(page.locator('main a[href*="printpack"], main a[href*="export-zip"]')).to_have_count(0)
            motivo = page.get_by_text(f"Nessun QR da scaricare in questi risultati. {CHIEDI}", exact=True)
            expect(motivo).to_have_count(1 if testo == "aglianico" else 0)
            senza_scorrimento(page)


def prova_zip_oltre_il_massimo(nav, db, cantina, prepara):  # noqa: F811
    dati, page = prepara("bozza"), nav.page
    tante_etichette(db, cantina, dati["w"], 101)
    indirizzo = f"{BASE}/e/{dati['slug']}"
    entra(nav, cantina)
    cerca(page, "serie-")
    expect(testo_pagina(page)).to_contain_text("al massimo 100 etichette")
    senza_scorrimento(page)
    with nav.controllo(CERCA, ARCHIVIO, "101 etichette: 100 nel file e la spiegazione per avere l'ultima"):
        file = file_nello_zip(scarica(page, pulsante(page, ARCHIVIO))[1])
        nota = file.pop(NOTA).decode("utf-8")
        assert len(file) == 100 and "Etichette oltre il massimo di 100 per file: 1" in nota
        assert "scrivi il nome del vino o il lotto e scarica di nuovo lo ZIP" in nota
    with nav.controllo(CERCA, ARCHIVIO, "seguendo l'indicazione si scarica proprio quella rimasta fuori"):
        cerca(page, "SERIE-1-FINE")
        ultima = file_nello_zip(scarica(page, pulsante(page, ARCHIVIO))[1])
        assert len(ultima) == 1 and not set(ultima) & set(file)
        assert qr_del_file(*ultima.values()) == indirizzo
    with nav.controllo(CERCA, PDF, "101 etichette nello stesso PDF, 12 per pagina"):
        cerca(page, "serie-")
        documento = pypdfium2.PdfDocument(scarica(page, pulsante(page, PDF))[1])
        pagine = len(documento)
        documento.close()
        assert pagine == 9


@pytest.mark.parametrize("ruolo", ["collaboratore", "admin"])
def prova_avviso_del_pdf(nav, db, cantina, prepara, ruolo):  # noqa: F811
    dati, page, account = prepara("bozza"), nav.page, persona(db, ruolo)
    altro = crea_lotto(db, cantina, "Aglianico Scelto", "A7")
    seconda = crea_etichetta(db, cantina, altro)
    da_lavoro(db, account, cantina, dati["l"])
    if ruolo == "collaboratore":
        assegna(db, seconda, account, export=True)
    primo, scelto = (f"{BASE}/e/{vino(db, w)['slug']}" for w in (dati["w"], altro))
    avviso = f"{STAMPA}?limit=1&winery_id={cantina['cantina_id']}"
    entra(nav, account)

    def apri():
        page.goto(avviso)
        expect(testo_pagina(page)).to_contain_text("Etichette oltre il massimo di 1 per file: 1")
        senza_scorrimento(page)

    with nav.controllo(STAMPA, "Prepara un solo PDF con tutte", "una pagina con tutti e due i QR", ruolo):
        apri()
        pagine = qr_nel_pdf(scarica(page, pulsante(page, "Prepara un solo PDF con tutte"))[1])
        assert len(pagine) == 1 and sorted(pagine[0]) == sorted([primo, scelto])
    with nav.controllo(STAMPA, "Scarica il PDF", "una pagina con il solo QR annunciato", ruolo):
        apri()
        assert qr_nel_pdf(scarica(page, pulsante(page, "Scarica il PDF"))[1]) == [[scelto]]
    with nav.controllo(STAMPA, "Torna alle etichette", "si torna alla ricerca", ruolo):
        apri()
        collegamento_a(page, "Torna alle etichette", CERCA).click()
        expect(page).to_have_url(BASE + CERCA)
        expect(testo_pagina(page)).to_contain_text(RICERCA)


@pytest.mark.parametrize("ruolo", ["cantina", "collaboratore", "admin"])
def prova_prepara_il_pdf(nav, db, cantina, prepara, ruolo):  # noqa: F811
    """Oltre 1000 etichette: si sceglie il vino o il lotto e il PDF contiene solo quelle."""
    dati, page, account = prepara("bozza"), nav.page, chi_lavora(db, cantina, ruolo)
    if ruolo != "cantina":
        da_lavoro(db, account, cantina, dati["l"])
    tante_etichette(db, cantina, dati["w"], 1001, account)
    entra(nav, account)
    with nav.controllo(STAMPA, "Prepara il PDF", "con il lotto scelto il PDF contiene solo quelle 11 etichette", ruolo):
        page.goto(f"{STAMPA}?winery_id={cantina['cantina_id']}")
        expect(testo_pagina(page)).to_contain_text("Scrivi il nome del vino o il lotto: avrai un PDF più piccolo")
        senza_scorrimento(page)
        page.get_by_label("Vino", exact=True).fill("falanghina")
        # Trova 99 e da 990 a 999: undici etichette.
        page.get_by_label("Lotto", exact=True).fill("SERIE-99")
        _, contenuto = scarica(page, page.get_by_role("button", name="Prepara il PDF", exact=True))
        pagine = qr_nel_pdf(contenuto)
        assert len(pagine) == 1 and pagine[0] == [f"{BASE}/e/{dati['slug']}"] * 11
