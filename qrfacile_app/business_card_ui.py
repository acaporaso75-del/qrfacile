"""Admin-only opt-in pilot; public pages use a published snapshot."""
import io
import os
import secrets
import re
import json
from html import escape
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request
from starlette.datastructures import UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from qrfacile_app.csrf_core import require_csrf

from qrfacile_app.business_card import FIELDS, MAX_IMAGE, MEDIA, clean_profile, document, image_data, link, render_profile, vcard

router = APIRouter()
PRIVATE = {"Cache-Control":"no-store", "X-Robots-Tag":"noindex, nofollow"}

def enabled():
    return os.getenv("QRFACILE_VCARD_PILOT", "0") == "1"

def guard():
    if not enabled():
        raise HTTPException(404)

def owner(request):
    guard()
    if not (os.getenv("CSRF_SECRET") or os.getenv("SESSION_SECRET") or "").strip():
        raise HTTPException(503, "Configurazione amministrativa incompleta")
    from qrfacile_app.auth_core import require_any_role
    return int(require_any_role(request, ("admin",))["id"])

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
            cur.execute("SELECT slug,published FROM business_cards WHERE slug=%s AND published IS NOT NULL AND suspended_at IS NULL", (slug,))
        else:
            cur.execute("SELECT * FROM business_cards WHERE slug=%s AND owner_user_id=%s", (slug,uid))
        row = cur.fetchone()
    if not row:
        raise HTTPException(404)
    return row

def public_url(request, slug):
    base = os.getenv("QRFACILE_VCARD_BASE_URL", str(request.app.state.app_base_url)).rstrip("/")
    if os.getenv("APP_ENV", "production") == "production" and base != "https://qrfacile.it":
        raise HTTPException(503, "Configurare il dominio ufficiale")
    parsed = urlsplit(base)
    if parsed.scheme != "https" or not parsed.hostname or parsed.query or parsed.fragment or parsed.path or parsed.username or parsed.password:
        raise HTTPException(503,"Configurare URL pubblico HTTPS stabile")
    return base+"/c/"+slug

@router.get("/app/business-cards", response_class=HTMLResponse)
def index(request: Request):
    uid = owner(request)
    with db() as conn, conn.cursor() as cur:
        cur.execute("SELECT slug,draft,published,suspended_at FROM business_cards WHERE owner_user_id=%s ORDER BY updated_at DESC",(uid,))
        rows = cur.fetchall()
    cards = ''.join(f'<section class="card"><h2>{escape(r["draft"]["first_name"]+" "+r["draft"]["last_name"])}</h2><p>{"Sospeso" if r["suspended_at"] else "Pubblicato" if r["published"] else "Bozza"}</p>{link("/app/business-cards/"+r["slug"],"Modifica")}</section>' for r in rows)
    return HTMLResponse(document("Biglietti da visita digitali",'<header><h1>Biglietti da visita digitali</h1><p>Pilota amministratore · Nessun addebito</p></header>'+link("/app/start","Centro moduli")+link("/app/business-cards/new","Nuovo biglietto",True)+cards),headers=PRIVATE)

@router.get("/app/business-cards/new", response_class=HTMLResponse)
def new(request: Request):
    owner(request)
    return editor(request,{},None,0,False)

@router.get("/app/business-cards/{slug}", response_class=HTMLResponse)
def edit(request: Request,slug: str):
    row=card_row(slug,owner(request))
    return editor(request,row["draft"],slug,row["revision"],bool(row["published"]), suspended=bool(row["suspended_at"]))

def editor(request, data, slug, revision, published, error="", suspended=False):
    action = "/app/business-cards/"+(slug or "new")
    fields=[]
    for key,(label,maximum) in FIELDS.items():
        value = escape(str(data.get(key,"")),quote=True)
        if key in ("description", "description_en"):
            control=f'<textarea name="{key}" maxlength="{maximum}" rows="5">{value}</textarea>'
        else:
            kind="url" if key.endswith("_url") or key in ("website","shop","linkedin","social","maps") else "email" if key.endswith("email") else "text"
            control=f'<input name="{key}" type="{kind}" maxlength="{maximum}" value="{value}" {"required" if key in ("first_name","last_name") else ""}>'
        fields.append(f'<label>{escape(label)}{control}</label>')
    body='<header><h1>Biglietto digitale</h1><p>Solo i dati pubblicati sono visibili tramite il QR.</p></header>'+link("/app/business-cards","Tutti i biglietti")
    if error: body+=f'<p role="alert">{escape(error)}</p>'
    for key, label in MEDIA.items():
        fields.append(f'<label>{label}<input type="file" name="{key}" accept="image/png,image/jpeg,image/webp"></label>')
        if data.get(key):
            fields.append(f'<label><input type="checkbox" name="remove_{key}" value="1">Rimuovi {label.lower()}</label>')
    body+=f'<form class="card" method="post" enctype="multipart/form-data" action="{action}">{form_token(request)}<input type="hidden" name="revision" value="{revision}"><div class="grid">'+''.join(fields)+'</div><p>Pubblica soltanto dati professionali autorizzati.</p><button name="intent" value="draft">Salva bozza</button><button class="primary" name="intent" value="publish">Salva e pubblica</button>'
    if published:
        if suspended:
            body += '<button name="intent" value="resume" formnovalidate>Riattiva ultima pubblicazione</button>'
        else:
            body += '<button name="intent" value="unpublish" formnovalidate>Sospendi</button>'
    body+='</form>'
    if slug:
        body+=link(f"/app/business-cards/{slug}/preview","Anteprima bozza")
        if published:
            if not suspended:
                body += link(f"/c/{slug}", "Apri pubblicazione")
            for kind in ("svg", "png"):
                body += link(f"/app/business-cards/{slug}/qr.{kind}", f"Scarica QR {kind.upper()}")
        body += f'<iframe class="device" title="Anteprima smartphone della bozza" src="/app/business-cards/{slug}/preview" loading="lazy"></iframe>'
    return HTMLResponse(document("Modifica biglietto",body),headers=PRIVATE,status_code=422 if error else 200)

@router.post("/app/business-cards/{slug}")
async def save(request: Request,slug: str):
    uid=owner(request)
    old = card_row(slug, uid) if slug != "new" else None
    content_length = request.headers.get("content-length", "")
    if not content_length.isdecimal() or int(content_length) > 5 * MAX_IMAGE + 65_536:
        raise HTTPException(413, "Dimensione del modulo non valida")
    values = await request.form(max_fields=55, max_files=len(MEDIA), max_part_size=20_000)
    require_csrf(request, values.get("csrf_token") or "")
    intent=values.get("intent")
    if intent not in ("draft", "publish", "unpublish", "resume") or (not old and intent not in ("draft", "publish")):
        raise HTTPException(400)
    try: rev=int(values.get("revision","0"))
    except ValueError: raise HTTPException(400) from None
    if intent in ("draft", "publish"):
        try:
            d = clean_profile(values)
            previous = old["draft"] if old else {}
            for key in MEDIA:
                upload = values.get(key)
                if isinstance(upload, UploadFile) and upload.filename:
                    d[key] = image_data(await upload.read(MAX_IMAGE + 1))
                elif previous.get(key) and values.get("remove_" + key) != "1":
                    d[key] = previous[key]
        except ValueError as exc:
            return editor(request, {key: values.get(key, "") for key in FIELDS}, None if old is None else slug, rev,
                          bool(old and old["published"]), str(exc), bool(old and old["suspended_at"]))
    with db() as conn, conn.cursor() as cur:
        if slug=="new":
            slug=secrets.token_hex(12)
            cur.execute("INSERT INTO business_cards (slug,owner_user_id,draft,published,published_at) VALUES (%s,%s,%s::jsonb,%s::jsonb,CASE WHEN %s THEN now() END)",(slug,uid,json.dumps(d),json.dumps(d) if intent=="publish" else None,intent=="publish"))
        elif intent in ("unpublish", "resume"):
            cur.execute("""UPDATE business_cards
                           SET suspended_at=CASE WHEN %s THEN now() END, revision=revision+1, updated_at=now()
                           WHERE slug=%s AND owner_user_id=%s AND revision=%s AND published IS NOT NULL""",
                        (intent == "unpublish", slug, uid, rev))
        elif intent=="publish":
            cur.execute("UPDATE business_cards SET draft=%s::jsonb,published=%s::jsonb,published_at=now(),suspended_at=NULL,revision=revision+1,updated_at=now() WHERE slug=%s AND owner_user_id=%s AND revision=%s",(json.dumps(d),json.dumps(d),slug,uid,rev))
        else:
            cur.execute("UPDATE business_cards SET draft=%s::jsonb,revision=revision+1,updated_at=now() WHERE slug=%s AND owner_user_id=%s AND revision=%s",(json.dumps(d),slug,uid,rev))
        if cur.rowcount != 1: raise HTTPException(409,"Il biglietto è stato modificato: ricarica la pagina")
    return RedirectResponse("/app/business-cards/"+slug,status_code=303)

@router.get("/app/business-cards/{slug}/preview")
def preview(request: Request,slug: str,lang: str = "it"):
    row=card_row(slug,owner(request))
    path = f"/app/business-cards/{slug}/preview"
    headers = {**PRIVATE, "Content-Security-Policy":
               "default-src 'none'; img-src data:; style-src 'unsafe-inline'; frame-ancestors 'self'"}
    return HTMLResponse(render_profile(row["draft"], path + ".vcf", lang=lang, page_url=path), headers=headers)

@router.get("/app/business-cards/{slug}/preview.vcf")
def preview_vcf(request: Request,slug: str):
    return card_vcf(card_row(slug,owner(request))["draft"])

@router.get("/app/business-cards/{slug}/qr.{kind}")
def qr_export(request: Request, slug: str, kind: str):
    row = card_row(slug, owner(request))
    if not row["published"] or kind not in ("svg", "png"):
        raise HTTPException(404)
    import segno
    stream = io.BytesIO()
    segno.make(public_url(request, slug), error="m", micro=False).save(
        stream, kind=kind, scale=4 if kind == "svg" else 32, border=4, dark="#000000", light="#ffffff",
    )
    mime = "image/svg+xml" if kind == "svg" else "image/png"
    return Response(stream.getvalue(), media_type=mime,
                    headers={**PRIVATE, "Content-Disposition": f"attachment; filename=business-card-qr.{kind}"})


@router.get("/c/{slug}",response_class=HTMLResponse)
def public_card(slug: str,lang: str = "it"):
    guard()
    row=card_row(slug)
    path = f"/c/{slug}"
    return HTMLResponse(render_profile(row["published"], path + "/contact.vcf", lang=lang,
                                       page_url=path, share=True), headers=PRIVATE)

def card_vcf(data):
    return Response(vcard(data),media_type="text/vcard; charset=utf-8",headers={**PRIVATE,"Content-Disposition":"attachment; filename=contact.vcf"})

@router.get("/c/{slug}/contact.vcf")
def public_vcf(slug: str):
    guard()
    return card_vcf(card_row(slug)["published"])
