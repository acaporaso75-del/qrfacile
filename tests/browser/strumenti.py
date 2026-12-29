"""Funzioni comuni alle prove: scaricare un file e leggere davvero il suo QR."""
from __future__ import annotations

import io
import re

import pypdfium2
import zxingcpp
from PIL import Image
from playwright.sync_api import expect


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


def menu_dal_telefono(page):
    """Sul telefono «Menu» della testata porta al menu in fondo alla pagina: restituisce il suo pulsante «Menu».

    None dove quel salto non c'e' (computer e pagine senza menu laterale): li' vale il link della testata."""
    salto = page.locator("a.menuJump")
    if not salto.is_visible():
        return None
    salto.click()
    expect(page.locator("#menu")).to_be_in_viewport()
    return page.locator("#menu .sidebarButtons").get_by_role("link", name="Menu", exact=True)


# Finche' i rami del giro 11 non sono uniti alcune pagine dicono ancora «Logout»; poi restera' solo «Esci».
USCITA = re.compile("^(Esci|Logout)$")


def pulsante_uscita(page, testo: str, dove: str = "body"):
    """Il pulsante che chiude la sessione: sta in un modulo inviato in POST, non e' un link."""
    return page.locator(f'{dove} form[method="post"][action="/logout"]').get_by_role("button", name=USCITA if testo == "Esci" else testo, exact=True).first


ASPETTO = """e => {
  const s = getComputedStyle(e);
  const voci = ['fontFamily', 'fontSize', 'fontWeight', 'lineHeight', 'letterSpacing', 'textTransform', 'cursor', 'display',
                'paddingTop', 'paddingLeft', 'marginTop', 'marginLeft', 'borderTopWidth', 'borderTopLeftRadius'];
  return {...Object.fromEntries(voci.map(v => [v, s[v]])), altezza: Math.round(e.getBoundingClientRect().height)};
}"""


def stesso_aspetto(pulsante, link) -> None:
    """Il pulsante si presenta come il link che gli sta accanto."""
    expect(pulsante).to_be_visible()
    assert pulsante.evaluate(ASPETTO) == link.evaluate(ASPETTO)


def vino(db, wine_id):
    return db.execute(
        "SELECT q.*, i.slug, i.status FROM qr_wines q JOIN qr_items i ON i.id=q.qr_item_id WHERE q.id=%s", (wine_id,)
    ).fetchone()


def crediti(db, cantina):
    return db.execute(
        "SELECT sum(delta) AS n FROM available_credit_ledger WHERE user_id=%s AND credit_type='wine'", (cantina["id"],)
    ).fetchone()["n"]
