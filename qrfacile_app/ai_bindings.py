"""Explicit visual editions for already published resources. No routing changes."""

import logging
import os
import re
import secrets
from html import escape
from urllib.parse import parse_qsl, urlencode
from fastapi import HTTPException, Request, Form
from fastapi.responses import RedirectResponse, HTMLResponse
from .ai_design import SAMPLES, enabled, palette
from .auth_core import get_current_user
from .db import pg
from .module_plans import allocate, production, preview
from .modules import switches
from .ui_shell import LINK_OFF


def available():
    return (
        enabled()
        and os.getenv("QRFACILE_AI_BINDINGS") == "1"
        and (production() or preview())
    )


def targets(key):
    # All predicates are fixed server-side. Recheck the live owner at read time too.
    if key == "wine":
        return """SELECT q.slug,w.owner_user_id AS uid,v.wine_name AS title
        FROM qr_items q JOIN qr_wines v ON v.qr_item_id=q.id JOIN wineries w ON w.id=v.winery_id
        WHERE q.status='attiva' AND (SELECT count(*) FROM qr_wines w2 WHERE w2.qr_item_id=q.id)=1"""
    if key == "vcard":
        return """SELECT slug,owner_user_id AS uid,published->>'first_name' AS title FROM business_cards
        WHERE published IS NOT NULL AND suspended_at IS NULL"""
    if key == "marketing":
        return """SELECT slug,owner_id AS uid,published->>'title' AS title FROM marketing_campaigns
        WHERE published IS NOT NULL AND NOT paused"""
    if key not in ("link", "menu", "events", "quiz", "warehouse"):
        raise HTTPException(404)
    clause = (
        "qr_type='external' AND payload->>'type'='minipage'"
        if key == "link"
        else "qr_type=module"
    )
    return f"SELECT slug,owner_user_id AS uid,title FROM qr_items WHERE status='attiva' AND module='{key}' AND {clause}"


def banner(key, design, assets):
    d = design["prompt"]
    i = design["selected"]
    ink, light = palette(design["proposals"][i], d.get("accent", ""))
    if key == "wine":
        return f'<div aria-hidden="true" style="border-top:{(4, 7, 5)[i]}px {("solid", "double", "dashed")[i]} {ink}"></div>'

    def image(name, style):
        value = assets.get(d.get(name))
        if not value or not re.fullmatch("[A-Za-z0-9+/]+={0,2}", value):
            return ""
        return f'<img alt="" style="{style}" src="data:image/webp;base64,{value}">'

    logo = image(
        "logo",
        "width:54px;height:54px;object-fit:contain;background:white;padding:5px;border-radius:12px",
    )
    photo = image(
        "photo",
        "width:100%;max-height:180px;object-fit:cover;display:block"
        if i != 2
        else "height:104px;width:104px;border-radius:50%;object-fit:cover;margin:0 auto 15px;display:block",
    )
    text = escape(d["company"])
    brand = f'<div style="display:flex;align-items:center;justify-content:{"center" if i == 2 else "flex-start"};gap:12px;padding:16px">{logo}<strong style="color:inherit;overflow-wrap:anywhere">{text}</strong></div>'
    body = brand + photo if i == 1 else photo + brand
    return f'<div style="max-width:740px;margin:12px auto;overflow:hidden;border-radius:16px;background:{ink if i == 1 else light};color:{light if i == 1 else ink};font:600 19px/1.35 system-ui">{body}</div>'


def render(conn, key, uid, design):
    d = design["prompt"]
    if d.get("variations") and d.get("cover"):
        d = dict(d, photo=d["variations"][design["selected"]])
        design = dict(design, prompt=d)
    assets = {}
    if key != "wine":
        for name in ("logo", "photo"):
            if d.get(name):
                row = conn.execute(
                    "SELECT webp FROM ai_studio_assets WHERE owner_id=%s AND digest=%s",
                    (uid, d[name]),
                ).fetchone()
                if not row:
                    raise HTTPException(409, "Immagine non disponibile")
                assets[d[name]] = row["webp"]
    return banner(key, design, assets)


def decorate(response, key, slug):
    if (
        not available()
        or not isinstance(response, HTMLResponse)
        or response.status_code != 200
    ):
        return response
    try:
        with pg() as conn:
            conn.execute("SET LOCAL statement_timeout = '800ms'")
            row = conn.execute(
                f"""SELECT d.owner_id,d.prompt,d.proposals,d.selected FROM ai_page_bindings b
            JOIN ({targets(key)}) t ON t.uid=b.owner_id AND t.slug=b.slug
            JOIN ai_studio_designs d ON d.id=b.design_id AND d.owner_id=b.owner_id AND d.module=b.module
            WHERE b.module=%s AND b.slug=%s AND d.action='approve_preview'""",
                (key, slug),
            ).fetchone()
            if not row:
                return response
            mark = render(conn, key, row["owner_id"], row)
        html = response.body.decode()
        match = re.search(r"<body\b[^>]*>", html, re.I)
        if not match:
            return response
        pos = match.end()
        response.body = (html[:pos] + mark + html[pos:]).encode()
        response.headers["content-length"] = str(len(response.body))
        response.headers["cache-control"] = "private, no-store"
        for k in ("etag", "last-modified"):
            if k in response.headers:
                del response.headers[k]
    except Exception:
        logging.getLogger(__name__).warning(
            "Visual edition unavailable for module %s", key
        )
    return response


def qr_path(conn, key, uid, slug):
    # Reuse the owner's existing exporter; never mint a second slug.
    from urllib.parse import quote
    if key in ("vcard", "marketing"):
        root = "business-cards" if key == "vcard" else "marketing"
        return f"/app/{root}/{quote(slug, safe='')}/qr.png"
    if key == "wine":
        row = conn.execute(
            """SELECT v.id FROM qr_wines v JOIN qr_items q ON q.id=v.qr_item_id
               JOIN wineries w ON w.id=v.winery_id WHERE w.owner_user_id=%s AND q.slug=%s""",
            (uid, slug),
        ).fetchone()
        return f"/app/wine/{row['id']}/export" if row else None
    row = conn.execute(
        "SELECT id FROM qr_items WHERE owner_user_id=%s AND slug=%s AND module=%s",
        (uid, slug, key),
    ).fetchone()
    return f"/app/{key}/{row['id']}/qr.png" if row else None


def refresh_url(request, key):
    """This page with a new address each time: with the same one the browser only scrolls to #grafica."""
    kept = parse_qsl(request.url.query, keep_blank_values=True) if request else []
    kept = [(name, value) for name, value in kept if name != "aggiorna"]
    return f"/app/ai/{key}/prova?{urlencode([*kept, ('aggiorna', secrets.token_hex(6))])}#grafica"


def link_closed(request, key):
    """With QRFacile Link off its pages exist only for admins."""
    if key != "link" or switches.is_enabled("link"):
        return False
    return not request or get_current_user(request).get("role") != "admin"


def wine_closed(request, key):
    """The pages that create wines refuse a company account."""
    return key == "wine" and bool(request) and get_current_user(request).get("role") == "business"


def listed(conn, key, uid, slug):
    """Whether this account finds the page in the list of its AI graphics."""
    return conn.execute(f"SELECT 1 FROM ({targets(key)}) t WHERE t.uid=%s AND t.slug=%s", (uid, slug)).fetchone() is not None


def steps(request, conn, key, uid):
    from .module_plan_ui import action
    create = {
        "wine": ("/app/new-wine", "Crea il lotto Wine", "Per il lotto servono i crediti Wine. Se è il primo vino, crea prima la sua etichetta."),
        "link": ("/app/link/new?kind=minipage", "Crea una mini pagina", "Se richiesto, accetta le condizioni di Link, poi scegli Mini pagina."),
        "vcard": ("/app/business-cards/new", "Crea il biglietto", "Salva i dati e pubblica il biglietto."),
        "marketing": ("/app/marketing/new", "Crea la campagna", "Compila e pubblica la campagna."),
        "menu": ("/app/menu/new", "Crea il menù", "Salva i piatti e pubblica il menù."),
        "events": ("/app/events/new", "Crea l’evento", "Salva e pubblica il programma."),
        "quiz": ("/app/quiz/new", "Crea il quiz", "Salva le domande e pubblica il quiz."),
        "warehouse": ("/app/warehouse/new", "Crea la scheda interna", "Salva la scheda e prepara il QR interno. Resta riservato."),
    }
    path, label, tip = create[key]
    result = ""
    if production():
        passes = conn.execute(
            "SELECT sku, starts_at<=now() AND (ends_at IS NULL OR ends_at>now()) AS active FROM module_passes WHERE owner_id=%s",
            (uid,),
        ).fetchall()
        if not any(r["active"] for r in passes):
            if not any(r["sku"] == "trial" for r in passes):
                result = ('<p>Per applicare la grafica attiva la prova. Nessuna carta, nessun rinnovo automatico. Crediti Wine separati.</p>'
                          + action(request, "trial", "Avvia 90 giorni gratis e continua", key))
            else:
                result = '<p>La prova è terminata. <a href="/app/piani">Consulta i piani</a></p>'
    if link_closed(request, key):
        return result, f"<p>{LINK_OFF}: per ora non si possono creare nuove mini pagine.</p>"
    if wine_closed(request, key):
        return result, "<p>I vini si creano con un account cantina, studio o collaboratore.</p>"
    # The first item hides «Applica grafica»: only a missing or expired plan belongs there.
    first = '<a class="btn" href="/app/new-wine-master">Crea la prima etichetta</a> ' if key == "wine" else ""
    return result, f"""<p>{tip}</p>{first}<a class="btn primary" href="{path}">{label} →</a>
        <p>Dopo la pubblicazione, tocca «Riprendi la grafica AI» accanto al QR e conferma lo stile.</p>
        <a class="btn" href="{escape(refresh_url(request, key))}">Aggiorna elenco QR</a>"""


def controls(request, conn, key, uid, head, design):
    from .ai_studio import hidden, ROOT

    rows = conn.execute(
        f"""SELECT t.slug,t.title,b.design_id FROM ({targets(key)}) t
        LEFT JOIN ai_page_bindings b ON b.owner_id=t.uid AND b.slug=t.slug AND b.module=%s
        WHERE t.uid=%s AND t.slug IS NOT NULL ORDER BY t.title,t.slug""",
        (key, uid),
    ).fetchall()
    note = {
        "wine": "Solo fascia cromatica. Nessun messaggio commerciale o immagine.",
        "link": "Sono disponibili solo le mini pagine. I reindirizzamenti e i file restano invariati.",
        "warehouse": "La pagina rimane riservata al personale autorizzato.",
    }.get(key, "")
    result = (
        f'<section id="grafica" class="panel"><h2>Scegli una pagina o crea il QR</h2><p>{note} I contenuti e il QR originali restano invariati. Viene applicata solo la grafica qui sotto. Una scelta AI per nuova grafica e pagina.</p>'
        + render(conn, key, uid, design)
    )
    plan, guide = steps(request, conn, key, uid)
    result += plan
    if not rows:
        result += guide
    for r in rows:
        result += f"""<form method="post" action="{ROOT}/{key}/grafica">{hidden(request, head)}
        <input type="hidden" name="slug" value="{escape(r["slug"])}">
        <input type="hidden" name="previous" value="{r["design_id"] or 0}">
        <p>{escape(r["title"] or SAMPLES[key][0])} · {escape(r["slug"])}</p>"""
        if r["design_id"] == design["id"]:
            result += "<strong>Grafica applicata · QR invariato</strong>"
            url = qr_path(conn, key, uid, r["slug"])
            if url and not link_closed(request, key):
                label = "Apri esportazione QR Wine" if key == "wine" else "Scarica QR " + ("interno " if key == "warehouse" else "") + "PNG"
                result += f'<a class="btn primary" href="{escape(url)}">{label}</a>'
        elif not plan:
            result += '<button name="intent" value="apply">Applica grafica · 1 conferma AI</button>'
        if r["design_id"]:
            result += '<button name="intent" value="remove">Ripristina grafica originale</button>'
        result += "</form>"
    return (
        result
        + (
            guide if rows else ""
        )
        + "</section>"
    )


def assign(conn, uid, key, slug, previous, design, intent):
    if not conn.execute(
        f"SELECT 1 FROM ({targets(key)}) t WHERE t.uid=%s AND t.slug=%s FOR SHARE",
        (uid, slug),
    ).fetchone():
        raise HTTPException(404)
    old = conn.execute(
        "SELECT owner_id,design_id FROM ai_page_bindings WHERE module=%s AND slug=%s FOR UPDATE",
        (key, slug),
    ).fetchone()
    if old and old["owner_id"] != uid:
        raise HTTPException(409)
    if (old["design_id"] if old else 0) != previous:
        raise HTTPException(409, "La grafica è cambiata. Ricarica la pagina.")
    if intent == "remove":
        conn.execute(
            "DELETE FROM ai_page_bindings WHERE module=%s AND slug=%s AND owner_id=%s",
            (key, slug, uid),
        )
    elif intent == "apply":
        if previous == design["id"]:
            return
        import hashlib

        style = hashlib.sha256(render(conn, key, uid, design).encode()).hexdigest()
        if not allocate(conn, uid, "ai", f"page:{key}:{slug}:{style}"):
            raise HTTPException(
                403, "Avvia la prova gratuita prima di applicare la grafica."
            )
        result = conn.execute(
            """INSERT INTO ai_page_bindings(module,slug,owner_id,design_id) VALUES(%s,%s,%s,%s)
          ON CONFLICT(module,slug) DO UPDATE SET design_id=EXCLUDED.design_id
          WHERE ai_page_bindings.owner_id=EXCLUDED.owner_id RETURNING design_id""",
            (key, slug, uid, design["id"]),
        ).fetchone()
        if not result:
            raise HTTPException(409)
    else:
        raise HTTPException(422)


def already_done(conn, uid, key, slug, design, intent):
    """The same form sent twice: the page already is as this request wants it, nothing else to do."""
    if not conn.execute(
        f"SELECT 1 FROM ({targets(key)}) t WHERE t.uid=%s AND t.slug=%s", (uid, slug)
    ).fetchone():
        return False
    row = conn.execute(
        "SELECT owner_id,design_id FROM ai_page_bindings WHERE module=%s AND slug=%s", (key, slug)
    ).fetchone()
    if intent == "apply":
        return bool(row) and (row["owner_id"], row["design_id"]) == (uid, design["id"])
    return intent == "remove" and not row


def bind(
    request: Request,
    key: str,
    version: int = Form(...),
    slug: str = Form(...),
    previous: int = Form(...),
    intent: str = Form(...),
    csrf_token: str = Form(...),
):
    from .ai_studio import owner, lock, require_csrf, ROOT

    if not available():
        raise HTTPException(404)
    uid = owner(request, key)
    require_csrf(request, csrf_token)
    with pg() as conn:
        _, design = lock(conn, uid, key, version)
        if (
            not design
            or design["selected"] is None
            or not design["prompt"].get("guided")
        ):
            raise HTTPException(409)
        if not already_done(conn, uid, key, slug, design, intent):
            assign(conn, uid, key, slug, previous, design, intent)
    return RedirectResponse(f"{ROOT}/{key}/prova#grafica", 303)
