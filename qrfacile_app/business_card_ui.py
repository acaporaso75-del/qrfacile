"""Admin-only opt-in pilot; public pages use a published snapshot."""
import io
import os
import secrets
from html import escape
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from qrfacile_app.business_card import FIELDS, clean_profile, document, link, render_profile, vcard

router = APIRouter()
PRIVATE = {"Cache-Control":"no-store", "X-Robots-Tag":"noindex, nofollow"}

def enabled():
    return os.getenv("QRFACILE_VCARD_PILOT", "0") == "1"

def guard():
    if not enabled():
        raise HTTPException(404)

def owner(request):
    guard()
    from qrfacile_app.auth_core import require_any_role
    return int(require_any_role(request, ("admin",))["id"])

def db():
    from qrfacile_app.db import pg
    return pg()

def form_token(request):
    from qrfacile_app.csrf_core import csrf_input
    return csrf_input(request)

def check_token(request, values):
    from qrfacile_app.csrf_core import require_csrf
    require_csrf(request, values.get("csrf_token") or "")

def card_row(slug, uid=None):
    if not __import__("re").fullmatch("[0-9a-f]{24}", slug):
        raise HTTPException(404)
    with db() as conn, conn.cursor() as cur:
        if uid is None:
            cur.execute("SELECT slug,published FROM business_cards WHERE slug=%s AND published IS NOT NULL", (slug,))
        else:
            cur.execute("SELECT * FROM business_cards WHERE slug=%s AND owner_user_id=%s", (slug,uid))
        row = cur.fetchone()
    if not row:
        raise HTTPException(404)
    return row

def public_url(request, slug):
    base = str(request.app.state.app_base_url).rstrip("/")
    parsed = urlsplit(base)
    if parsed.scheme != "https" or not parsed.hostname or parsed.query or parsed.fragment or parsed.path or parsed.username or parsed.password:
        raise HTTPException(503,"Configurare URL pubblico HTTPS stabile")
    return base+"/c/"+slug

@router.get("/app/business-cards", response_class=HTMLResponse)
def index(request: Request):
    uid = owner(request)
    with db() as conn, conn.cursor() as cur:
        cur.execute("SELECT slug,draft,published FROM business_cards WHERE owner_user_id=%s ORDER BY updated_at DESC",(uid,))
        rows = cur.fetchall()
    cards = ''.join(f'<section class="card"><h2>{escape(r["draft"]["first_name"]+" "+r["draft"]["last_name"])}</h2><p>{"Pubblicato" if r["published"] else "Bozza"}</p>{link("/app/business-cards/"+r["slug"],"Modifica")}</section>' for r in rows)
    return HTMLResponse(document("Biglietti digitali",'<header><h1>Biglietti digitali</h1><p>Pilota amministratore · Nessun addebito</p></header>'+link("/app/start","Centro moduli")+link("/app/business-cards/new","Nuovo biglietto",True)+cards),headers=PRIVATE)

@router.get("/app/business-cards/new", response_class=HTMLResponse)
def new(request: Request):
    owner(request)
    return editor(request,{},None,0,False)

@router.get("/app/business-cards/{slug}", response_class=HTMLResponse)
def edit(request: Request,slug: str):
    row=card_row(slug,owner(request))
    return editor(request,row["draft"],slug,row["revision"],bool(row["published"]))

def editor(request, data, slug, revision, published, error=""):
    action = "/app/business-cards/"+(slug or "new")
    fields=[]
    for key,(label,maximum) in FIELDS.items():
        value = escape(str(data.get(key,"")),quote=True)
        if key == "description":
            control=f'<textarea name="{key}" maxlength="{maximum}" rows="5">{value}</textarea>'
        else:
            kind="url" if key.endswith("_url") or key in ("website","shop","linkedin","social","maps") else "email" if key.endswith("email") else "text"
            control=f'<input name="{key}" type="{kind}" maxlength="{maximum}" value="{value}" {"required" if key in ("first_name","last_name") else ""}>'
        fields.append(f'<label>{escape(label)}{control}</label>')
    body='<header><h1>Biglietto digitale</h1><p>Solo i dati pubblicati sono visibili tramite il QR.</p></header>'+link("/app/business-cards","Tutti i biglietti")
    if error: body+=f'<p role="alert">{escape(error)}</p>'
    body+=f'<form class="card" method="post" action="{action}">{form_token(request)}<input type="hidden" name="revision" value="{revision}"><div class="grid">'+''.join(fields)+'</div><p>Pubblica soltanto dati professionali autorizzati.</p><button name="intent" value="draft">Salva bozza</button><button class="primary" name="intent" value="publish">Salva e pubblica</button>'
    if published: body+='<button name="intent" value="unpublish" formnovalidate>Ritira pubblicazione</button>'
    body+='</form>'
    if slug:
        body+=link(f"/app/business-cards/{slug}/preview","Anteprima bozza")
        if published:
            body+=link(f"/c/{slug}","Apri pubblicazione")+link(f"/app/business-cards/{slug}/qr.svg","Scarica QR vettoriale")
    return HTMLResponse(document("Modifica biglietto",body),headers=PRIVATE,status_code=422 if error else 200)

@router.post("/app/business-cards/{slug}")
async def save(request: Request,slug: str):
    uid=owner(request)
    if slug!="new": card_row(slug,uid)
    values=await request.form(max_fields=45,max_files=0)
    check_token(request,values)
    intent=values.get("intent")
    if intent not in ("draft","publish","unpublish") or (slug=="new" and intent=="unpublish"):
        raise HTTPException(400)
    try: rev=int(values.get("revision","0"))
    except ValueError: raise HTTPException(400) from None
    if intent!="unpublish":
        try: d=clean_profile(values)
        except ValueError as exc:
            old=card_row(slug,uid) if slug!="new" else None
            return editor(request,values,None if slug=="new" else slug,rev,bool(old and old["published"]),str(exc))
    import json
    with db() as conn, conn.cursor() as cur:
        if slug=="new":
            slug=secrets.token_hex(12)
            cur.execute("INSERT INTO business_cards (slug,owner_user_id,draft,published,published_at) VALUES (%s,%s,%s::jsonb,%s::jsonb,CASE WHEN %s THEN now() END)",(slug,uid,json.dumps(d),json.dumps(d) if intent=="publish" else None,intent=="publish"))
        elif intent=="unpublish":
            cur.execute("UPDATE business_cards SET published=NULL,published_at=NULL,revision=revision+1,updated_at=now() WHERE slug=%s AND owner_user_id=%s AND revision=%s",(slug,uid,rev))
        elif intent=="publish":
            cur.execute("UPDATE business_cards SET draft=%s::jsonb,published=%s::jsonb,published_at=now(),revision=revision+1,updated_at=now() WHERE slug=%s AND owner_user_id=%s AND revision=%s",(json.dumps(d),json.dumps(d),slug,uid,rev))
        else:
            cur.execute("UPDATE business_cards SET draft=%s::jsonb,revision=revision+1,updated_at=now() WHERE slug=%s AND owner_user_id=%s AND revision=%s",(json.dumps(d),slug,uid,rev))
        if cur.rowcount != 1: raise HTTPException(409,"Il biglietto è stato modificato: ricarica la pagina")
    return RedirectResponse("/app/business-cards/"+slug,status_code=303)

@router.get("/app/business-cards/{slug}/preview")
def preview(request: Request,slug: str):
    row=card_row(slug,owner(request))
    return HTMLResponse(render_profile(row["draft"],f"/app/business-cards/{slug}/preview.vcf"),headers=PRIVATE)

@router.get("/app/business-cards/{slug}/preview.vcf")
def preview_vcf(request: Request,slug: str):
    return card_vcf(card_row(slug,owner(request))["draft"])

@router.get("/app/business-cards/{slug}/qr.svg")
def qr_export(request: Request,slug: str):
    row=card_row(slug,owner(request))
    if not row["published"]: raise HTTPException(404)
    import segno
    stream=io.BytesIO()
    segno.make(public_url(request,slug),error="m",micro=False).save(stream,kind="svg",scale=4,border=4,dark="#000000",light="#ffffff")
    return Response(stream.getvalue(),media_type="image/svg+xml",headers={**PRIVATE,"Content-Disposition":"attachment; filename=business-card-qr.svg"})

@router.get("/c/{slug}",response_class=HTMLResponse)
def public_card(slug: str):
    guard()
    row=card_row(slug)
    return HTMLResponse(render_profile(row["published"],f"/c/{slug}/contact.vcf"),headers=PRIVATE)

def card_vcf(data):
    return Response(vcard(data),media_type="text/vcard; charset=utf-8",headers={**PRIVATE,"Content-Disposition":"attachment; filename=contact.vcf"})

@router.get("/c/{slug}/contact.vcf")
def public_vcf(slug: str):
    guard()
    return card_vcf(card_row(slug)["published"])
