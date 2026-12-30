"""QRFacile Marketing. Tenant-owned pages and anonymous daily request counts."""

import csv
import hashlib
import io
import os
import re
import secrets
from datetime import datetime, timedelta, timezone
from html import escape as esc
from urllib.parse import urlsplit

import segno
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from psycopg.types.json import Jsonb
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

from qrfacile_app.ai_design import design_link, resume_link
from qrfacile_app.auth_core import require_any_role
from qrfacile_app.marketing_image import MAX_IMAGE, image_data
from qrfacile_app.marketing_beta import enabled, active, deadline
from qrfacile_app.csrf_core import csrf_input, require_csrf
from qrfacile_app.db import pg
from qrfacile_app.marketing import FIELDS, ROME, SOCIAL, THEMES, clean, ink, state
from qrfacile_app.ui_shell import page

router = APIRouter()
ROOT = "/app/marketing"
PRIVATE = {
    "Cache-Control": "no-store",
    "X-Robots-Tag": "noindex, nofollow",
    "Referrer-Policy": "no-referrer",
}
# Pagine con il menu dell'account: agli altri siti non dicono nulla, al nostro si',
# altrimenti il server non riconosce i moduli del menu, come l'uscita.
PRIVATE_PAGE = {**PRIVATE, "Referrer-Policy": "same-origin"}
ASSETS = '<link rel="stylesheet" href="/static/marketing.css">'
ROLES = ("business", "admin", "winery", "studio", "collaborator")


def guard():
    if not enabled():
        raise HTTPException(404)


def owner(request):
    guard()
    user = require_any_role(request, ROLES)
    secret = (os.getenv("CSRF_SECRET") or os.getenv("SESSION_SECRET") or "").strip()
    if not secret or secret.endswith("-change-in-production"):
        raise HTTPException(503, "Configurazione di sicurezza incompleta.")
    if "email_verified" not in user:
        with pg() as db:
            user = db.execute("SELECT id,role,email,email_verified FROM users WHERE id=%s", (user["id"],)).fetchone()
        if not user:
            raise HTTPException(403)
    if user["role"] not in ROLES or (
        user["role"] != "admin" and not user.get("email_verified")
    ):
        raise HTTPException(403, "Verifica l’email per accedere alle campagne.")
    return user


def check_slug(slug):
    if not re.fullmatch("[a-f0-9]{24}", slug):
        raise HTTPException(404)


def owned(slug, uid):
    check_slug(slug)
    with pg() as db:
        row = db.execute(
            "SELECT * FROM marketing_campaigns WHERE slug=%s AND owner_id=%s",
            (slug, uid),
        ).fetchone()
    if not row:
        raise HTTPException(404)
    return row


def public_url(request, slug):
    base = str(request.app.state.app_base_url).rstrip("/")
    parts = urlsplit(base)
    if (
        (parts.scheme != "https" and not (os.getenv("APP_ENV") == "staging" and base == "http://192.168.1.139:8001"))
        or not parts.hostname
        or parts.path
        or parts.username is not None
        or parts.query
        or parts.fragment
    ):
        raise HTTPException(503, "Configura l’indirizzo HTTPS del servizio.")
    return f"{base}/m/{slug}"


def admin(user, body):
    return HTMLResponse(
        page(
            title="QRFacile Marketing",
            subtitle="Campagne e pagine promozionali",
            body_html=ASSETS + f'<div class="mk">{body}</div>',
            user_email=user["email"],
            role=user["role"],
        ),
        headers=PRIVATE_PAGE,
    )


def button(href, label, primary=False):
    return f'<a class="mk-btn{" mk-main" if primary else ""}" href="{esc(href)}">{esc(label)}</a>'


def action(label, intent, primary=False):
    target = ' formtarget="_blank"' if intent == "preview" else ""
    return f'<button type="submit" class="mk-btn{" mk-main" if primary else ""}" name="intent" value="{intent}"{target}>{label}</button>'


def landing(data, preview=False):
    def link(url, label, css=""):
        if not url:
            return ""
        return f'<a class="{css}" rel="noopener noreferrer nofollow" href="{esc(url)}">{esc(label)}</a>'

    def picture(key, css):
        return (
            f'<img class="{css}" alt="" src="data:image/webp;base64,{esc(data[key])}">'
            if data.get(key)
            else ""
        )

    ribbon = (
        '<p style="text-align:center">Anteprima privata · nessun conteggio</p>'
        if preview
        else ""
    )
    coupon = ""
    if data["coupon"]:
        coupon = f"""<section class="mk-ticket">Il tuo buono
        <strong id="coupon">{esc(data["coupon"])}</strong><p>{esc(data["conditions"])}</p>
        <button id="copy-coupon" hidden>Copia codice</button><span role="status" id="copy-state"></span></section>
        <script defer src="/static/marketing-coupon.js"></script>"""
    links = "".join(link(data[k], label) for k, label in SOCIAL.items())
    if data["whatsapp"]:
        links = (
            link("https://wa.me/" + data["whatsapp"][1:], "Scrivi su WhatsApp", "mk-wa")
            + links
        )
    color = data["color"]
    body = f"""<!doctype html><html lang="it"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>{esc(data["title"])} · {esc(data["brand"])}</title>{ASSETS}</head><body class="mk-site">{ribbon}
    <main class="mk-poster {data["theme"]}" style="--accent:{color};--ink:{ink(color)}">
    {picture("cover", "mk-cover")}<div class="mk-pad">
    <div class="mk-brand">{picture("logo", "")}{esc(data["brand"])}</div>
    <h1>{esc(data["title"])}</h1><p>{esc(data["body"])}</p>{coupon}
    {link(data["url"], data["cta"] or "Scopri di più", "mk-cta")}
    <div class="mk-links">{links}</div></div></main></body></html>"""
    return HTMLResponse(body, headers=PRIVATE)


@router.get("/app/marketing")
def index(request: Request):
    user = owner(request)
    with pg() as db:
        rows = db.execute(
            """SELECT c.slug,c.draft->>'title' AS title,c.draft->>'brand' AS brand,c.paused,
            CASE WHEN c.published IS NOT NULL THEN jsonb_build_object('start',c.published->>'start','end',c.published->>'end') END AS live,
            c.draft IS DISTINCT FROM c.published AS changed,
            COALESCE((SELECT sum(openings) FROM marketing_days d WHERE d.campaign=c.slug),0) AS hits
            FROM marketing_campaigns c WHERE c.owner_id=%s ORDER BY c.updated_at DESC""",
            (user["id"],),
        ).fetchall()
    now = datetime.now(timezone.utc)
    body = f"""<div class="mk-bar">{button("/app/start", "← Centro moduli")}{button(ROOT + "/new", "+ Nuova campagna", True)}</div>
    <h2>Le tue campagne</h2><p class="mk-hint">Ogni campagna ha un QR stabile. Puoi cambiare pagina, offerta e date senza ristamparlo.</p>"""
    if active():
        body += f"<p>Beta gratuita fino al {deadline()}, ora italiana. Nessun rinnovo automatico.</p>"
    else:
        body = "<h2>Beta conclusa</h2><p>Nessun addebito. Puoi consultare o sospendere le campagne pubblicate.</p>"
    body += design_link("marketing")
    if not rows and active():
        body += (
            '<div class="mk-pane"><h2>Da un QR alla tua prossima offerta</h2><p>Scegli un modello, aggiungi un messaggio e decidi quando renderlo visibile.</p>'
            + button(ROOT + "/new", "Crea la prima campagna", True)
            + "</div>"
        )
    for row in rows:
        path = ROOT + "/" + row["slug"]
        status = state(row["live"], row["paused"], now)
        changed = " · Modifiche in bozza" if row["changed"] and row["live"] else ""
        body += f"""<article class="mk-pane"><div class="mk-bar"><span class="mk-tag">{status}</span>
        <b>{row["hits"]} aperture</b></div><h2>{esc(row["title"])}</h2><p>{esc(row["brand"])}{changed}</p>
        <div class="mk-buttons">{button(path, "Gestisci", True)}{button(path + "/stats", "Statistiche")}{button(path + "/qr.svg", "QR SVG")}</div></article>"""
    return admin(user, body)


def editor(request, user, row=None, error="", values=None):
    data = values if values is not None else row["draft"] if row else {}
    path = ROOT + "/" + (row["slug"] if row else "new")

    def field(key):
        label, limit = FIELDS[key]
        value = esc(str(data.get(key, "")))
        if key in ("body", "conditions"):
            control = f'<textarea aria-label="{esc(label)}" name="{key}" rows="4" maxlength="{limit}">{value}</textarea>'
        else:
            required = " required" if key in ("title", "brand") else ""
            placeholder = (
                "https://…"
                if key in ("url", *SOCIAL)
                else "+39…"
                if key == "whatsapp"
                else ""
            )
            control = f'<input aria-label="{esc(label)}" name="{key}" maxlength="{limit}" value="{value}" placeholder="{placeholder}"{required}>'
        return f"<label>{label}{control}</label>"

    def upload(key, label):
        saved = (
            f'<label><input type="checkbox" name="remove_{key}"> Rimuovi {label.lower()}</label>'
            if row and row["draft"].get(key)
            else ""
        )
        return f'<label>{label}<input type="file" accept="image/png,image/jpeg,image/webp" name="{key}"></label>{saved}'

    options = "".join(
        f'<option value="{k}"{" selected" if data.get("theme") == k else ""}>{v}</option>'
        for k, v in THEMES.items()
    )
    status = ""
    review = ""
    if row:
        live = row["published"]
        status = state(live, row["paused"], datetime.now(timezone.utc))
        url = public_url(request, row["slug"])
        review = f"""<div class="mk-pane"><div class="mk-bar"><b class="mk-tag">{status}</b>{button(path + "/stats", "Statistiche")}</div>
        <img width="154" alt="QR della campagna" src="{path}/qr.svg"><p>{esc(url)}</p>
        <div class="mk-buttons">{button(path + "/qr.svg", "QR SVG")}{button(path + "/qr.png", "QR PNG")}{button(url, "Apri pagina") if status == "Attiva" else ""}</div>
        <p class="mk-hint">Il QR apre la pagina solo durante il periodo attivo.</p>"""
        if live:
            review += f"""<form method="post" action="{path}/status">{csrf_input(request)}<input type="hidden" name="revision" value="{row["revision"]}">
            {action("Riattiva" if row["paused"] else "Sospendi", "resume" if row["paused"] else "pause")}</form>"""
        if live and live != row["draft"]:
            review += '<p class="mk-tag mk-warn">Modifiche non pubblicate</p>'
        review += "</div>"
    alert = (
        f'<p class="mk-tag mk-warn" role="alert">{esc(error)} Se avevi caricato immagini, selezionale di nuovo.</p>'
        if error
        else ""
    )
    dates = "".join(
        f'<label>{label}<input type="datetime-local" name="{key}" value="{esc(str(data.get(key, "")))}"></label>'
        for key, label in (("start", "Inizio"), ("end", "Fine"))
    )
    operation = "" if row else f'<input type="hidden" name="operation" value="{secrets.token_hex(16)}">'
    html = f"""<div class="mk-bar">{button(ROOT, "← Tutte le campagne")}<b>{"Modifica campagna" if row else "Nuova campagna"}</b></div>{alert}
    <div class="mk-grid"><form id="mk-edit" action="{path}" method="post" enctype="multipart/form-data">
    {csrf_input(request)}<input type="hidden" name="revision" value="{row["revision"] if row else 0}">{operation}
    <section class="mk-pane"><h2>1. La tua pagina</h2>{field("brand")}{field("title")}{field("body")}
    <div class="mk-two"><label>Modello<select name="theme">{options}</select></label>
    <label>Colore principale<input type="color" name="color" value="{esc(str(data.get("color", "#145a50")))}"></label></div>
    {upload("logo", "Logo")}{upload("cover", "Immagine di copertina")}<p class="mk-hint">PNG, JPEG o WebP fino a 1 MB per immagine.</p>
    {action("Anteprima smartphone ↗", "preview")}</section>
    <section class="mk-pane"><h2>2. Azione e buono digitale</h2>{field("cta")}{field("url")}{field("coupon")}{field("conditions")}
    <p class="mk-hint">Il codice è condiviso. Configura lo stesso sconto in negozio o sul tuo e-commerce.</p></section>
    <section class="mk-pane"><h2>3. Contatti e profili</h2>{field("whatsapp")}{"".join(field(k) for k in SOCIAL)}</section>
    <section class="mk-pane"><h2>4. Programmazione</h2>{dates}<p class="mk-hint">Ora italiana. Lascia vuoti i campi per iniziare subito e proseguire senza scadenza.</p>
    <div class="mk-buttons">{action("Salva bozza", "draft")}{action("Pubblica", "publish", True)}</div></section></form>
    <aside>{review}<div class="mk-pane"><h2>Prima di pubblicare</h2><p>Apri l’anteprima per provare il modello. Nessuna visita di anteprima viene conteggiata.</p>
    <p class="mk-hint">La bozza resta privata. Pubblica per aggiornare la pagina collegata al QR. Una campagna sospesa resta in pausa finché non la riattivi.</p>
    <button class="mk-btn" form="mk-edit" name="intent" value="preview" formtarget="_blank">Prova la pagina ↗</button></div></aside></div>"""
    if row and row["published"] and not row["paused"]:
        html += resume_link("marketing")
    return admin(user, html)


@router.get("/app/marketing/{slug}")
def edit(request: Request, slug: str):
    user = owner(request)
    if not active() and slug == "new":
        raise HTTPException(403, "Beta conclusa")
    return editor(request, user, None if slug == "new" else owned(slug, user["id"]))


def revision(form):
    value = form.get("revision", "")
    if not isinstance(value, str) or not re.fullmatch("[0-9]{1,9}", value):
        raise HTTPException(422)
    return int(value)


CHANGED = "La campagna è cambiata. Riaprila prima di salvare."


def reopen(slug):
    return RedirectResponse(ROOT + "/" + slug, status_code=303)


def already_saved(row, rev, data, intent):
    """The same form sent twice (double click, slow network): the first one did the job."""
    return bool(row and row["revision"] == rev + 1 and row["draft"] == data
                and (intent == "draft" or row["published"] == data))


def persist(request, slug, user, form, files):
    uid = user["id"]
    row = None if slug == "new" else owned(slug, uid)
    rev = revision(form)
    intent = form.get("intent")
    changed = rev != (row["revision"] if row else 0)
    if changed and (not row or intent == "preview"):
        raise HTTPException(409, CHANGED)
    if not active() and intent != "preview":
        raise HTTPException(403, "Beta conclusa")
    if intent not in ("preview", "draft", "publish"):
        raise HTTPException(422)
    try:
        data = clean(form)
        for key in ("logo", "cover"):
            if key in files:
                data[key] = image_data(files[key])
            elif row and not form.get("remove_" + key) and row["draft"].get(key):
                data[key] = row["draft"][key]
    except ValueError as exc:
        if changed:
            raise HTTPException(409, CHANGED) from exc
        response = editor(request, user, row, str(exc), form)
        response.status_code = 422
        return response
    if intent == "preview":
        return landing(data, True)
    if changed:
        if already_saved(row, rev, data, intent):
            return reopen(slug)
        raise HTTPException(409, CHANGED)
    from .shield.urls import profile
    profile(uid,uid,data,"MARKETING")
    with pg() as db:
        if not row:
            # The address comes from the opened form: sending it twice finds the campaign already there.
            operation = form.get("operation", "")
            slug = secrets.token_hex(12)
            if re.fullmatch("[a-f0-9]{32}", operation):
                sent = hashlib.sha256(f"campaign:{uid}:{operation}".encode()).hexdigest()[:24]
                db.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (sent,))
                previous = db.execute("SELECT * FROM marketing_campaigns WHERE slug=%s", (sent,)).fetchone()
                if previous and already_saved(previous, 0, data, intent):
                    return reopen(sent)
                slug = slug if previous else sent
            db.execute(
                "INSERT INTO marketing_campaigns(slug,owner_id,draft,published) VALUES (%s,%s,%s,%s)",
                (slug, uid, Jsonb(data), Jsonb(data) if intent == "publish" else None),
            )
        else:
            saved = db.execute(
                """UPDATE marketing_campaigns SET draft=%s,
                      published=CASE WHEN %s THEN %s ELSE published END,
                      revision=revision+1, updated_at=now()
                      WHERE owner_id=%s AND slug=%s AND revision=%s""",
                (Jsonb(data), intent == "publish", Jsonb(data), uid, slug, rev),
            )
            if saved.rowcount != 1:
                if already_saved(owned(slug, uid), rev, data, intent):
                    return reopen(slug)
                raise HTTPException(409, CHANGED)
        if intent=="publish" and not (row and row.get("published")):
            from qrfacile_app.module_plans import allocate
            allocate(db, uid, "marketing", slug)
    return reopen(slug)


@router.post("/app/marketing/{slug}")
async def save(request: Request, slug: str):
    user = await run_in_threadpool(owner, request)
    length = request.headers.get("content-length", "")
    if not length.isdecimal() or int(length) > 2_100_000:
        raise HTTPException(413)
    async with request.form(max_files=2, max_fields=32) as form:
        values = {k: v for k, v in form.items() if isinstance(v, str)}
        token = values.get("csrf_token", "")
        require_csrf(request, token if token.isascii() else "")
        files = {}
        for key in ("cover", "logo"):
            upload = form.get(key)
            if isinstance(upload, UploadFile) and upload.filename:
                files[key] = await upload.read(MAX_IMAGE + 1)
        return await run_in_threadpool(persist, request, slug, user, values, files)


@router.post("/app/marketing/{slug}/status")
async def toggle(request: Request, slug: str):
    user = await run_in_threadpool(owner, request)
    check_slug(slug)
    async with request.form(max_files=0, max_fields=3) as form:
        token = form.get("csrf_token", "")
        require_csrf(
            request, token if isinstance(token, str) and token.isascii() else ""
        )
        mode = form.get("intent")
        rev = revision(form)
    if mode == "resume" and not active():
        raise HTTPException(403, "Beta conclusa")
    if mode not in ("pause", "resume"):
        raise HTTPException(422)

    def update():
        row = owned(slug, user["id"])
        if not row["published"]:
            raise HTTPException(409)
        if row["revision"] == rev + 1 and row["paused"] == (mode == "pause"):
            return  # Same button pressed twice: already done.
        if mode=="resume":
            from .shield.urls import profile
            profile(user["id"],user["id"],row["published"],"RESUME")
        with pg() as db:
            changed = db.execute(
                """UPDATE marketing_campaigns SET paused=%s,revision=revision+1,updated_at=now()
                WHERE owner_id=%s AND slug=%s AND revision=%s AND published IS NOT NULL""",
                (mode == "pause", user["id"], slug, rev),
            )
            if changed.rowcount != 1:
                raise HTTPException(409, CHANGED)

    await run_in_threadpool(update)
    return reopen(slug)


@router.get("/app/marketing/{slug}/qr.{kind}")
def qr(request: Request, slug: str, kind: str):
    user = owner(request)
    owned(slug, user["id"])
    if kind not in ("svg", "png"):
        raise HTTPException(404)
    buffer = io.BytesIO()
    segno.make(public_url(request, slug), error="m", micro=False).save(
        buffer, kind=kind, scale=32 if kind == "png" else 5, border=4, light="white"
    )
    return Response(
        buffer.getvalue(),
        media_type="image/png" if kind == "png" else "image/svg+xml",
        headers={
            **PRIVATE,
            "Content-Disposition": f'attachment; filename="marketing-{slug}.{kind}"',
        },
    )


@router.get("/app/marketing/{slug}/stats")
def stats(request: Request, slug: str, download: bool = False):
    user = owner(request)
    row = owned(slug, user["id"])
    today = datetime.now(ROME).date()
    start = today - timedelta(days=29)
    with pg() as db:
        counts = {
            x["day"]: x["openings"]
            for x in db.execute(
                """SELECT day,openings FROM marketing_days WHERE campaign=%s AND day BETWEEN %s AND %s ORDER BY day""",
                (slug, start, today),
            )
        }
    series = [
        (day, counts.get(day, 0))
        for day in (start + timedelta(days=i) for i in range(30))
    ]
    if download:
        buf = io.StringIO()
        csv.writer(buf, delimiter=";").writerows([("Data", "Aperture"), *series])
        return Response(
            buf.getvalue(),
            media_type="text/csv",
            headers={
                **PRIVATE,
                "Content-Disposition": 'attachment; filename="aperture.csv"',
            },
        )
    top = max([1, *counts.values()])
    bars = "".join(
        f'<span title="{day} · {n}" style="height:{100 * n / top:.1f}%"></span>'
        for day, n in series
    )
    details = "".join(
        f"<tr><td>{day.strftime('%d/%m/%Y')}</td><td>{n}</td></tr>"
        for day, n in reversed(series)
    )
    body = f"""{button(ROOT + "/" + slug, "← Campagna")}<div class="mk-pane"><h2>{esc(row["draft"]["title"])}</h2>
    <b>{sum(counts.values())} aperture negli ultimi 30 giorni · {counts.get(today, 0)} oggi</b>
    <div class="mk-trend" aria-hidden="true">{bars}</div><p class="mk-hint">Ora italiana. Le aperture possono includere visite ripetute e bot. Nessun identificativo del visitatore è salvato nelle statistiche.</p>
    {button("?download=true", "Scarica CSV")}<details><summary>Dettaglio giornaliero</summary><table><thead><tr><th>Giorno</th><th>Aperture</th></tr></thead><tbody>{details}</tbody></table></details></div>"""
    return admin(user, body)


@router.get("/m/{slug}")
def public(slug: str):
    guard()
    check_slug(slug)
    with pg() as db:
        row = db.execute(
            "SELECT published,paused FROM marketing_campaigns WHERE slug=%s FOR SHARE",
            (slug,),
        ).fetchone()
        now = datetime.now(timezone.utc)
        if not row or state(row["published"], row["paused"], now) != "Attiva":
            return HTMLResponse(
                "<p>Campagna non disponibile.</p>", status_code=404, headers=PRIVATE
            )
        db.execute(
            """INSERT INTO marketing_days (campaign,day,openings) VALUES (%s,%s,1)
            ON CONFLICT(campaign,day) DO UPDATE SET openings=marketing_days.openings+1""",
            (slug, now.astimezone(ROME).date()),
        )
    from qrfacile_app.ai_bindings import decorate
    return decorate(landing(row["published"]),"marketing",slug)
