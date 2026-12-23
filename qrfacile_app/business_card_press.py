"""Two-sided business cards. Only a live, published snapshot is printable."""

import base64
from io import BytesIO
from pathlib import Path

import reportlab
import segno
from PIL import Image
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

from .business_card import clean_profile

for name, file in (("CardRegular", "Vera.ttf"), ("CardBold", "VeraBd.ttf")):
    pdfmetrics.registerFont(
        TTFont(name, str(Path(reportlab.__file__).parent / "fonts" / file))
    )


def press_pdf(snapshot, url):
    data = clean_profile(snapshot)
    style = data["template"]
    accent = data["accent"] or "#186154"
    rgb = [int(accent[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    out = BytesIO()
    page = Canvas(
        out,
        pagesize=(91 * mm, 61 * mm),
        trimBox=(3 * mm, 3 * mm, 88 * mm, 58 * mm),
        bleedBox=(0, 0, 91 * mm, 61 * mm),
        pdfVersion=(1, 6),
    )
    page.setTitle("QRFacile | Biglietto da visita")
    page.setViewerPreference("PrintScaling", "None")

    def band(x, y, w, h):
        page.setFillColorCMYK(*(1 - v for v in rgb), 0)
        page.rect(x * mm, y * mm, w * mm, h * mm, stroke=0, fill=1)

    def label(text, x, y, width, size, bold=False, center=False):
        if not text:
            return
        font = "CardBold" if bold else "CardRegular"
        if any(ord(ch) not in pdfmetrics.getFont(font).face.charToGlyph for ch in text):
            raise ValueError(
                f"Caratteri non supportati per la stampa in «{text[:32]}»."
            )
        size = min(size, width * mm / pdfmetrics.stringWidth(text, font, 1))
        if size < 6.5:
            raise ValueError(f"Abbrevia «{text[:32]}» per mantenere leggibile il PDF.")
        page.setFillColorCMYK(0, 0, 0, 1)
        page.setFont(font, size)
        draw = page.drawCentredString if center else page.drawString
        draw(x * mm, y * mm, text)

    name = data["first_name"] + " " + data["last_name"]
    if style == "studio":
        band(0, 0, 10, 61)
        band(0, 56, 91, 5)
    elif style == "linea":
        band(26, 13, 39, 0.8)
        band(26, 47, 39, 0.8)
    if snapshot.get("logo"):
        with Image.open(BytesIO(base64.b64decode(snapshot["logo"]))) as im:
            scale = min(54 / im.width, 22 / im.height, 25.4 / 300)
            w, h = im.width * scale, im.height * scale
            if w < 8 or h < 3:
                raise ValueError("Carica un logo più grande per la stampa a 300 dpi.")
            bg = Image.new("RGB", im.size, "white")
            bg.paste(im, mask=im.convert("RGBA").getchannel("A"))
            page.drawImage(
                ImageReader(bg.convert("CMYK")),
                (45.5 - w / 2) * mm,
                (30.5 - h / 2) * mm,
                w * mm,
                h * mm,
            )
    else:
        label(data["company"] or name, 45.5, 28, 62, 18, True, True)
    page.showPage()
    if style == "studio":
        band(0, 0, 5, 61)
    elif style == "linea":
        band(0, 55, 91, 6)
    else:
        band(8, 39, 47, 0.55)
    label(name, 8, 47, 47, 13, True)
    label(data["job_title"], 8, 42, 47, 8)
    label(data["company"], 8, 34, 47, 9, True)
    lines = [
        data[k]
        for k in ("mobile", "direct_email", "office_phone", "office_email", "website")
    ]
    address = " ".join(
        filter(None, (data["address"], data["postal_code"], data["city"]))
    )
    label(address, 8, 9, 75, 7.6)
    for idx, text in enumerate(filter(None, lines)):
        label(text, 8, 29 - idx * 4, 47, 7.6)
    qr = segno.make(url, error="m", micro=False)
    step = 24 * mm / (len(qr.matrix) + 8)
    page.setFillColorCMYK(0, 0, 0, 1)
    path = page.beginPath()
    for y, row in enumerate(qr.matrix):
        for x, bit in enumerate(row):
            if bit:
                path.rect(
                    59 * mm + (x + 4) * step, 44 * mm - (y + 5) * step, step, step
                )
    page.drawPath(path, fill=1, stroke=0)
    label("Salva il contatto", 71, 16, 24, 7, center=True)
    page.showPage()
    page.save()
    return out.getvalue()
