"""Funzioni comuni alle prove: scaricare un file e leggere davvero il suo QR."""
from __future__ import annotations

import io

import pypdfium2
import zxingcpp
from PIL import Image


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


def leggi_file(nav, nome, dati):
    """Contenuto del QR in un file PNG, PDF o SVG."""
    if nome.endswith(".png"):
        return leggi_qr(Image.open(io.BytesIO(dati)))
    if nome.endswith(".pdf"):
        return leggi_pdf(dati)
    assert nome.endswith(".svg"), nome
    return leggi_svg(nav, dati)


def vino(db, wine_id):
    return db.execute(
        "SELECT q.*, i.slug, i.status FROM qr_wines q JOIN qr_items i ON i.id=q.qr_item_id WHERE q.id=%s", (wine_id,)
    ).fetchone()


def crediti(db, cantina):
    return db.execute(
        "SELECT sum(delta) AS n FROM available_credit_ledger WHERE user_id=%s AND credit_type='wine'", (cantina["id"],)
    ).fetchone()["n"]
