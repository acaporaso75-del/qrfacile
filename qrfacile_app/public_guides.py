"""Only public editorial records can be routed or exported here."""
import json
from html import escape

from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse

from qrfacile_app.guide_content import GUIDES

ORIGIN = "https://www.qrfacile.it"
MODULES = tuple(GUIDES["en"]["modules"])


def path(lang, key=None):
    slug = GUIDES[lang]["modules"][key]["slug"] if key else ""
    return f"/guides/{lang}" + (f"/{slug}" if slug else "")


PAGES = {path(lang, key): (lang, key) for lang in GUIDES for key in (None, *MODULES)}


def languages(key=None):
    return " ".join(
        f'<a lang="{lang}" hreflang="{lang}" href="{path(lang, key)}">{data["language"]}</a>'
        for lang, data in GUIDES.items()
    )


def home_links():
    return (
        '<nav aria-label="Guide QRFacile" style="padding:24px 12px;text-align:center;line-height:2.4">'
        '<a href="/static/scopri/index.html">Scopri gli otto moduli QRFacile</a>'
        '<br>' + languages() + '</nav>'
    )


def card(lang, key):
    item = GUIDES[lang]["modules"][key]
    return f"""<a class="tile" href="{path(lang, key)}">
    <img width="960" height="640" loading="lazy" alt="" src="/static/scopri/{key}.jpg">
    <h2>{escape(item['title'])}</h2><p>{escape(item['summary'])}</p></a>"""


def guide(request: Request):
    # Use the registered route, never the incoming host or query string.
    route = request.scope["route"].path
    if route not in PAGES:
        raise HTTPException(404)
    lang, key = PAGES[route]
    data = GUIDES[lang]
    item = data["modules"].get(key, data)
    title = item["title"]
    description = item["summary"] if key else data["intro"]
    url = ORIGIN + route
    alternates = "".join(
        f'<link rel="alternate" hreflang="{code}" href="{ORIGIN}{path(code, key)}">'
        for code in GUIDES
    )
    schema = {
        "@context": "https://schema.org", "@type": "WebPage" if key else "CollectionPage",
        "url": url, "name": title, "description": description, "inLanguage": lang,
        "publisher": {"@type": "Organization", "name": "Enolab S.r.l.", "url": ORIGIN + "/"},
        "isPartOf": {"@type": "WebSite", "name": "QRFacile", "url": ORIGIN + "/"},
    }
    if key:
        schema["mainEntity"] = {
            "@type": "Question", "name": item["question"],
            "acceptedAnswer": {"@type": "Answer", "text": item["answer"]},
        }
        pricing = f'<a href="/pricing">{data["pricing"]}</a>' if key == "wine" else ""
        content = f"""<article>
        <img class="hero" width="960" height="640" alt="" src="/static/scopri/{key}.jpg">
        <div><h2>{escape(item['question'])}</h2><p>{escape(item['answer'])}</p>
        <h2>{data['proof']}</h2><p>{escape(data['instructions'])}</p>
        <a href="/static/scopri/{key}.html">{data['example']} →</a> {pricing}</div></article>"""
    else:
        schema["mainEntity"] = {
            "@type": "ItemList", "itemListElement": [
                {"@type": "ListItem", "position": i, "url": ORIGIN + path(lang, module),
                 "name": data["modules"][module]["title"]}
                for i, module in enumerate(MODULES, 1)
            ],
        }
        content = f"""<h2>{data['compare']}</h2><p>{escape(data['choice'])}</p>
        <section>{''.join(card(lang, module) for module in MODULES)}</section>"""
    payload = json.dumps(schema, ensure_ascii=False).replace("<", r"\u003c")
    return HTMLResponse(f"""<!doctype html>
<html lang="{lang}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{escape(title)} | QRFacile</title>
<meta name="description" content="{escape(description)}">
<link rel="canonical" href="{url}">{alternates}
<link rel="alternate" hreflang="x-default" href="{ORIGIN}{path('en', key)}">
<meta property="og:url" content="{url}"><meta property="og:type" content="website">
<meta property="og:title" content="{escape(title)} | QRFacile">
<meta property="og:description" content="{escape(description)}">
<meta property="og:image" content="{ORIGIN}/static/scopri/{key or 'index'}-social.jpg">
<script type="application/ld+json">{payload}</script>
<link rel="stylesheet" href="/static/qr-guides.css"></head><body>
<header><a href="/"><img src="/static/scopri/logo.svg" alt="QRFacile" width="134" height="40"></a>
<nav>{languages(key)}</nav></header>
<main><a href="{path(lang)}">{data['guides']}</a>
<h1>{escape(title)}</h1><p class="lead">{escape(description)}</p>
{content}
<aside><p>{escape(data['notice'])}</p>
<a class="cta" href="mailto:info@enolab.it?subject=QRFacile%20{key or 'B2B'}%20{lang}">{data['contact']} ↗</a></aside>
</main><footer>QRFacile · Enolab S.r.l. · <a href="/privacy">Privacy (IT)</a>
<a href="/terms">Termini (IT)</a> <a href="/support">Supporto (IT)</a></footer>
</body></html>""")
