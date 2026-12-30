"""Public business-card rendering and portable vCard, independent of storage."""
import base64
import re
from html import escape
from io import BytesIO
from urllib.parse import quote, urlsplit

from PIL import Image, ImageOps

TEMPLATES = {"classico": "Classico · Logo al centro", "studio": "Studio · Fascia laterale", "linea": "Linea · Accenti geometrici"}
FIELDS = {
    "first_name": ("Nome", 100), "last_name": ("Cognome", 100),
    "job_title": ("Ruolo", 160), "company": ("Azienda", 160),
    "mobile": ("Cellulare (internazionale)", 30), "direct_email": ("Email diretta", 254),
    "office_phone": ("Telefono ufficio", 30), "office_email": ("Email aziendale", 254),
    "whatsapp": ("WhatsApp (numero internazionale)", 30),
    "website": ("Sito istituzionale", 500), "shop": ("Catalogo / shop", 500),
    "linkedin": ("LinkedIn", 500), "social": ("Altro profilo social", 500),
    "address": ("Via e numero", 200), "postal_code": ("CAP", 20),
    "city": ("Città", 100), "country": ("Paese", 100), "vat": ("Partita IVA", 40),
    "maps": ("Link indicazioni stradali", 500), "hours": ("Orari / appuntamenti", 200),
    "division1": ("Divisione 1", 100), "division1_url": ("Link divisione 1", 500),
    "division2": ("Divisione 2", 100), "division2_url": ("Link divisione 2", 500),
    "division3": ("Divisione 3", 100), "division3_url": ("Link divisione 3", 500),
    "region": ("Provincia", 100),
    "company_registration": ("REA e capitale sociale", 240),
    "accent": ("Colore aziendale (es. #126052)", 7),
    "description": ("Presentazione / servizi", 2000),
    "description_en": ("Presentazione in inglese", 2000),
    "job_title_en": ("Ruolo in inglese", 160),
}
PHONE_FIELDS = ("mobile", "office_phone", "whatsapp")
URL_FIELDS = ("website", "shop", "linkedin", "social", "maps", "division1_url", "division2_url", "division3_url")
EMAIL_FIELDS = ("direct_email", "office_email")

def clean_profile(values):
    out = {}
    for key, (label, maximum) in FIELDS.items():
        value = str(values.get(key, "") or "").strip()
        if len(value) > maximum or any((ord(c) < 32 and (key not in ("description", "description_en") or c not in "\r\n\t")) or ord(c) == 127 for c in value):
            raise ValueError(f"{label}: contenuto non valido")
        if value and key in PHONE_FIELDS:
            if not re.fullmatch(r"\+[1-9][0-9 ()-]{6,28}", value):
                raise ValueError(f"{label}: inserire il prefisso internazionale")
            value = "+" + re.sub(r"\D", "", value)
            if not 7 <= len(value)-1 <= 15:
                raise ValueError(f"{label}: numero non valido")
        if value and key in EMAIL_FIELDS and not re.fullmatch(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,63}", value):
            raise ValueError(f"{label}: indirizzo non valido")
        if value and key in URL_FIELDS:
            if re.search(r"[\s\\]", value):
                raise ValueError(f"{label}: URL non valido")
            try:
                parsed = urlsplit(value)
                if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.port not in (None, 443):
                    raise ValueError()
            except ValueError:
                raise ValueError(f"{label}: usare un URL HTTPS valido") from None
        out[key] = value
    if out["accent"] and not re.fullmatch(r"#[0-9a-fA-F]{6}", out["accent"]):
        raise ValueError("Il colore deve avere il formato #RRGGBB")
    if not out["first_name"] or not out["last_name"]:
        raise ValueError("Nome e cognome sono obbligatori")
    out["template"] = values.get("template") or "classico"
    if not isinstance(out["template"], str) or out["template"] not in TEMPLATES:
        raise ValueError("Modello non valido")
    return out

def v_escape(s):
    return str(s or "").replace("\\", "\\\\").replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\\n").replace(";", "\\;").replace(",", "\\,")

def fold(line):
    parts = []
    part = ""
    for c in line:
        if len((part+c).encode("utf-8")) > 75:
            parts.append(part)
            part = " " + c
        else:
            part += c
    parts.append(part)
    return "\r\n".join(parts)

def vcard(data):
    d = clean_profile(data); e = v_escape
    lines = ["BEGIN:VCARD", "VERSION:3.0", f"N:{e(d['last_name'])};{e(d['first_name'])};;;", f"FN:{e(d['first_name']+' '+d['last_name'])}"]
    for field, attr in (("job_title", "TITLE"), ("company", "ORG"), ("mobile", "TEL;TYPE=CELL,VOICE"), ("office_phone", "TEL;TYPE=WORK,VOICE"), ("direct_email", "EMAIL;TYPE=INTERNET,PREF"), ("office_email", "EMAIL;TYPE=INTERNET,WORK"), ("website", "URL"), ("description", "NOTE")):
        if d[field]: lines.append(f"{attr}:{e(d[field])}")
    if any(d[k] for k in ("address","city","postal_code","country")):
        lines.append("ADR;TYPE=WORK:;;"+";".join(e(d[k]) for k in ("address","city"))+";"+e(d["region"])+";"+e(d["postal_code"])+";"+e(d["country"]))
    lines.append("END:VCARD")
    return "\r\n".join(fold(line) for line in lines)+"\r\n"

STYLE = """
*{box-sizing:border-box}body{margin:0;background:#f3f5f4;color:#142c39;font:16px/1.5 system-ui,sans-serif}
main{max-width:680px;margin:auto;padding:22px}header{background:#102739;color:white;padding:28px;border-radius:20px}
h1,h2{overflow-wrap:anywhere}select{width:100%;padding:12px;font:inherit;border-radius:8px}h1{font-size:clamp(28px,6vw,42px);line-height:1.08;margin:12px 0}h2{font-size:19px;margin:0 0 12px}
p{margin:8px 0;overflow-wrap:anywhere;white-space:pre-line}.card{background:white;border-radius:16px;padding:20px;margin-top:12px}
a,button{display:inline-block;color:#075c55;overflow-wrap:anywhere}a.action,button{border:1px solid #c9d9d4;background:white;padding:11px 14px;border-radius:10px;text-decoration:none;font:inherit;font-weight:650;margin:4px 3px 4px 0;cursor:pointer}
a.primary,button.primary{background:#0b665a;color:white;border:0}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:12px}
label{display:block;font-weight:600}input,textarea{width:100%;padding:10px;border:1px solid #b6c7c6;border-radius:8px;font:inherit}
input[type=checkbox]{width:20px;height:20px;margin:0 8px 0 0;padding:0;vertical-align:-4px}
small{color:#53666e}footer{margin:22px 0;text-align:center}img{max-width:100%}
main>nav{text-align:right;margin-bottom:8px}main>nav a.action{font-size:.875rem;padding:10.5px 12px;min-height:44px}
.company-logo{display:block;width:min(240px,100%);height:72px;margin:0 0 16px;object-fit:contain;object-position:left;background:white;border-radius:10px;padding:8px}
.portrait{float:right;width:70px;height:70px;object-fit:cover;border-radius:50%;margin:0 0 6px 12px}
.division-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:10px}
.division{display:grid;align-content:space-between;border:1px solid #e0e8e4;border-radius:12px;padding:10px}
.division-logo{width:100%;height:64px;object-fit:contain}
.device{display:block;margin:20px auto;width:min(390px,100%);height:720px;border:6px solid #142c39;border-radius:24px}
@media(max-width:480px){main{padding:12px}header,.card{padding:17px}}
"""
MEDIA = {
    "logo": "Logo aziendale", "photo": "Fotografia",
    "division1_logo": "Logo divisione 1", "division2_logo": "Logo divisione 2",
    "division3_logo": "Logo divisione 3",
}
MAX_IMAGE = 1_000_000


def image_data(raw):
    if not raw or len(raw) > MAX_IMAGE:
        raise ValueError("Ogni immagine può avere al massimo 1 MB")
    try:
        with Image.open(BytesIO(raw), formats=("PNG", "JPEG", "WEBP")) as img:
            if img.width * img.height > 8_000_000 or getattr(img, "is_animated", False):
                raise ValueError()
            img = ImageOps.exif_transpose(img).convert("RGBA")
            img.thumbnail((780, 520))
            # Rebuild pixels to discard original metadata.
            pixels = Image.new("RGBA", img.size)
            pixels.paste(img)
            buffer = BytesIO()
            pixels.save(buffer, "WEBP", quality=91)
    except (OSError, ValueError, Image.DecompressionBombError):
        raise ValueError("Usa un file PNG, JPEG o WebP statico con dimensioni valide") from None
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def document(title, body, lang="it"):
    return ('<!doctype html><html lang="' + lang + '"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            '<meta name="robots" content="noindex,nofollow"><title>' + escape(title)
            + '</title><style>' + STYLE + '</style></head><body><main>' + body + '</main></body></html>')


def link(url, label, primary=False):
    return f'<a class="action{" primary" if primary else ""}" href="{escape(url, quote=True)}">{escape(label)}</a>' if url else ""


def logo(data, field, alt, css=""):
    value = data.get(field, "")
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9+/]+={0,2}", value):
        return ""
    return f'<img class="{css}" alt="{escape(alt)}" src="data:image/webp;base64,{value}">'


def render_profile(data, vcf_url, *, lang="it", page_url="", share=False):
    it = lang != "en"
    lang = "it" if it else "en"
    def t(a, b):
        return a if it else b

    d = clean_profile(data)
    name = d["first_name"] + " " + d["last_name"]
    title = d["job_title"] if it else d["job_title_en"] or d["job_title"]
    description = d["description"] if it else d["description_en"] or d["description"]

    def section(heading, content):
        return f'<section class="card"><h2>{escape(heading)}</h2>{content}</section>' if content else ""

    def phone(number, label):
        return link("tel:" + number if number else "", label)

    def email(address, label):
        return link("mailto:" + quote(address, safe="@.") if address else "", label)

    personal = phone(d["mobile"], t("Chiama", "Call"))
    personal += link("https://wa.me/" + d["whatsapp"][1:] if d["whatsapp"] else "", "WhatsApp")
    personal += email(d["direct_email"], t("Invia email", "Email"))
    corporate = phone(d["office_phone"], t("Telefono ufficio", "Office phone"))
    corporate += email(d["office_email"], t("Email aziendale", "Company email"))
    corporate += link(d["website"], t("Sito internet", "Website")) + link(d["shop"], "Shop")
    corporate += link(d["maps"], t("Indicazioni stradali", "Directions"))
    address = " · ".join(d[k] for k in ("address", "postal_code", "city", "region", "country") if d[k])
    corporate += "".join(f"<p>{escape(v)}</p>" for v in (
        d["company"], address, (t("P. IVA ", "VAT ") + d["vat"]) if d["vat"] else "",
        d["company_registration"], d["office_phone"], d["office_email"], d["hours"],
    ) if v)

    divisions = ""
    for i in range(1, 4):
        label, url = d[f"division{i}"], d[f"division{i}_url"]
        if label:
            mark = logo(data, f"division{i}_logo", "", "division-logo")
            item = link(url, label) if url else f"<p>{escape(label)}</p>"
            divisions += f'<div class="division">{mark}{item}</div>'

    accent = d["accent"] or "#186154"
    langs = f'<nav aria-label="{t("Lingua", "Language")}">{link(page_url+"?lang=it", "Italiano")}{link(page_url+"?lang=en", "English")}</nav>' if page_url else ""
    layout = {
        "classico": "border-top:5px solid ",
        "studio": "border-radius:0;border-left:14px solid ",
        "linea": "text-align:center;border-bottom:6px solid ",
    }[d["template"]]
    body = langs + f'<header style="{layout}{accent}">'
    body += logo(data, "logo", d["company"], "company-logo") + logo(data, "photo", "", "portrait")
    body += f'<h1>{escape(name)}</h1><p>{escape(title)}</p></header>'
    body += '<section class="card">' + link(vcf_url, t("Salva in rubrica", "Save contact"), True) + personal
    if share:
        body += (f'<button type="button" id="share-contact">{t("Condividi contatto", "Share contact")}</button>'
                 f'<input id="share-link" aria-label="{t("Link della scheda", "Card link")}" hidden readonly>'
                 '<script src="/static/business-card-share.js" defer></script>')
    body += '</section>'
    body += section(t("Presentazione", "About"), f'<p>{escape(description)}</p>' if description else "")
    body += section(t("Azienda", "Company"), corporate)
    body += section(t("Divisioni", "Divisions"), f'<div class="division-grid">{divisions}</div>' if divisions else "")
    body += section(t("Profili online", "Online"), link(d["linkedin"], "LinkedIn") + link(d["social"], "Social"))
    return document(name, body, lang)
