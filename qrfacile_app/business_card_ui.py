"""Owner-managed team cards; public pages use a published snapshot."""

import hashlib
import hmac
from starlette.background import BackgroundTask
from . import business_card_social as social
from . import smartcard_trial as trial
from .smartcard_ui import router as social_router
import io
import json
import os
import re
import secrets
from html import escape
from urllib.parse import quote, urlsplit

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from starlette.datastructures import UploadFile

from qrfacile_app.ai_design import design_link, resume_link
from qrfacile_app.business_card import (
    FIELDS,
    MAX_IMAGE,
    MEDIA,
    TEMPLATES,
    clean_profile,
    document,
    image_data,
    link,
    render_profile,
    vcard,
)
from qrfacile_app.csrf_core import require_csrf
from qrfacile_app.media import in_image_thread

router = APIRouter()
PRIVATE = {"Cache-Control": "no-store", "X-Robots-Tag": "noindex, nofollow"}
# La regola di sicurezza dell'anteprima ammette solo immagini data: senza un'icona dichiarata
# il browser chiede /favicon.ico e la regola lo blocca.
PREVIEW_ICON = '<link rel="icon" href="data:image/svg+xml,' + quote(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"><rect width="16" height="16" rx="4" fill="#0f766e"/>'
    '<path fill="#fff" d="M3 3h4v4H3zM9 3h4v4H9zM3 9h4v4H3zM10 10h3v3h-3z"/></svg>') + '">'


def enabled():
    return os.getenv("QRFACILE_VCARD_PILOT", "0") == "1"


def collaborator_code(uid):
    """Private account pairing identifier, never included in the public profile."""
    key = (os.getenv("CSRF_SECRET") or os.getenv("SESSION_SECRET") or "").strip()
    if not key:
        raise HTTPException(503)
    return hmac.digest(key.encode(), f"cards-editor-v1:{uid}".encode(), "sha256").hex()[
        :16
    ]


def customers():
    return os.getenv("QRFACILE_VCARD_CUSTOMERS") == "1"


def roles():
    """Con l'apertura ai clienti i biglietti valgono per ogni attività, non solo per il vino."""
    return ("admin", "winery", "studio", "business") if customers() else ("admin",)


def colleague_roles():
    """Ruoli salvati nel database: il collaboratore vale come uno studio."""
    allowed = [role for role in roles() if role != "admin"]
    return allowed + ["collaborator"] if "studio" in allowed else allowed


def available(role):
    return enabled() and role in roles()


def guard():
    if not enabled():
        raise HTTPException(404)


def owner(request):
    guard()
    secret = (os.getenv("CSRF_SECRET") or os.getenv("SESSION_SECRET") or "").strip()
    if not secret or secret.endswith("-change-in-production"):
        raise HTTPException(503, "Configurazione amministrativa incompleta")
    from qrfacile_app.auth_core import require_any_role

    user = require_any_role(request, roles())
    uid = int(user["id"])
    if user["role"] != "admin" and not getattr(request.state, "_cards_verified", False):
        with db() as conn, conn.cursor() as cur:
            cur.execute("SELECT id FROM users WHERE id=%s AND email_verified=1", (uid,))
            if not cur.fetchone():
                raise HTTPException(
                    403, "Verifica la tua email per accedere ai biglietti."
                )
        request.state._cards_verified = True
    return uid


def db():
    from qrfacile_app.db import pg

    return pg()


def form_token(request):
    from qrfacile_app.csrf_core import csrf_input

    return csrf_input(request)


def card_row(slug, uid=None):
    if not re.fullmatch("[0-9a-f]{24}", slug):
        raise HTTPException(404)
    with db() as conn, conn.cursor() as cur:
        if uid is None:
            cur.execute(
                "SELECT slug,published FROM business_cards WHERE slug=%s AND published IS NOT NULL AND suspended_at IS NULL",
                (slug,),
            )
        else:
            if customers():
                cur.execute(
                    """SELECT b.*, u.email AS editor_email FROM business_cards b
                               LEFT JOIN users u ON u.id=b.editor_user_id
                               WHERE b.slug=%s AND (b.owner_user_id=%s OR
                               (b.editor_user_id=%s AND u.email_verified=1))""",
                    (slug, uid, uid),
                )
            else:
                cur.execute(
                    "SELECT * FROM business_cards WHERE slug=%s AND owner_user_id=%s",
                    (slug, uid),
                )
        row = cur.fetchone()
    if not row:
        raise HTTPException(404)
    return row


def public_url(request, slug):
    base = os.getenv(
        "QRFACILE_VCARD_BASE_URL", str(request.app.state.app_base_url)
    ).rstrip("/")
    if (
        os.getenv("APP_ENV", "production") == "production"
        and base != "https://qrfacile.it"
    ):
        raise HTTPException(503, "Configurare il dominio ufficiale")
    parsed = urlsplit(base)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.query
        or parsed.fragment
        or parsed.path
        or parsed.username
        or parsed.password
    ):
        raise HTTPException(503, "Configurare URL pubblico HTTPS stabile")
    return base + "/c/" + slug


@router.get("/app/business-cards", response_class=HTMLResponse)
def index(request: Request, msg: str = "", err: str = ""):
    uid = owner(request)
    with db() as conn, conn.cursor() as cur:
        sql = """SELECT slug,owner_user_id,draft->>'first_name' AS first_name,
                 draft->>'last_name' AS last_name, published IS NOT NULL AS live,suspended_at
                 FROM business_cards WHERE owner_user_id=%s"""
        args = [uid]
        if customers():
            sql += " OR editor_user_id=%s AND EXISTS (SELECT 1 FROM users WHERE id=%s AND email_verified=1)"
            args.extend((uid, uid))
        cur.execute(sql + " ORDER BY updated_at DESC", args)
        rows = cur.fetchall()
    body = "<header><h1>Biglietti da visita digitali</h1><p>Un QR per persona. Aggiorna i dati anche dopo la stampa.</p></header>"
    for role, text in (("status", msg), ("alert", err)):
        if text:
            body += f'<p class="card" role="{role}">{escape(text)}</p>'
    body += design_link("vcard")
    body += link("/app/start", "Centro moduli") + link(
        "/app/business-cards/new", "Nuovo biglietto", True
    )
    if not rows:
        body += '<p class="card">Non hai ancora biglietti. Premi «Nuovo biglietto» per creare il primo.</p>'
    if trial.enabled():
        body += trial.panel(request,uid)
    if customers():
        body += '<section class="card"><strong>Beta gratuita</strong><p>Nessun addebito e nessun consumo di crediti.</p>'
        if request.state._auth_user["role"] != "admin":
            body += f"<details><summary>Il mio codice collaboratore</summary><p>Per ricevere una bozza da modificare, comunica al titolare la tua email e questo codice.</p><code>{collaborator_code(uid)}</code></details>"
        body += "</section>"
    for r in rows:
        path = "/app/business-cards/" + r["slug"]
        status = (
            "Sospeso" if r["suspended_at"] else "Pubblicato" if r["live"] else "Bozza"
        )
        mine = r["owner_user_id"] == uid
        name = escape(r["first_name"] + " " + r["last_name"])
        body += f'<section class="card"><h2>{name}</h2><p>{status}</p>'
        body += link(path, "Gestisci" if mine else "Modifica bozza condivisa")
        if mine and r["live"] and not r["suspended_at"]:
            body += link(path + "/social", "SmartCard Social", True)
        if mine and customers():
            body += link(
                path + "/colleague", "Aggiungi collaboratore con lo stesso stile"
            )
        body += "</section>"
    return HTMLResponse(document("Biglietti da visita digitali", body), headers=PRIVATE)


@router.get("/app/business-cards/new", response_class=HTMLResponse)
def new(request: Request):
    owner(request)
    return editor(request, {}, None, 0, False)


COMPANY = (
    "company",
    "office_phone",
    "office_email",
    "address",
    "postal_code",
    "city",
    "region",
    "country",
    "vat",
    "website",
    "company_registration",
    "logo",
    "accent",
    "template",
)


@router.get("/app/business-cards/{slug}/colleague")
def colleague(request: Request, slug: str):
    uid = owner(request)
    row = card_row(slug, uid)
    if not customers() or row["owner_user_id"] != uid:
        raise HTTPException(403)
    data = {k: row["draft"][k] for k in COMPANY if k in row["draft"]}
    return editor(request, data, None, 0, False, source=slug)


@router.post("/app/business-cards/{slug}/delegate")
async def delegate(request: Request, slug: str):
    uid = owner(request)
    if not customers() or card_row(slug, uid)["owner_user_id"] != uid:
        raise HTTPException(403)
    if (
        not request.headers.get("content-length", "").isdigit()
        or int(request.headers["content-length"]) > 4096
    ):
        raise HTTPException(413)
    values = await request.form(max_fields=4, max_files=0)
    require_csrf(request, values.get("csrf_token") or "")
    email = str(values.get("editor_email", "")).strip()
    if not re.fullmatch(r"[0-9]{1,18}", str(values.get("revision", ""))):
        raise HTTPException(400)
    with db() as conn, conn.cursor() as cur:
        editor_id = None
        if email:
            cur.execute(
                """SELECT id FROM users WHERE lower(email)=lower(%s) AND email_verified=1
                           AND role=ANY(%s) AND id<>%s LIMIT 2""",
                (email, colleague_roles(), uid),
            )
            matches = cur.fetchall()
            supplied = str(values.get("editor_code", "")).strip().lower()
            if (
                len(matches) != 1
                or not re.fullmatch("[0-9a-f]{16}", supplied)
                or not secrets.compare_digest(
                    collaborator_code(matches[0]["id"]), supplied
                )
            ):
                raise HTTPException(422, "Verifica email e codice del collaboratore.")
            editor_id = matches[0]["id"]
        cur.execute(
            """UPDATE business_cards SET editor_user_id=%s,revision=revision+1,updated_at=now()
                       WHERE slug=%s AND owner_user_id=%s AND revision=%s""",
            (editor_id, slug, uid, int(values["revision"])),
        )
        if cur.rowcount != 1:
            # The same form sent twice (double click, slow network): the first one did the job.
            cur.execute(
                "SELECT revision,editor_user_id FROM business_cards WHERE slug=%s AND owner_user_id=%s",
                (slug, uid),
            )
            row = cur.fetchone()
            if (
                not row
                or row["revision"] != int(values["revision"]) + 1
                or row["editor_user_id"] != editor_id
            ):
                raise HTTPException(
                    409, "Il biglietto è stato modificato: ricarica la pagina"
                )
    return reopen(slug)


@router.get("/app/business-cards/{slug}", response_class=HTMLResponse)
def edit(request: Request, slug: str):
    uid = owner(request)
    row = card_row(slug, uid)
    return editor(
        request,
        row["draft"],
        slug,
        row["revision"],
        bool(row["published"]),
        suspended=bool(row["suspended_at"]),
        shared=row["owner_user_id"] != uid,
        assignee=row.get("editor_email"),
    )


def editor(
    request,
    data,
    slug,
    revision,
    published,
    error="",
    suspended=False,
    shared=False,
    assignee=None,
    source="",
):
    action = "/app/business-cards/" + (slug or "new")
    selected = data.get("template") or "classico"
    options = "".join(
        f'<option value="{k}" {"selected" if selected == k else ""}>{v}</option>'
        for k, v in TEMPLATES.items()
    )
    fields = [
        f'<label>Modello digitale e di stampa<select name="template">{options}</select></label>'
    ]
    if source:
        fields.append(
            f'<input type="hidden" name="source" value="{escape(source, quote=True)}">'
        )
    # La provincia sta con CAP e città; i campi e i loro nomi restano gli stessi.
    order = [key for key in FIELDS if key != "region"]
    order.insert(order.index("city") + 1, "region")
    for key in order:
        label, maximum = FIELDS[key]
        value = escape(str(data.get(key, "")), quote=True)
        if key == "accent":
            control = f'<input aria-label="{escape(label)}" type="color" style="height:48px" name="accent" value="{value or "#186154"}">'
        elif key in ("description", "description_en"):
            control = f'<textarea aria-label="{escape(label)}" name="{key}" maxlength="{maximum}" rows="5">{value}</textarea>'
        else:
            kind = (
                "url"
                if key.endswith("_url")
                or key in ("website", "shop", "linkedin", "social", "maps")
                else "email"
                if key.endswith("email")
                else "text"
            )
            control = f'<input aria-label="{escape(label)}" name="{key}" type="{kind}" maxlength="{maximum}" value="{value}" {"required" if key in ("first_name", "last_name") else ""}>'
        fields.append(f"<label>{escape(label)}{control}</label>")
    body = (
        "<style>a.action,button{margin:6px 10px 6px 0}header+a.action{margin-top:14px}</style>"
        "<header><h1>Biglietto digitale</h1><p>Solo i dati pubblicati sono visibili tramite il QR.</p></header>"
        + link("/app/business-cards", "Tutti i biglietti")
    )
    if shared:
        body += "<p>Hai accesso alla bozza. Il titolare controlla e pubblica le modifiche.</p>"
    elif slug and customers():
        body += f'''<form class="card" method="post" action="{action}/delegate">{form_token(request)}
        <input type="hidden" name="revision" value="{revision}">
        <label>Collaboratore con accesso alla bozza<input type="email" name="editor_email" value="{escape(assignee or "", quote=True)}"></label>
        <label style="margin-top:12px">Codice collaboratore<input name="editor_code" maxlength="16" autocomplete="off"></label>
        <p>Chiedi al collaboratore il codice nella sezione “Il mio codice collaboratore” dei suoi biglietti.</p>
        <p>Inserisci l’email di un account QRFacile verificato. Potrà leggere e modificare solo questa bozza. Svuota il campo email per revocare l’accesso.</p>
        <button>Salva accesso</button></form>'''
    if error:
        body += f'<p role="alert">{escape(error)}</p>'
    for key, label in MEDIA.items():
        fields.append(
            f'<label>{label}<input type="file" name="{key}" accept="image/png,image/jpeg,image/webp"></label>'
        )
        if data.get(key):
            fields.append(
                f'<label><input type="checkbox" name="remove_{key}" value="1">Rimuovi {label.lower()}</label>'
            )
    operation = "" if slug else f'<input type="hidden" name="operation" value="{secrets.token_hex(16)}">'
    body += (
        f'<form class="card" method="post" enctype="multipart/form-data" action="{action}">{form_token(request)}<input type="hidden" name="revision" value="{revision}">{operation}<div class="grid">'
        + "".join(fields)
        + '</div><p>Pubblica soltanto dati professionali autorizzati.</p><button name="intent" value="draft">Salva bozza</button>'
    )
    if not shared:
        body += '<button class="primary" name="intent" value="publish">Salva e pubblica</button>'
    if published and not shared:
        if suspended:
            body += '<button name="intent" value="resume" formnovalidate>Riattiva ultima pubblicazione</button>'
        else:
            body += '<button name="intent" value="unpublish" formnovalidate>Sospendi</button>'
    body += "</form>"
    if slug:
        body += link(f"/app/business-cards/{slug}/preview", "Anteprima bozza")
        if published and not shared:
            if not suspended:
                body += resume_link("vcard")
                body += link(action + "/social", "SmartCard Social", True)
                body += link(f"/c/{slug}", "Apri pubblicazione")
                body += "<p>PDF della versione pubblicata · 85 × 55 mm con 3 mm di abbondanza. Controlla i dati prima della stampa.</p>"
                body += link(action + "/stampa.pdf?preview=1", "Anteprima PDF") + link(
                    action + "/stampa.pdf", "Scarica PDF tipografia", True
                )
            for kind in ("svg", "png"):
                body += link(
                    f"/app/business-cards/{slug}/qr.{kind}",
                    f"Scarica QR {kind.upper()}",
                )
        body += f'<iframe class="device" title="Anteprima smartphone della bozza" src="/app/business-cards/{slug}/preview" loading="lazy"></iframe>'
    return HTMLResponse(
        document("Modifica biglietto", body),
        headers=PRIVATE,
        status_code=422 if error else 200,
    )


def already_saved(row, rev, intent, data=None):
    """The same form sent twice (double click, slow network): the first one did the job."""
    if not row or row["revision"] != rev + 1:
        return False
    if intent in ("unpublish", "resume"):
        return bool(row["published"]) and bool(row["suspended_at"]) == (intent == "unpublish")
    return row["draft"] == data and (
        intent == "draft" or (row["published"] == data and not row["suspended_at"])
    )


def reopen(slug, task=None):
    return RedirectResponse("/app/business-cards/" + slug, status_code=303, background=task)


@router.post("/app/business-cards/{slug}")
async def save(request: Request, slug: str):
    uid = owner(request)
    old = card_row(slug, uid) if slug != "new" else None
    content_length = request.headers.get("content-length", "")
    if not content_length.isdecimal() or int(content_length) > 5 * MAX_IMAGE + 65_536:
        raise HTTPException(413, "Dimensione del modulo non valida")
    values = await request.form(
        max_fields=55, max_files=len(MEDIA), max_part_size=20_000
    )
    require_csrf(request, values.get("csrf_token") or "")
    intent = values.get("intent")
    shared = bool(old and old["owner_user_id"] != uid)
    if shared and intent != "draft":
        raise HTTPException(403)
    if intent not in ("draft", "publish", "unpublish", "resume") or (
        not old and intent not in ("draft", "publish")
    ):
        raise HTTPException(400)
    if not re.fullmatch(r"[0-9]{1,18}", str(values.get("revision", "0"))):
        raise HTTPException(400)
    rev = int(values.get("revision", "0"))
    d = None
    if intent in ("draft", "publish"):
        try:
            d = clean_profile(values)
            previous = old["draft"] if old else {}
            if not old and values.get("source"):
                source = card_row(str(values["source"]), uid)
                if not customers() or source["owner_user_id"] != uid:
                    raise HTTPException(403)
                previous = {"logo": source["draft"].get("logo")}
            for key in MEDIA:
                upload = values.get(key)
                if isinstance(upload, UploadFile) and upload.filename:
                    raw = await upload.read(MAX_IMAGE + 1)
                    d[key] = await in_image_thread(image_data, raw)
                elif previous.get(key) and values.get("remove_" + key) != "1":
                    d[key] = previous[key]
        except ValueError as exc:
            return editor(
                request,
                {key: values.get(key, "") for key in (*FIELDS, "template")},
                None if old is None else slug,
                rev,
                bool(old and old["published"]),
                str(exc),
                bool(old and old["suspended_at"]),
                shared,
                old.get("editor_email") if old else None,
                str(values.get("source", "")) if not old else "",
            )
    if intent in ("draft","publish","resume"):
        from starlette.concurrency import run_in_threadpool
        from .shield.urls import profile
        await run_in_threadpool(profile,old["owner_user_id"] if old else uid,uid,
                                old["published"] if intent=="resume" else d,"CARD")
    with db() as conn, conn.cursor() as cur:
        if slug == "new":
            slug = secrets.token_hex(12)
            # The address comes from the opened form: sending it twice finds the card already there.
            operation = str(values.get("operation", ""))
            if re.fullmatch("[a-f0-9]{32}", operation):
                sent = hashlib.sha256(f"business-card:{uid}:{operation}".encode()).hexdigest()[:24]
                cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (sent,))
                cur.execute("SELECT * FROM business_cards WHERE slug=%s AND owner_user_id=%s", (sent, uid))
                previous_card = cur.fetchone()
                if already_saved(previous_card, 0, intent, d):
                    return reopen(sent)
                slug = slug if previous_card else sent
            if intent=="publish":
                from qrfacile_app.module_plans import allocate
                allocate(conn, uid, "vcard", slug)
            cur.execute(
                "INSERT INTO business_cards (slug,owner_user_id,draft,published,published_at) VALUES (%s,%s,%s::jsonb,%s::jsonb,CASE WHEN %s THEN now() END)",
                (
                    slug,
                    uid,
                    json.dumps(d),
                    json.dumps(d) if intent == "publish" else None,
                    intent == "publish",
                ),
            )
        elif shared:
            cur.execute(
                """UPDATE business_cards SET draft=%s::jsonb,revision=revision+1,updated_at=now()
                           WHERE slug=%s AND editor_user_id=%s AND owner_user_id=%s AND revision=%s
                           AND EXISTS (SELECT 1 FROM users WHERE id=%s AND email_verified=1)""",
                (json.dumps(d), slug, uid, old["owner_user_id"], rev, uid),
            )
        elif intent in ("unpublish", "resume"):
            cur.execute(
                """UPDATE business_cards
                           SET suspended_at=CASE WHEN %s THEN now() END, revision=revision+1, updated_at=now()
                           WHERE slug=%s AND owner_user_id=%s AND revision=%s AND published IS NOT NULL""",
                (intent == "unpublish", slug, uid, rev),
            )
        elif intent == "publish":
            if not old.get("published"):
                from qrfacile_app.module_plans import allocate
                allocate(conn, uid, "vcard", slug)
            cur.execute(
                "UPDATE business_cards SET draft=%s::jsonb,published=%s::jsonb,published_at=now(),suspended_at=NULL,revision=revision+1,updated_at=now() WHERE slug=%s AND owner_user_id=%s AND revision=%s",
                (json.dumps(d), json.dumps(d), slug, uid, rev),
            )
        else:
            cur.execute(
                "UPDATE business_cards SET draft=%s::jsonb,revision=revision+1,updated_at=now() WHERE slug=%s AND owner_user_id=%s AND revision=%s",
                (json.dumps(d), slug, uid, rev),
            )
        if cur.rowcount != 1:
            cur.execute(
                "SELECT * FROM business_cards WHERE slug=%s AND (owner_user_id=%s OR editor_user_id=%s)",
                (slug, uid, uid),
            )
            if already_saved(cur.fetchone(), rev, intent, d):
                return reopen(slug)
            raise HTTPException(
                409, "Il biglietto è stato modificato: ricarica la pagina"
            )
    task = None
    if intent in ("publish", "resume"):
        snapshot = d if intent == "publish" else old["published"]
        url = _social_origin(request, slug)
        if url:
            task = BackgroundTask(social.warm, snapshot, url)
    return reopen(slug, task)


@router.get("/app/business-cards/{slug}/preview")
def preview(request: Request, slug: str, lang: str = "it"):
    row = card_row(slug, owner(request))
    path = f"/app/business-cards/{slug}/preview"
    headers = {
        **PRIVATE,
        "Content-Security-Policy": "default-src 'none'; img-src data:; style-src 'unsafe-inline'; frame-ancestors 'self'",
    }
    return HTMLResponse(
        render_profile(row["draft"], path + ".vcf", lang=lang, page_url=path)
        .replace("</head>", PREVIEW_ICON + "</head>", 1),
        headers=headers,
    )


@router.get("/app/business-cards/{slug}/preview.vcf")
def preview_vcf(request: Request, slug: str):
    return card_vcf(card_row(slug, owner(request))["draft"])


@router.get("/app/business-cards/{slug}/qr.{kind}")
def qr_export(request: Request, slug: str, kind: str):
    uid = owner(request)
    row = card_row(slug, uid)
    if (
        row["owner_user_id"] != uid
        or not row["published"]
        or kind not in ("svg", "png")
    ):
        raise HTTPException(404)
    import segno

    stream = io.BytesIO()
    segno.make(public_url(request, slug), error="m", micro=False).save(
        stream,
        kind=kind,
        scale=4 if kind == "svg" else 32,
        border=4,
        dark="#000000",
        light="#ffffff",
    )
    mime = "image/svg+xml" if kind == "svg" else "image/png"
    return Response(
        stream.getvalue(),
        media_type=mime,
        headers={
            **PRIVATE,
            "Content-Disposition": f"attachment; filename=business-card-qr.{kind}",
        },
    )


@router.get("/c/{slug}", response_class=HTMLResponse)
def public_card(slug: str, lang: str = "it", request: Request = None):
    guard()
    row = card_row(slug)
    path = f"/c/{slug}"
    from qrfacile_app.ai_bindings import decorate
    return decorate(HTMLResponse(
        render_profile(
            row["published"],
            path + "/contact.vcf",
            lang=lang,
            page_url=path,
            share=True,
        ).replace("</head>", _social_metadata(request, row["published"], slug) + "</head>", 1),
        headers=PRIVATE,
    ),"vcard",slug)


def card_vcf(data):
    return Response(
        vcard(data),
        media_type="text/vcard; charset=utf-8",
        headers={**PRIVATE, "Content-Disposition": "attachment; filename=contact.vcf"},
    )


@router.get("/c/{slug}/contact.vcf")
def public_vcf(slug: str):
    guard()
    return card_vcf(card_row(slug)["published"])


@router.get("/app/business-cards/{slug}/stampa.pdf")
def print_card(request: Request, slug: str, preview: bool = False):
    from .business_card_press import press_pdf

    uid = owner(request)
    row = card_row(slug, uid)
    if row["owner_user_id"] != uid or not row["published"] or row["suspended_at"]:
        raise HTTPException(404)
    try:
        pdf = press_pdf(row["published"], public_url(request, slug))
    except ValueError as exc:
        return HTMLResponse(
            document(
                "Verifica stampa",
                '<p role="alert">'
                + escape(str(exc))
                + "</p>"
                + link("/app/business-cards/" + slug, "Modifica biglietto"),
            ),
            status_code=422,
            headers=PRIVATE,
        )
    disposition = "inline" if preview else "attachment"
    return Response(
        pdf,
        media_type="application/pdf",
        headers={
            **PRIVATE,
            "Content-Disposition": disposition + "; filename=QRFacile-" + slug + ".pdf",
        },
    )


def _social_origin(request, slug):
    # A missing optional export configuration must never break a printed QR.
    if request is None:
        return None
    try:
        return public_url(request, slug)
    except HTTPException:
        return None


def _social_metadata(request, data, slug):
    url = _social_origin(request, slug)
    return social.og(data, url) if url else ""


router.include_router(social_router)
