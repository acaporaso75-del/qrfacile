"""Dimensioned vector assets, ZPL output and offline proof decoding."""
from io import BytesIO
from threading import Lock

from PIL import ImageOps
from pypdfium2 import PdfDocument, PdfiumError
from qrcode import QRCode
from qrcode.constants import ERROR_CORRECT_M
from reportlab.graphics import renderPDF, renderSVG
from reportlab.graphics.barcode.eanbc import Ean13BarcodeWidget
from reportlab.graphics.shapes import Drawing, Rect
from reportlab.lib.colors import black, white
from reportlab.lib.units import mm


MAX_PDF_BYTES = 5_000_000
_pdfium_lock = Lock()


def drawing_for(url, ean, symbols, width, height):
    if symbols not in ("qr", "ean", "both") or not 20 <= width <= 220 or not 20 <= height <= 300:
        raise ValueError("Formato o selezione dei simboli non valida.")
    drawing = Drawing(width * mm, height * mm)
    drawing.add(Rect(0, 0, drawing.width, drawing.height, fillColor=white, strokeColor=None))
    matrix = None
    if symbols in ("qr", "both"):
        code = QRCode(error_correction=ERROR_CORRECT_M, border=4)
        code.add_data(url)
        code.make(fit=True)
        matrix = code.get_matrix()
    barcode = None
    bw = bh = 0
    if symbols in ("ean", "both"):
        if not ean:
            raise ValueError("Questo formato non dispone di EAN-13.")
        barcode = Ean13BarcodeWidget(ean[:12])
        _, _, bw, bh = barcode.getBounds()

    gap = 2 * mm if symbols == "both" else 0
    border = 1 * mm
    qr_width = (len(matrix) * .5 * mm) if matrix else 0
    total_width = qr_width + gap + bw
    if total_width + 2 * border > drawing.width or max(qr_width, bh) + 2 * border > drawing.height:
        raise ValueError("Rotolo troppo piccolo per i simboli selezionati. Aumenta le dimensioni o stampa un simbolo alla volta.")
    x = (drawing.width - total_width) / 2
    if matrix:
        unit = qr_width / len(matrix)
        y = (drawing.height - qr_width) / 2
        for row, values in enumerate(matrix):
            start = None
            for column, filled in enumerate([*values, False]):
                if filled and start is None:
                    start = column
                elif not filled and start is not None:
                    drawing.add(Rect(x + start * unit, y + (len(matrix) - row - 1) * unit,
                                     (column - start) * unit, unit, fillColor=black, strokeColor=None))
                    start = None
    if barcode:
        barcode.x = x + qr_width + gap
        barcode.y = (drawing.height - bh) / 2
        drawing.add(barcode)
    return drawing


def raster_page(page, dpi):
    bitmap = page.render(scale=dpi / 72, grayscale=True)
    try:
        return bitmap.to_pil().copy()
    finally:
        bitmap.close()


def codes_by_page(pdf):
    import zxingcpp

    if not pdf.startswith(b"%PDF-") or len(pdf) > MAX_PDF_BYTES:
        raise ValueError("Carica una bozza PDF di massimo 5 MB.")
    pages = []
    try:
        with _pdfium_lock, PdfDocument(pdf) as doc:
            if not 1 <= len(doc) <= 5:
                raise ValueError("Carica un PDF senza password con massimo 5 pagine.")
            for page in doc:
                found = {"qr": set(), "ean": set()}
                if max(page.get_size()) > 1600:
                    raise ValueError("Pagina troppo grande per la verifica. Esporta la singola etichetta.")
                for code in zxingcpp.read_barcodes(
                    raster_page(page, 300),
                    formats=zxingcpp.BarcodeFormats([zxingcpp.BarcodeFormat.QRCode, zxingcpp.BarcodeFormat.EAN13]),
                ):
                    key = "qr" if code.format == zxingcpp.BarcodeFormat.QRCode else "ean"
                    found[key].add(code.text)
                pages.append(found)
    except (PdfiumError, RuntimeError) as exc:
        raise ValueError("Il PDF non è leggibile.") from exc
    return pages


def crossed_codes(pdf):
    pages = codes_by_page(pdf)
    return {key: set().union(*(page[key] for page in pages)) for key in ("qr", "ean")}


def proof_status(found, expected):
    return {
        label: ("Non verificabile" if not value or not found[label] else
                "Corretto" if found[label] == {value} else "Difformità")
        for label, value in expected.items()
    }


def render_asset(drawing, fmt, copies, dpi):
    if fmt == "svg":
        # ReportLab writes points without a unit, which SVG readers take as pixels: state the real size.
        size = {"width": f"{drawing.width / mm:g}mm", "height": f"{drawing.height / mm:g}mm",
                "viewBox": f"0 0 {drawing.width} {drawing.height}"}
        return renderSVG.drawToString(drawing, svgAttrs=size).encode(), "image/svg+xml"
    pdf = renderPDF.drawToString(drawing)
    if fmt == "pdf":
        if copies == 1:
            return pdf, "application/pdf"
        from pypdf import PdfReader, PdfWriter

        sample = PdfReader(BytesIO(pdf)).pages[0]
        writer = PdfWriter()
        for _ in range(copies):
            writer.add_page(sample)
        output = BytesIO()
        writer.write(output)
        return output.getvalue(), "application/pdf"
    if fmt == "zpl":
        with _pdfium_lock, PdfDocument(pdf) as sample:
            label = raster_page(sample[0], dpi)
        bits = ImageOps.invert(label).point([0] * 128 + [255] * 128, mode="1")
        raster = bits.tobytes()
        stride = (label.width + 7) // 8
        command = (f"^XA^PW{label.width}^LL{label.height}^FO0,0"
                   f"^GFA,{len(raster)},{len(raster)},{stride},{raster.hex().upper()}"
                   f"^FS^PQ{copies}^XZ\n")
        return command.encode("ascii"), "application/octet-stream"
    raise ValueError("Tipo di file non valido.")
