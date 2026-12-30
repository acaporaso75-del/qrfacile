"""GS1 identification and workbook matching without external lookups."""
import os
import re
import unicodedata
from decimal import Decimal
from io import BytesIO
from urllib.parse import quote, urlsplit
from zipfile import BadZipFile, ZipFile

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils.exceptions import InvalidFileException

LOT = re.compile(r"""[0-9A-Za-z!"%&'()*+,./:;<=>?_\-]{1,20}""")
MAX_WORKBOOK_BYTES = 2_000_000


def enabled(request):
    return getattr(getattr(request.scope.get("app"), "state", None), "gs1_print", False)


def gtin14(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{8}|[0-9]{12,14}", value.strip()):
        raise ValueError("Il GTIN deve contenere 8, 12, 13 o 14 cifre.")
    digits = value.strip()
    check = -sum(int(digit) * (3 if i % 2 == 0 else 1)
                 for i, digit in enumerate(reversed(digits[:-1]))) % 10
    if check != int(digits[-1]) or not int(digits):
        raise ValueError("Cifra di controllo GTIN non valida.")
    return digits.zfill(14)


def digital_link(base, gtin, lot):
    url = urlsplit(base)
    if (url.scheme not in ("http", "https") or not url.netloc or url.path.rstrip("/")
            or url.username or url.password or url.query or url.fragment):
        raise ValueError("Origine del Digital Link non valida.")
    if url.scheme != "https" and os.getenv("APP_ENV") == "production":
        raise ValueError("Il Digital Link richiede HTTPS in produzione.")
    if not LOT.fullmatch(lot or "") or any(part in (".", "..") for part in lot.split("/")):
        raise ValueError("Per GS1 il lotto deve avere da 1 a 20 caratteri ammessi dallo standard.")
    return f"{base.rstrip('/')}/01/{gtin14(gtin)}/10/{quote(lot, safe='')}"


def _key(value):
    text = unicodedata.normalize("NFKD", str(value or "")).casefold()
    return "".join(char for char in text if char.isalnum())


UNITS = {"ml": 1, "mlt": 1, "millilitro": 1, "millilitri": 1, "cl": 10, "clt": 10, "centilitro": 10, "centilitri": 10,
         "l": 1000, "lt": 1000, "ltr": 1000, "litro": 1000, "litri": 1000}


def _unit(label):
    """Millilitres in a unit such as «ml.» or «MLT - Millilitri»; None when it is unknown or ambiguous."""
    if not re.fullmatch(r"[^\W\d_]+(?:[\s.()\-–]+[^\W\d_]+)*[\s.)]*", label):
        return None
    sizes = {UNITS.get(word) for word in re.findall(r"[^\W\d_]+", label.casefold())}
    return sizes.pop() if len(sizes) == 1 else None


def _volume(value, unit, header_unit=""):
    text = str(value or "").strip().replace(",", ".")
    match = re.fullmatch(r"(\d+(?:\.\d+)?)\s*([^\W\d_]\D*)?", text)
    if not match or (match[2] and not _unit(match[2])):
        raise ValueError("Contenuto non riconosciuto.")
    if not match[2] and not _unit(unit or header_unit):
        raise ValueError("Unità di misura mancante o non riconosciuta.")
    # Beside a content that states its own unit, a sales unit such as «PZ» says nothing about the volume.
    found = [(label, place) for label, place in (
        (match[2], "nel contenuto"), (header_unit, "nell’intestazione"), (unit, "nella colonna dell’unità"))
        if label and _unit(label)]
    multipliers = {_unit(label) for label, _ in found}
    if len(multipliers) > 1:
        places = ", ".join(f"«{label[:20]}» {place}" for label, place in found)
        raise ValueError(f"Unità di misura diverse: {places}. Scrivi la stessa unità in ogni punto e ricarica il file.")
    multiplier = multipliers.pop()
    # Decimal, not float: 1.001 l is exactly 1001 ml. The range check comes first, so quantize never overflows.
    quantity, one_ml = Decimal(match[1]), Decimal(1) / multiplier
    if not one_ml <= quantity <= 5000 * one_ml or quantity != quantity.quantize(one_ml):
        raise ValueError("Capacità non valida.")
    return int(quantity * multiplier)


def _excel_gtin(cell):
    value = cell.value
    if isinstance(value, int) and not isinstance(value, bool):
        mask = cell.number_format
        if re.fullmatch(r"0{8}|0{12,14}", mask):
            return gtin14(str(value).zfill(len(mask)))
        # GTINs fit in Excel's 15-digit precision. Re-pad canonical lengths
        # only after the checksum is validated. Shortened values stay invalid.
        return gtin14(str(value))
    return gtin14(value)


def workbook_rows(data):
    if not data or len(data) > MAX_WORKBOOK_BYTES:
        raise ValueError("Carica un file Excel .xlsx di massimo 2 MB.")
    try:
        with ZipFile(BytesIO(data)) as archive:
            parts = archive.infolist()
            if len(parts) > 100 or sum(part.file_size for part in parts) > 12_000_000:
                raise ValueError("Il file Excel supera i limiti di importazione.")
        book = load_workbook(BytesIO(data), read_only=True, data_only=True, keep_links=False)
    except (BadZipFile, InvalidFileException, KeyError, OSError) as exc:
        raise ValueError("Il file non è un Excel .xlsx leggibile.") from exc

    aliases = {
        "gtin": {"gtin", "ean", "gtin13", "codicegtin", "codiceean", "codiceabarre"},
        "name": {"descrizione", "descrizioneprodotto", "descrizioneprodottoit",
                 "denominazione", "nomeprodotto", "nome", "productdescription"},
        "volume": {"contenutonetto", "contenutonetto1", "contenuto", "quantitacontenutonetto",
                   "volumeml", "capacitaml", "netcontent", "volume"},
        "unit": {"unita", "unitamisura", "unitadimisura", "unitadimisuracontenutonetto",
                 "unitadimisuracontenutonetto1", "netcontentunit"},
    }
    try:
        for sheet in book.worksheets:
            rows = sheet.iter_rows(max_col=80)
            for number, cells in enumerate(rows, 1):
                keys = [_key(cell.value) for cell in cells]
                indexes = {field: next((i for i, key in enumerate(keys) if key in names), None)
                           for field, names in aliases.items()}
                if all(indexes[field] is not None for field in ("gtin", "name", "volume")):
                    volume_key = keys[indexes["volume"]]
                    break
                if number == 12:
                    break
            else:
                continue
            if any(indexes[field] is None for field in ("gtin", "name", "volume")):
                continue

            results = []
            for line, cells in enumerate(rows, number + 1):
                if line - number > 500:
                    raise ValueError("Sono ammesse al massimo 500 righe per importazione.")
                name = str(cells[indexes["name"]].value or "").strip()[:250]
                code = cells[indexes["gtin"]]
                if code.value is None or (isinstance(code.value, str) and not code.value.strip()):
                    continue
                try:
                    unit_index = indexes["unit"]
                    unit = str(cells[unit_index].value or "").strip() if unit_index is not None else ""
                    header_unit = "ml" if volume_key.endswith("ml") else ""
                    volume = _volume(cells[indexes["volume"]].value, unit, header_unit)
                    results.append({"line": line, "name": name, "volume_ml": volume, "gtin": _excel_gtin(code)})
                except ValueError as exc:
                    results.append({"line": line, "name": name, "error": str(exc)})
            return results
        raise ValueError("Colonne GTIN, descrizione e contenuto non trovate nel file Excel.")
    finally:
        book.close()


def format_workbook(masters, formats):
    existing = {}
    for item in formats:
        existing.setdefault(item["wine_master_id"], []).append(item)
    rows = []
    for master in masters:
        for item in existing.get(master["id"], ({"volume_ml": None, "gtin": None},)):
            rows.append((item["gtin"], master["name"], item["volume_ml"], "ml"))
    if len(rows) > 500:
        raise ValueError("Il modello supera 500 righe. Scaricalo per un vino alla volta.")

    book = Workbook()
    sheet = book.active
    sheet.title = "Formati ed EAN"
    sheet.append(["GTIN", "Descrizione prodotto", "Contenuto netto", "Unità di misura"])
    for row in rows:
        sheet.append(row)
        name = sheet.cell(sheet.max_row, 2)
        name.data_type = "s"
    sheet.freeze_panes = "C2"
    for column, width in zip("ABCD", (22, 46, 22, 22)):
        sheet.column_dimensions[column].width = width
    for cell in sheet[1]:
        cell.fill = PatternFill("solid", fgColor="0F766E")
        cell.font = Font(bold=True, color="FFFFFF")
        cell.alignment = Alignment(vertical="center")
    sheet.row_dimensions[1].height = 25
    for index in range(2, 502):
        sheet.cell(index, 1).number_format = "@"
    output = BytesIO()
    book.save(output)
    book.close()
    return output.getvalue()


def match_workbook(rows, masters, formats):
    by_name = {}
    for master in masters:
        by_name.setdefault(_key(master["name"]), []).append(master["id"])
    by_format = {(row["wine_master_id"], row["volume_ml"]): row["gtin"] for row in formats}
    by_gtin = {row["gtin"]: (row["wine_master_id"], row["volume_ml"]) for row in formats if row["gtin"]}
    proposed = {}
    codes = {}
    for row in rows:
        if row.get("error"):
            continue
        ids = by_name.get(_key(row["name"]), [])
        if len(ids) != 1:
            row["error"] = "Nome non abbinato in modo univoco a un vino della cantina."
            continue
        row["wine_master_id"] = ids[0]
        key = (ids[0], row["volume_ml"])
        proposed.setdefault(key, set()).add(row["gtin"])
        codes.setdefault(row["gtin"], set()).add(key)

    for row in rows:
        if row.get("error"):
            continue
        code = row["gtin"]
        key = (row["wine_master_id"], row["volume_ml"])
        if (len(proposed[key]) > 1 or len(codes[code]) > 1
                or by_format.get(key) not in (None, code) or by_gtin.get(code, key) != key):
            row["error"] = "Conflitto tra GTIN e formato già associato o presente nel file."
        elif by_format.get(key) == code:
            row["unchanged"] = True
    return rows
