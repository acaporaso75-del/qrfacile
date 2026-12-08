"""Dated guide prices and vector artwork for the back-label pilot."""

from dataclasses import dataclass
from datetime import date, datetime
from zoneinfo import ZoneInfo

from reportlab.graphics.shapes import Drawing, Line, Rect, String
from reportlab.lib.colors import HexColor
from reportlab.lib.units import mm
from reportlab.pdfbase.pdfmetrics import stringWidth

from qrfacile_app.gs1_print import drawing_for


@dataclass(frozen=True)
class Style:
    name: str
    paper: str
    ink: str
    title_font: str


STYLES = {
    "avorio": Style("Avorio classica", "#fbf3e5", "#543728", "Times-Bold"),
    "lineare": Style("Bianco lineare", "#ffffff", "#1a2830", "Helvetica-Bold"),
    "salvia": Style("Verde salvia", "#e7eedc", "#274536", "Times-Bold"),
}

PACKAGES = {
    "base": ("Mercato generale", 39, 69, "Un formato, un lotto e dati già pronti. Impaginazione, QR ed eventuale EAN-13."),
    "gdo": ("Preparazione GDO", 89, 149, "Controllo dei file e checklist del distributore, con una prova PDF da sottoporre alla verifica."),
    "su-misura": ("Progetto su misura", 169, 299, "Grafica dedicata o più formati, lingue o mercati. Perimetro da concordare."),
}
RATES_FROM = date(2026, 12, 8)
RATES_UNTIL = date(2027, 1, 7)
HARDWARE_CHECKED = date(2026, 12, 8)
HARDWARE_UNTIL = date(2026, 12, 15)


@dataclass(frozen=True)
class Printer:
    name: str
    resolution: str
    method: str
    use: str
    observed_price: str
    url: str


PRINTERS = (
    Printer("Zebra ZD421 · ZD4A042-30EE00EZ", "203 dpi", "Monocromatica · ZPL",
            "Per codici e testi essenziali. Larghezza di stampa fino a 104 mm.", "545,50",
            "https://www.snapweb.net/scheda-prodotto/zd4a042-30ee00ez-zebra-mod-zd421-stampante-di-etichette-92529"),
    Printer("Zebra ZD421 · ZD4A043-30EE00EZ", "300 dpi", "Monocromatica · ZPL",
            "Per testi più fitti e dettagli più fini. Larghezza di stampa fino a 108 mm.", "624,73",
            "https://www.snapweb.net/scheda-prodotto/zd4a043-30ee00ez-zebra-mod-zd421-stampante-di-etichette-92535"),
    Printer("Epson ColorWorks C4000 · C31CK03102BK", "Fino a 1.200 dpi", "Colore · PDF tramite driver",
            "Per grafiche a colori su supporti compatibili con la stampa inkjet.", "2.147,20",
            "https://www.snapweb.net/scheda-prodotto/c31ck03102bk-epson-mod-colorworks-c4000-stampante-di-etichette-98254"),
)


def today_in_italy():
    return datetime.now(ZoneInfo("Europe/Rome")).date()


def applicable_price(start, end):
    return start <= today_in_italy() <= end


def back_label(wine, url, ean, style):
    """Produce a review proof with the same symbol renderer as the lot print flow."""
    drawing = Drawing(75 * mm, 95 * mm)
    ink = HexColor(style.ink)
    drawing.add(Rect(0, 0, drawing.width, drawing.height,
                     fillColor=HexColor(style.paper), strokeColor=None))

    def text_at(y, value, font="Helvetica", size=9):
        shown = str(value).strip()
        if stringWidth(shown, font, size) > 65 * mm:
            while stringWidth(shown + "…", font, size) > 65 * mm:
                shown = shown[:-1]
            shown += "…"
        drawing.add(String(drawing.width / 2, y * mm, shown, fontName=font, fontSize=size,
                           fillColor=ink, textAnchor="middle"))

    text_at(87, wine["winery_name"], "Helvetica-Bold")
    drawing.add(Line(8 * mm, 82 * mm, 67 * mm, 82 * mm, strokeColor=ink, strokeWidth=.45))
    text_at(74, wine["wine_name"], style.title_font, 15)
    text_at(67, f'Lotto {wine["lot"]}')
    specs = []
    if wine["volume_ml"]:
        specs.append(f'{wine["volume_ml"]} ml')
    if wine["alcohol"]:
        specs.append(f'{str(wine["alcohol"]).replace(".", ",")} % vol')
    text_at(61, "  ·  ".join(specs))
    text_at(52, "BOZZA · DATI DA VERIFICARE", "Helvetica-Bold", 9)
    text_at(45, "Consulta la scheda del lotto")
    drawing.add(drawing_for(url, ean, "both" if ean else "qr", 75, 34))
    return drawing
