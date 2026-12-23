"""Public business-card rendering and portable vCard, independent of storage."""
from html import escape
import re
from urllib.parse import urlsplit, quote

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
    "description": ("Presentazione / servizi", 2000),
}
PHONE_FIELDS = ("mobile", "office_phone", "whatsapp")
URL_FIELDS = ("website", "shop", "linkedin", "social", "maps", "division1_url", "division2_url", "division3_url")
EMAIL_FIELDS = ("direct_email", "office_email")

def clean_profile(values):
    out = {}
    for key, (label, maximum) in FIELDS.items():
        value = str(values.get(key, "") or "").strip()
        if len(value) > maximum or any((ord(c) < 32 and (key != "description" or c not in "\r\n\t")) or ord(c) == 127 for c in value):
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
    if not out["first_name"] or not out["last_name"]:
        raise ValueError("Nome e cognome sono obbligatori")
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
        lines.append("ADR;TYPE=WORK:;;"+";".join(e(d[k]) for k in ("address","city"))+";;"+e(d["postal_code"])+";"+e(d["country"]))
    lines.append("END:VCARD")
    return "\r\n".join(fold(line) for line in lines)+"\r\n"

STYLE = """
*{box-sizing:border-box}body{margin:0;background:#f3f5f4;color:#142c39;font:16px/1.5 system-ui,sans-serif}
main{max-width:680px;margin:auto;padding:22px}header{background:#102739;color:white;padding:28px;border-radius:20px}
h1{font-size:clamp(28px,6vw,42px);line-height:1.08;margin:12px 0}h2{font-size:19px;margin:0 0 12px}
p{margin:8px 0;overflow-wrap:anywhere;white-space:pre-line}.card{background:white;border-radius:16px;padding:20px;margin-top:12px}
a,button{display:inline-block;color:#075c55;overflow-wrap:anywhere}a.action,button{border:1px solid #c9d9d4;background:white;padding:11px 14px;border-radius:10px;text-decoration:none;font:inherit;font-weight:650;margin:4px 3px 4px 0;cursor:pointer}
a.primary,button.primary{background:#0b665a;color:white;border:0}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:12px}
label{display:block;font-weight:600}input,textarea{width:100%;padding:10px;border:1px solid #b6c7c6;border-radius:8px;font:inherit}
small{color:#53666e}footer{margin:22px 0;text-align:center}img{max-width:100%}
"""
def document(title, body):
    return '<!doctype html><html lang="it"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta name="robots" content="noindex,nofollow"><title>'+escape(title)+'</title><style>'+STYLE+'</style></head><body><main>'+body+'</main></body></html>'

def link(url, label, primary=False):
    return f'<a class="action{" primary" if primary else ""}" href="{escape(url, quote=True)}">{escape(label)}</a>' if url else ""

def render_profile(data, vcf_url):
    d = clean_profile(data); h = escape
    name = d["first_name"]+" "+d["last_name"]
    def section(title, content):
        return f'<section class="card"><h2>{h(title)}</h2>{content}</section>' if content else ""
    personal = link("tel:"+d["mobile"] if d["mobile"] else "", "Chiama") + link("https://wa.me/"+d["whatsapp"][1:] if d["whatsapp"] else "", "WhatsApp") + link("mailto:"+quote(d["direct_email"],safe="@.") if d["direct_email"] else "", "Email diretta")
    corporate = link("tel:"+d["office_phone"] if d["office_phone"] else "", "Telefono ufficio")+link("mailto:"+quote(d["office_email"],safe="@.") if d["office_email"] else "", "Email aziendale")+link(d["website"],"Sito web")+link(d["shop"],"Catalogo / shop")
    address = " · ".join(d[k] for k in ("address","postal_code","city","country") if d[k])
    corporate += "".join(f"<p>{h(v)}</p>" for v in (address, ("P. IVA "+d["vat"]) if d["vat"] else "",d["hours"]) if v)+link(d["maps"],"Indicazioni stradali")
    divisions = ""
    for i in range(1,4):
        label, url = d[f"division{i}"],d[f"division{i}_url"]
        if label: divisions += link(url,label) if url else f"<p>{h(label)}</p>"
    body = f'<header><p>{h(d["company"])}</p><h1>{h(name)}</h1><p>{h(d["job_title"])}</p></header>'
    body += '<section class="card">'+link(vcf_url,"Salva in rubrica (.vcf)",True)+personal+'</section>'
    body += section("Presentazione",f'<p>{h(d["description"])}</p>' if d["description"] else "")
    body += section("Azienda",corporate)+section("Divisioni",divisions)+section("Profili online",link(d["linkedin"],"LinkedIn")+link(d["social"],"Social"))
    body += '<footer><small>Biglietto digitale QRFACILE</small></footer>'
    return document(name,body)
