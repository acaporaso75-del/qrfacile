"""Private AI design sandbox. Writes only the dedicated staging design tables."""

import base64
from .module_plans import production
import hashlib
import re
from functools import lru_cache
from html import escape as h
from io import BytesIO
from pathlib import Path
from threading import BoundedSemaphore
from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from PIL import Image, ImageOps
from psycopg.types.json import Jsonb

from qrfacile_app.ai_design import (
    FIELDS,
    MODEL,
    SAMPLES,
    enabled,
    palette,
    sample,
    suggest,
)
from qrfacile_app.ai_sector import SECTORS, compose, illustration, options, prepare
from qrfacile_app.auth_core import require_any_role
from qrfacile_app.csrf_core import csrf_input, require_csrf
from qrfacile_app.db import pg

MAX_IMAGE = 10 * 1024 * 1024
MAX_PIXELS = 25_000_000
_IMAGE_SLOT = BoundedSemaphore(1)


def studio_image(stream):
    """Bound memory and discard metadata before saving private artwork."""
    stream.seek(0, 2)
    if stream.tell() > MAX_IMAGE:
        raise ValueError("Ogni immagine può avere al massimo 10 MB.")
    stream.seek(0)
    with _IMAGE_SLOT:
        try:
            with Image.open(stream, formats=("JPEG", "PNG", "WEBP")) as img:
                if img.width * img.height > MAX_PIXELS or max(img.size) > 12000:
                    raise ValueError(
                        "Riduci la foto a 25 megapixel e 12.000 pixel per lato."
                    )
                if getattr(img, "is_animated", False):
                    raise ValueError("Scegli una foto statica.")
                img.draft("RGB", (1280, 1280))
                img.thumbnail((1280, 1280), Image.Resampling.LANCZOS)
                upright = ImageOps.exif_transpose(img).convert("RGBA")
                clean = Image.new("RGBA", upright.size)
                clean.paste(upright)
                out = BytesIO()
                clean.save(out, "WEBP", quality=90)
                return base64.b64encode(out.getvalue()).decode("ascii")
        except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
            raise ValueError("Usa una foto PNG, JPEG o WebP valida.") from exc


router = APIRouter()
PRIVATE = {
    "Cache-Control": "private, no-store",
    "X-Robots-Tag": "noindex, nofollow",
    "Referrer-Policy": "no-referrer",
}
ROOT = "/app/ai"
LAYOUTS = ("Editoriale", "Manifesto", "Essenziale")
LABELS = (
    "Nome azienda",
    "Descrivi l’attività e lo stile che desideri",
    "Titolo della pagina",
    "Voce 1",
    "Valore 1",
    "Voce 2",
    "Valore 2",
)
LIMITS = (70, 360, 95, 50, 80, 50, 80)
NOTES = {
    "wine": "Solo bozza grafica. Verifica i dati normativi separatamente. Nessuna promozione nella scheda Wine.",
    "menu": "Conferma personalmente ingredienti, prezzi e allergeni.",
    "warehouse": "Anteprima riservata. Le giacenze reali restano invariate.",
    "quiz": "Anteprima delle risposte. Le soluzioni si gestiscono nel modulo Quiz.",
}
CSS = """
*{box-sizing:border-box}body{margin:0;background:#f3f5f2;color:#132f32;font:16px/1.48 system-ui,sans-serif}
a{color:#075b54;text-underline-offset:4px}a,button,input,textarea{font:inherit}a:focus-visible,button:focus-visible,input:focus-visible,summary:focus-visible{outline:3px solid #c55512;outline-offset:3px}
main{width:min(1180px,94%);margin:auto;padding:20px 0 70px}
header,.row,nav,.actions{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
header{margin-bottom:20px}header b{font-size:21px;letter-spacing:-1px}header b span{background:#a4f3cd;color:#103e39;border-radius:8px;padding:2px 6px}
nav{justify-content:flex-start;gap:7px;margin:18px 0}nav a,.btn,button{padding:10px 14px;min-height:44px;background:white;border-radius:12px;border:1px solid #c8d6d3;text-decoration:none;font-weight:650;cursor:pointer;color:#154845}
button,nav [aria-current],.primary{background:#10564e;color:white;border-color:#10564e}
h1{font-size:clamp(29px,4vw,47px);letter-spacing:-.045em;line-height:1.06;margin:14px 0}h2,h3,p{margin:8px 0}small{font-size:14px}
.lead{padding:clamp(18px,3vw,34px);border-radius:24px;color:#f9fff9;background:radial-gradient(ellipse at 92% -20%,#427b6b,transparent 58%),#113c39}
.lead p{max-width:740px}.lead a{color:white}.tag{font-size:12px;letter-spacing:.13em;font-weight:750;text-transform:uppercase}
.panel,details{margin:18px 0;background:white;padding:clamp(14px,2vw,24px);border-radius:20px;border:1px solid #dfe6e2}
summary{font-size:18px;cursor:pointer;font-weight:700}label{display:block;font-weight:600;min-width:0;margin:6px 0}
input:not([type=hidden],[type=checkbox]),textarea{width:100%;border:1px solid #afbfbc;border-radius:10px;padding:11px;background:#fcfcfc;min-width:0;display:block;margin:6px 0;color:#142d32}
input[type=color]{height:52px}input[type=checkbox]{width:20px;height:20px;vertical-align:middle}
.grid,.gallery{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:4px 16px}
.gallery{grid-template-columns:repeat(3,minmax(0,1fr));align-items:start;gap:14px;margin-top:18px}
.concept{background:white;border:1px solid #d4dfda;border-radius:22px;padding:16px;min-width:0}
.phone{margin:14px auto 18px;max-width:395px;border-radius:32px;overflow:hidden;border:6px solid #162727;background:#fffefa;color:var(--ink);box-shadow:0 12px 20px #132f3212;overflow-wrap:anywhere;line-height:1.32}
.phone .pad{padding:20px}.brand{display:flex;align-items:center;gap:12px;font-weight:700;margin-bottom:16px}
.brand img,.mono{display:grid;place-items:center;width:54px;height:54px;object-fit:contain;flex-shrink:0;background:white;border:1px solid #dadfdc;border-radius:15px;color:var(--ink);font:700 22px Georgia}
.mono{border-bottom:5px solid var(--accent)}
.art{height:156px;overflow:hidden;position:relative;background:var(--tone)}
.art.sample{aspect-ratio:1.55;height:auto;background-image:url("/ai-assets/samples.png");background-size:306% auto;background-position:calc(0.5% + var(--x)*49.5%) calc(2% + var(--y)*48%)}
.phone.s2 .art.sample{aspect-ratio:1;width:160px;height:160px;background-size:auto 306%;background-position:calc(7% + var(--x)*43%) calc(.5% + var(--y)*49.5%);margin-bottom:20px}
.concept>.btn{display:block;text-align:center;background:#10564e;color:white}
.phone .pad .line + .line{margin-top:5px}
.phone.events .line span{font-weight:bold;font-variant-numeric:tabular-nums}
.phone.marketing .line:last-child{border:2px dashed;border-radius:10px;padding:12px}
.phone.vcard .line{border-top:0;text-align:center;justify-content:center}
.phone.vcard .line span{font-size:14px}
.phone .hint{display:block;background:var(--ink);color:var(--tone);border:1px solid currentColor;border-radius:24px;text-align:center;font-weight:700;margin:14px 0 0;padding:12px}
.art img{width:100%;height:100%;object-fit:cover}
.art svg{display:block;width:100%;height:100%}
.phone h3{font:normal clamp(27px,2.4vw,36px)/1.07 Georgia,serif;letter-spacing:-.04em;margin:14px 0 18px}
.line{display:flex;flex-wrap:wrap;justify-content:space-between;gap:7px;padding:13px 0;border-top:1px solid currentColor}
.line>*{max-width:100%}.line strong{font-size:17px}
.s1{background:var(--ink);color:var(--tone)}.s1 h3{font-family:system-ui;font-weight:800}
.s1 .line{border:0;background:var(--tone);color:var(--ink);padding:14px;border-radius:12px;margin:8px 0}
.s2{text-align:center;background:var(--tone)}.s2 .brand{flex-direction:column}.s2 h3{font-style:italic}
.s2 .art{margin:auto;width:150px;height:150px;border-radius:50%}.s2 .line{display:grid;gap:3px;justify-content:center}
.quiz .line{border:1px solid;border-radius:14px;padding:12px;margin-top:9px}
.marketing .line:first-of-type strong,.warehouse .line strong{font-size:23px}
.bar{margin:0 0 14px;height:5px;background:var(--accent);border-radius:8px}
.actions{justify-content:flex-start;margin:14px 0}.ok{background:#ddf8e6;border-radius:12px;padding:14px}
.history{padding:12px 0;border-bottom:1px solid #dae1de}
@media(max-width:940px){.gallery{grid-template-columns:1fr}.concept{max-width:550px;width:100%;margin:auto}}
@media(max-width:590px){.grid{grid-template-columns:1fr}nav{display:grid;grid-template-columns:repeat(3,1fr);gap:5px}nav a{font-size:14px;padding:10px 4px;text-align:center}.phone .pad{padding:16px}.concept{padding:10px}.phone{border-width:4px}header a{font-size:14px}}
.premium{font:15px/1.42 system-ui;background:white;color:var(--ink);border:1px solid #d5e0dc;border-radius:22px;text-align:left}
.premium .brand{display:flex;flex-direction:row;align-items:center;justify-content:space-between;margin:0;padding:12px 21px;background:white;color:var(--ink);font-size:15px;letter-spacing:-.02em}
.premium .brand img{height:66px;width:87px;border:0;border-radius:0;object-position:left center}
.premium .copy{padding:21px}.premium .eyebrow{font-size:10px;font-weight:750;letter-spacing:.14em;text-transform:uppercase}
.premium h3{margin:9px 0 16px;font:normal 37px/1.05 Georgia;letter-spacing:-.05em}
.premium .angle{font-size:19px;font-weight:700;letter-spacing:-.035em;line-height:1.15}
.premium p{font-size:14px;line-height:1.5;margin:8px 0 16px}
.premium .art{height:205px}.premium .facts{margin-top:16px}
.premium .facts .line{display:flex;justify-content:space-between;align-items:center;border:0;border-top:1px solid #83979766;border-radius:0;padding:10px 0;margin:0;background:transparent;color:inherit;font-size:13px}
.premium .facts .line strong{font-size:14px}
.premium .cta{display:flex;align-items:center;justify-content:space-between;gap:8px;background:var(--ink);color:white;margin-top:12px;padding:13px 17px;border-radius:30px;font-weight:650;font-size:14px}
.premium .cta b{font-size:18px}
.premium.s1{background:var(--ink);color:white}
.premium .hero{position:relative;isolation:isolate;padding:134px 21px 6px}
.premium .hero .art,.premium .hero:after{position:absolute;inset:0;height:100%;width:100%;z-index:-2}
.premium .hero:after{content:'';background:linear-gradient(transparent,var(--ink) 98%);z-index:-1}
.premium.s1 h3{font:800 36px/1.05 system-ui;margin-bottom:0}
.premium.s1 .cta{background:var(--tone);color:var(--ink);border-radius:8px}
.premium.s1 .angle{color:var(--tone)}
.premium.s2{background:var(--tone);text-align:center}
.premium.s2 .art,.premium.s2 .art.sample{width:100%;height:174px;border-radius:100px 100px 8px 8px;margin:17px auto}
.premium.s2 h3{font:italic 36px/1 Georgia}
.premium.s2 .cta{border-radius:6px}
select{max-width:100%;font:inherit;padding:9px;border-radius:8px}
@media(max-width:590px){.concept:has(.premium){padding:8px}.premium .copy{padding:17px}}
"""


CSS += """
.phone details.example{display:block;color:#123831;background:#fff;margin:12px 0;padding:10px;border:1px solid #7c9d97;text-align:left}
.phone .example summary,.phone .example a{min-height:44px;padding:10px 4px;cursor:pointer;font:600 16px/1.5 system-ui;color:#104842}
.phone .example a{display:block;text-decoration:underline}
.phone .example p{color:#123831;font:16px/1.45 system-ui}
main,.panel,form,.phone{min-width:0;overflow-wrap:anywhere}
main select,main input,main button,main textarea{max-width:100%;font-size:16px}
main select,main summary{min-height:44px}
main .panel a.btn,main a.primary{display:block;text-align:center;margin:10px 0}
@media(max-width:540px){main button{width:100%}main .actions{display:grid;grid-template-columns:100%}}
"""


def guard(key):
    if not enabled() or key not in SAMPLES:
        raise HTTPException(404)


def owner(request, key):
    guard(key)
    return int(
        require_any_role(request, ("winery", "business", "admin", "studio"))["id"]
    )


def page(key, body, demo=False):
    base = "/ai-demo" if demo else ROOT
    nav = "".join(
        ('<a href="/app/modules/wine/activate"' if k == "wine" else f'<a href="{base}/{k}"')
        + (' aria-current="page"' if k == key and k != "wine" else "")
        + f">{v[0]}</a>"
        for k, v in SAMPLES.items()
    )
    return HTMLResponse(
        f"""<!doctype html><html lang="it"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>QRFacile AI · {SAMPLES[key][0]}</title><style>{CSS}</style><main>
 <header><b>QRFacile <span>AI</span></b><a href="/app/start">Centro Moduli</a></header>
 <section class="lead"><div class="tag">{"Anteprima gratuita" if production() else "Staging privato · Nessun addebito"}</div><h1>{SAMPLES[key][0]} su misura</h1>
 <p>L’AI locale interpreta il tuo stile e propone tre grafiche. I dati della pagina li decidi tu.</p>
 <small>{"Scegli lo stile da applicare a una pagina attiva. Le conferme utilizzano le grafiche AI del piano." if production() else "Scegli una grafica, personalizza la pagina e prova il tuo QR privato. Nessun costo."}</small></section>
 <nav aria-label="Moduli">{nav}</nav>{body}</main></html>""",
        headers=PRIVATE,
    )


@router.get("/ai-assets/samples.png")
def covers():
    guard("link")
    return FileResponse(
        Path(__file__).with_name("ai_samples.png"),
        media_type="image/png",
        headers={"Cache-Control": "private, max-age=900", "X-Robots-Tag": "noindex"},
    )


def artwork(d, key, demo, i=0):
    if not demo and not d["photo"] and d.get("cover"):
        topic = d.get("topic", "auto")
        tile = SECTORS[topic][2]
        if topic in ("solar", "tech", "food"):
            return illustration(topic, i)
        if tile:
            key = tile
        else:
            d = dict(d, cover=False)
    if demo or (d.get("cover") and not d["photo"]):
        x, y = (
            (
                "wine",
                "link",
                "marketing",
                "vcard",
                "menu",
                "events",
                "quiz",
                "warehouse",
            ).index(key)
            % 3,
            list(SAMPLES).index(key) // 3,
        )
        return f'<div class="art sample" style="--x:{x};--y:{y}"></div>'

    if d["photo"]:
        return f'<div class="art"><img alt="" src="{ROOT}/media/{d["photo"]}"></div>'
    # Decorative geometric cover derives its arrangement from the company and module.
    shift = int(hashlib.sha256((d["company"] + key).encode()).hexdigest()[:2], 16) % 100
    return f"""<div class="art"><svg viewBox="0 0 360 160" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
 <circle cx="{135 + shift}" cy="88" r="70" fill="var(--accent)"/>
 <path d="M0 152Q90 -12 173 86T360 38V160H0Z" fill="var(--ink)"/>
 <g fill="none" stroke="var(--tone)" opacity=".8">{"".join(f'<path d="M-20 {130 + j * 7}Q{210 - shift} {j * 6} 195 104T380 {22 + j * 6}"/>' for j in range(13))}</g>
 </svg></div>"""


def demo_controls(key, i):
    """Only fictional examples here. No account data or side effects."""
    if key == "quiz":
        return "".join(
            f'<details class="example"><summary>{choice}</summary>{answer}</details>'
            for choice, answer in (("A · Marte", "Esatto! Gli ossidi di ferro gli danno il colore rosso."),
                                   ("B · Venere", "Riprova. Cerca il pianeta ricco di ossidi di ferro."))
        )
    label, content = {
        "wine": ("Ingredienti e valori nutrizionali", "Esempio · Uva, conservante: solfiti. Energia per 100 ml: 310 kJ / 74 kcal."),
        "link": ("Sfoglia il catalogo", "Poltrona Alba · Bouclé, 82 cm<br>Divano Sera · Lino, 215 cm<br>Tavolo Luna · Rovere, 160 cm"),
        "marketing": ("Mostra il buono", "<b>MODA15</b> · 15% sul primo acquisto. Esempio senza valore commerciale."),
        "vcard": ("Apri il contatto", 'Luca Ferri · Studio Ferri<br><a href="/ai-demo/vcard/esempio.vcf" download>Scarica contatto di esempio</a>'),
        "menu": ("Scopri gli altri gusti", "Limone · 3,50 €<br>Cioccolato · 4 € · Latte<br>Nocciola · 4 € · Latte, nocciole"),
        "events": ("Programma completo", "19:30 · Ingresso<br>20:30 · Trio Aurora<br>22:00 · Jam session<br>23:30 · Chiusura"),
        "warehouse": ("Apri scheda di esempio", "Articolo DF-160 · B / 03 · 24 pezzi. Solo dati fittizi. Accesso reale riservato."),
    }[key]
    return (f'<details class="example"><summary>{label}</summary><p>{content}</p>'
            f'<a href="{ROOT}/{key}?choose={i}">Usa questo stile →</a></details>')


@router.get("/ai-demo/vcard/esempio.vcf")
def example_contact():
    guard("vcard")
    from fastapi.responses import Response
    return Response(
        "BEGIN:VCARD\r\nVERSION:3.0\r\nN:Ferri;Luca;;;\r\nFN:Luca Ferri (esempio)\r\n"
        "ORG:Studio Ferri\r\nEMAIL:luca@example.invalid\r\nEND:VCARD\r\n",
        media_type="text/vcard", headers={"Content-Disposition": 'attachment; filename="esempio.vcf"'},
    )


def phone(key, d, style, i, demo=False):
    ink, light = palette(style, d["accent"])
    accent = d["accent"] or light
    initials = h("".join(w[0] for w in d["company"].split()[:2]).upper())
    logo = (
        f'<img src="{ROOT}/media/{d["logo"]}" alt="Logo">'
        if d["logo"]
        else f'<span class="mono" aria-hidden="true">{initials}</span>'
    )
    brand = f'<div class="brand">{logo}<span>{h(d["company"])}</span></div>'
    modern = not demo and "topic" in d
    if modern and d.get("variations") and d.get("cover"):
        d = dict(d, photo=d["variations"][i])
    art = artwork(d, key, demo, i)
    if modern and d["topic"] == "solar" and not d["accent"]:
        ink, light = (
            ("#114b3a", "#dcf3e7"),
            ("#072c49", "#ffcf58"),
            ("#16433b", "#fcf3df"),
        )[i]
        accent = light
    title = f'<div class="tag">{SAMPLES[key][0]}</div><h3>{h(d["title"])}</h3>'
    rows = "".join(
        f'<div class="line"><span>{h(d["left" + n])}</span><strong>{h(d["right" + n])}</strong></div>'
        for n in ("1", "2")
    )
    if demo:
        rows += demo_controls(key, i)
    body = (
        art + f'<div class="pad">{brand}{title}{rows}</div>',
        f'<div class="pad">{brand}{title}</div>{art}<div class="pad">{rows}</div>',
        f'<div class="pad">{brand}{art}{title}{rows}</div>',
    )[i]
    if modern:
        body = compose(key, d, i, brand, art, rows)
    return f'<div class="phone {"premium " if modern else ""}s{i} {key}" style="--ink:{ink};--tone:{light};--accent:{accent}">{body}</div>'


def cards(key, d, styles, revision=None):
    out = []
    for i, style in enumerate(styles):
        action = (
            f'<a class="btn" href="{ROOT}/{key}?choose={i}#choice">Scegli questa grafica →</a>'
            if revision
            else f'<a class="btn" href="{ROOT}/{key}?choose={i}">Personalizza · {LAYOUTS[i]}</a>'
        )
        out.append(
            f'<section class="concept"><small>0{i + 1} · {LAYOUTS[i]}</small><h2>{h(style)}</h2>{phone(key, d, style, i, revision is None)}{action}</section>'
        )
    return '<div class="gallery">' + "".join(out) + "</div>"


@lru_cache(maxsize=8)
def demo_styles(key):
    return suggest(sample(key)["brief"])


@router.get("/ai-demo/{key}")
def demo(key: str):
    guard(key)
    return page(
        key,
        '<strong>Tocca i pulsanti per provare gli esempi. Scegli Personalizza per iniziare.</strong> · <a href="/app/ai/'
        + key
        + '">Accedi per creare la tua bozza</a><p>'
        + NOTES.get(key, "")
        + "</p>"
        + cards(key, sample(key), demo_styles(key)),
        True,
    )


def latest(cur, uid, key=None):
    condition = " AND module=%s" if key else ""
    return cur.execute(
        "SELECT * FROM ai_studio_designs WHERE owner_id=%s"
        + condition
        + " ORDER BY id DESC LIMIT 1",
        (uid, key) if key else (uid,),
    ).fetchone()


def state(cur, uid, key):
    return latest(cur, uid), latest(cur, uid, key)


def rev(record):
    return record["id"] if record else 0


def hidden(request, head):
    return (
        csrf_input(request)
        + f'<input type="hidden" name="version" value="{rev(head)}">'
    )


def editor(request, key, d, head, layout=-1):
    fields = []
    for name, label, length in zip(FIELDS, LABELS, LIMITS):
        value = h(d[name])
        control = (
            f'<textarea required rows="3" name="{name}" aria-label="{h(label)}" maxlength="{length}">{value}</textarea>'
            if name == "brief"
            else f'<input required name="{name}" aria-label="{h(label)}" maxlength="{length}" value="{value}">'
        )
        fields.append(f"<label>{label}{control}</label>")
    if production() and layout in range(3):
        fields[2:] = [f'<input type="hidden" name="{name}" value="{h(d[name] or sample(key)[name])}">' for name in FIELDS[2:]]
    files = ""
    for name, title in (("logo", "Logo aziendale"), ("photo", "Immagine della pagina")):
        remove = (
            f'<label><input type="checkbox" name="remove_{name}" value="1"> Rimuovi {title.lower()}</label>'
            if d[name]
            else ""
        )
        files += f'<div><label>{title}<input type="file" name="{name}" accept="image/png,image/jpeg,image/webp"></label>{remove}</div>'
    return f"""<form method="post" action="{ROOT}/{key}/generate" enctype="multipart/form-data">
 {hidden(request, head)}<input type="hidden" name="layout" value="{layout}"><p>Nome, descrizione, colore e logo vengono proposti anche negli altri moduli del tuo account. Le bozze salvate conservano la propria versione.</p>
 {fields[0]}{fields[1]}<label>Colore aziendale<input type="color" name="color" value="{d["accent"] or "#19675c"}"></label>
 <label><input name="auto" type="checkbox" value="1" {"checked" if not d["accent"] else ""}> Usa i colori dell’AI. Deseleziona per usare il colore aziendale</label>
 <p>PNG, JPEG o WebP fino a 10 MB per immagine, 25 megapixel e 12.000 pixel per lato. Ridimensionamento automatico.</p><div class="grid">{files}</div>
 <label><input type="checkbox" name="cover" value="1" {"checked" if d.get("cover", True) else ""}> Suggerisci una copertina di settore se manca la foto</label>
 <label>Settore per grafica e testi <select name="sector">{options(d)}</select></label>
 <small>La foto caricata ha la precedenza. Se il settore è incerto usiamo una grafica astratta. Testi e pulsanti suggeriti sono solo anteprime.</small>
 {"<p>Completerai i dati reali nel modulo. I contenuti di esempio servono solo per la bozza.</p>" if production() and layout in range(3) else "<h3>Contenuti · " + SAMPLES[key][0] + "</h3><p>Modifica i dati di esempio prima di salvare. " + NOTES.get(key, "") + "</p>"}
 {fields[2]}<div class="grid">{"".join(fields[3:])}</div>
 <p><small>Il modello MiniLM analizza la descrizione in locale. Salviamo dati, proposte e decisioni nello storico privato per la revisione. Non inserire dati personali o riservati.</small></p>
 <button>{"Salva e continua con " + LAYOUTS[layout] if layout in range(3) else "Salva e genera tre proposte"}</button></form>"""


@router.get(ROOT + "/media/{digest}")
def media(request: Request, digest: str):
    uid = owner(request, "link")
    if not re.fullmatch("[0-9a-f]{64}", digest):
        raise HTTPException(404)
    with pg() as conn:
        row = conn.execute(
            "SELECT webp FROM ai_studio_assets WHERE owner_id=%s AND digest=%s",
            (uid, digest),
        ).fetchone()
    if not row:
        raise HTTPException(404)
    from base64 import b64decode

    return Response(b64decode(row["webp"]), media_type="image/webp", headers=PRIVATE)


@router.get(ROOT + "/{key}")
def studio(request: Request, key: str, choose: int = -1, resume: int = 0):
    uid = owner(request, key)
    with pg() as conn:
        head, current = state(conn, uid, key)
        history = conn.execute(
            "SELECT id,created_at,action,prompt->>'title' AS title FROM ai_studio_designs WHERE owner_id=%s AND module=%s AND action!='cancel' ORDER BY id DESC LIMIT 20",
            (uid, key),
        ).fetchall()
    active = current and current["action"] != "cancel"
    if resume == 1 and active and current["selected"] is not None and current["prompt"].get("guided"):
        return RedirectResponse(f"{ROOT}/{key}/prova#grafica", 303, headers=PRIVATE)
    if choose != -1 and choose not in range(3):
        raise HTTPException(422)
    if active and choose in range(3) and (not production() or "topic" in current["prompt"]):
        return RedirectResponse(f"{ROOT}/{key}/prova?choice={choose}", 303, headers=PRIVATE)
    d = sample(key)
    if active:
        d.update(current["prompt"])
    else:
        d.update(dict.fromkeys(FIELDS, ""))
    if head:
        for name in ("company", "brief", "accent", "logo"):
            d[name] = head["prompt"][name]
    if choose in range(3):
        return page(key, f'<h2>Stile {LAYOUTS[choose]} · I tuoi dati</h2>'
                    '<p>La disposizione resta quella scelta. Colori e immagini si adattano alla tua attività.</p>'
                    + editor(request, key, d, head, choose))
    body = f"<details {'' if active else 'open'}><summary>Identità aziendale e contenuti</summary>{editor(request, key, d, head)}</details>"

    def action(intent, label, value=0):
        return f'<form method="post" action="{ROOT}/{key}/review">{hidden(request, head)}<input type="hidden" name="intent" value="{intent}"><input type="hidden" name="value" value="{value}"><button>{label}</button></form>'

    if active:
        if "topic" in current["prompt"]:
            body += f"<p>Settore · {h(SECTORS[current['prompt']['topic']][0])} — Seleziona la grafica e configura la pagina.</p>"
        chosen = current["selected"]
        if not production() and current["prompt"].get("project"):
            from .ai_trial import trial

            with pg() as read:
                live = trial(read, uid, key, current["prompt"])
            if live and live["active"]:
                body += f'<p><a class="btn" href="{ROOT}/{key}/prova/qr">Apri il QR di prova</a></p>'
        if chosen is not None:
            resume = "" if current["prompt"].get("guided") else f"?choice={chosen}"
            body += f'<p><a class="btn primary" href="{ROOT}/{key}/prova{resume}">Continua con {h(current["proposals"][chosen])} →</a></p>'
            body += f'<p class="ok" role="status">Proposta {chosen + 1} salvata come bozza preferita. Nessun pagamento o pubblicazione.</p>'
        styles = current["proposals"]
        body += '<h2 id="proposte">Scegli la grafica</h2>' + cards(
            key, current["prompt"], styles, rev(current)
        )
        body += '<div class="actions">' + action("cancel", "Ritira la bozza") + "</div>"
    else:
        body += f'<a href="/ai-demo/{key}">Guarda le tre proposte di esempio</a>'
    if history:
        body += "<details><summary>Storico · Ripristina una versione</summary><p>Il ripristino crea una nuova bozza e riprende anche l’identità di quella versione.</p>"
        for item in history:
            body += f'<div class="row history"><span>#{item["id"]} · {h(item["title"])}</span>{action("restore", "Ripristina", item["id"])}</div>'
        body += "</details>"
    return page(key, body)


def lock(conn, uid, key, version):
    conn.execute("SELECT pg_advisory_xact_lock(%s)", (uid,))
    head, current = state(conn, uid, key)
    if version != rev(head):
        raise HTTPException(409, "Bozza modificata. Ricarica la pagina.")
    return head, current


def save(conn, uid, key, d, styles, action, selected=None, source=None, model=MODEL):
    conn.execute(
        """INSERT INTO ai_studio_designs(owner_id,module,model,prompt,proposals,action,selected,reviewer_id,source_id)
 VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        (
            uid,
            key,
            model,
            Jsonb(d),
            Jsonb(styles),
            action,
            selected,
            None if action == "generate" else uid,
            source,
        ),
    )
    return RedirectResponse(ROOT + "/" + key, 303, headers=PRIVATE)


@router.post(ROOT + "/{key}/review")
def review(
    request: Request,
    key: str,
    version: int = Form(...),
    csrf_token: str = Form(...),
    intent: str = Form(...),
    value: int = Form(...),
):
    uid = owner(request, key)
    require_csrf(request, csrf_token)
    with pg() as conn:
        _head, current = lock(conn, uid, key, version)
        if intent == "restore":
            current = conn.execute(
                "SELECT * FROM ai_studio_designs WHERE owner_id=%s AND module=%s AND id=%s",
                (uid, key, value),
            ).fetchone()
        elif intent not in ("cancel", "approve_preview") or value not in (0, 1, 2):
            raise HTTPException(400)
        if not current or current["action"] == "cancel":
            raise HTTPException(404)
        if not production() and intent == "cancel" and current["prompt"].get("project"):
            conn.execute(
                "UPDATE ai_studio_trials SET active=false WHERE owner_id=%s AND module=%s AND project=%s",
                (uid, key, current["prompt"]["project"]),
            )
        return save(
            conn,
            uid,
            key,
            current["prompt"],
            current["proposals"],
            intent,
            value if intent == "approve_preview" else None,
            current["id"],
            current["model"],
        )


@router.post(ROOT + "/{key}/generate")
def generate(
    request: Request,
    key: str,
    version: int = Form(...),
    csrf_token: str = Form(...),
    company: str = Form(...),
    brief: str = Form(...),
    title: str = Form(...),
    left1: str = Form(...),
    right1: str = Form(...),
    left2: str = Form(...),
    right2: str = Form(...),
    color: str = Form(...),
    auto: str = Form(""),
    logo: Annotated[UploadFile | None, File()] = None,
    photo: Annotated[UploadFile | None, File()] = None,
    remove_logo: str = Form(""),
    remove_photo: str = Form(""),
    cover: str = Form(""),
    sector: str = Form("auto"),
    layout: int = Form(-1),
):
    uid = owner(request, key)
    require_csrf(request, csrf_token)
    d = {}
    for name, s, limit in zip(
        FIELDS, (company, brief, title, left1, right1, left2, right2), LIMITS
    ):
        if not s.strip() or len(s) > limit or chr(0) in s:
            raise HTTPException(422, "Verifica i campi e la lunghezza dei testi.")
        d[name] = s.strip()
    if not re.fullmatch("#[0-9a-fA-F]{6}", color):
        raise HTTPException(422, "Colore non valido")
    if production() and layout in range(3) and d["title"] == sample(key)["title"]:
        d["title"] = d["company"][:LIMITS[2]]
    d["cover"] = cover == "1"
    d["accent"] = "" if auto else color
    assets = {}
    for name, file in (("logo", logo), ("photo", photo)):
        if file and file.filename:
            try:
                assets[name] = studio_image(file.file)
            except ValueError as ex:
                raise HTTPException(422, str(ex)) from ex
    if sector not in SECTORS:
        raise HTTPException(422, "Verifica il settore")
    prepare(d, sector)
    styles = suggest(d["brief"] + " " + SECTORS[d["topic"]][0])
    with pg() as conn:
        head, current = lock(conn, uid, key, version)
        for name, prev, remove in (
            ("logo", head, remove_logo),
            ("photo", current, remove_photo),
        ):
            d[name] = (
                prev["prompt"][name]
                if prev
                and not remove
                and not (name == "photo" and prev["action"] == "cancel")
                else ""
            )
            if name in assets:
                digest = hashlib.sha256(assets[name].encode()).hexdigest()
                conn.execute(
                    "INSERT INTO ai_studio_assets(owner_id,digest,webp) VALUES (%s,%s,%s) ON CONFLICT DO NOTHING",
                    (uid, digest, assets[name]),
                )
                d[name] = digest
        if (
            current
            and current["action"] != "cancel"
            and current["prompt"].get("variations")
            and not remove_photo
            and "photo" not in assets
            and current["prompt"]["topic"] == d["topic"]
            and current["prompt"]["company"] == d["company"]
            and d["cover"]
        ):
            d["variations"] = current["prompt"]["variations"]
        if (
            current
            and current["action"] != "cancel"
            and current["prompt"].get("project")
        ):
            d["project"] = current["prompt"]["project"]
        if layout == -1:
            return save(conn, uid, key, d, styles, "generate")
        if layout not in range(3):
            raise HTTPException(422)
        if production():
            d.update(guided=True, actions=[], answer="A", message="")
            save(conn, uid, key, d, styles, "approve_preview", layout)
            return RedirectResponse(f"{ROOT}/{key}/prova", 303, headers=PRIVATE)
        save(conn, uid, key, d, styles, "generate")
        return RedirectResponse(f"{ROOT}/{key}/prova?choice={layout}", 303, headers=PRIVATE)
