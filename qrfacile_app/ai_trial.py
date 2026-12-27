"""Private trials: only the authenticated owner can resolve a staging QR."""

import hashlib
import os
import re
import secrets
from html import escape as h
from io import BytesIO
from typing import Annotated
from urllib.parse import urlsplit

import segno
from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from .ai_studio import (
    CSS,
    FIELDS,
    LABELS,
    LIMITS,
    PRIVATE,
    ROOT,
    SAMPLES,
    hidden,
    lock,
    owner,
    pg,
    phone,
    prepare,
    require_csrf,
    save,
    state,
    studio_image,
)

router = APIRouter()
from .ai_bindings import bind, available, controls
from .module_plans import production
router.add_api_route(ROOT + "/{key}/grafica",bind,methods=["POST"])
from .module_plans import private_origin
KINDS = {
    "site": "Sito HTTPS",
    "pdf": "PDF online",
    "quote": "Preventivo HTTPS",
    "map": "Mappa HTTPS",
    "mail": "Email",
    "call": "Telefono",
    "wa": "WhatsApp",
}
ALLOWED = {
    "link": tuple(KINDS),
    "marketing": ("site", "quote", "wa", "mail", "pdf", "call"),
    "vcard": ("call", "mail", "wa", "site"),
    "menu": ("pdf", "site", "call", "wa"),
    "events": ("map", "site", "pdf", "mail"),
    "wine": (),
    "warehouse": (),
    "quiz": (),
}
HEADERS = {
    **PRIVATE,
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
}


def destination(key, kind, value):
    raw = value.strip()
    if kind not in ALLOWED[key] or len(raw) > 500:
        raise ValueError
    if kind in ("wa", "call"):
        n = raw.replace(" ", "")
        if not re.fullmatch(r"\+[1-9][0-9]{6,14}", n):
            raise ValueError
        return "tel:" + n if kind == "call" else "https://wa.me/" + n[1:]
    if kind == "mail":
        if not re.fullmatch(r"[a-zA-Z0-9._+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}", raw):
            raise ValueError
        return "mailto:" + raw
    u = urlsplit(raw)
    if (
        u.scheme != "https"
        or not u.hostname
        or not re.fullmatch(r"(?:[a-z0-9-]+\.)+[a-z]{2,}", u.hostname)
        or u.username is not None
        or u.port not in (443, None)
        or re.search(r"[\s\\\x00-\x1f\x7f]", raw)
    ):
        raise ValueError
    return raw


def trial(conn, uid, key, d):
    if not d.get("project"):
        return None
    return conn.execute(
        "SELECT slug,active,design_id FROM ai_studio_trials WHERE owner_id=%s AND module=%s AND project=%s",
        (uid, key, d["project"]),
    ).fetchone()


def shell(key, title, body):
    return HTMLResponse(
        f"""<!doctype html><html lang="it"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>{h(title)}</title>
<style>{CSS}main{{max-width:570px;overflow-wrap:anywhere}}.panel form>*{{margin:14px 0}}.cta{{text-decoration:none}}.code{{display:block;width:min(100%,320px);margin:auto}}.btn,button{{display:inline-block;text-align:center}}input[type=file]{{max-width:100%}}.primary{{width:100%}}</style>
<main><header><a href="{ROOT}/{key}">← {SAMPLES[key][0]}</a><strong>{"Grafica della pagina" if production() else "Prova privata · 0 €"}</strong></header>
<h1>{h(title)}</h1>{body}</main></html>""",
        headers=HEADERS,
    )


def display(key, current):
    return phone(
        key,
        current["prompt"],
        current["proposals"][current["selected"]],
        current["selected"],
    )


def path(key):
    return ROOT + "/" + key + "/prova"


def load(conn, uid, key):
    head, cur = state(conn, uid, key)
    if not cur or cur["action"] == "cancel":
        raise HTTPException(404)
    return head, cur


def defaults(d, i):
    if d.get("actions"):
        return d["actions"][0]
    if d.get("topic") == "solar" and d["company"].lower().startswith("enolab"):
        return (
            "site",
            (
                "Scopri il fotovoltaico",
                "Parliamo del progetto",
                "Approfondisci l’accumulo",
            )[i],
            "https://www.enolab.it/"
            + ("#energia", "#contatti", "blog-energia-accumulo")[i],
        )
    return ("", "", "")


def edit(request, key, head, cur, i, error=""):
    d = cur["prompt"]
    fields = "".join(
        f'<label>{label}<input required name="{name}" maxlength="{size}" value="{h(d[name])}"></label>'
        for name, label, size in zip(FIELDS[2:], LABELS[2:], LIMITS[2:])
    )
    actions = ""
    if ALLOWED[key]:
        kind, label, value = defaults(d, i)
        choices = "".join(
            f'<option value="{k}" {"selected" if k == kind else ""}>{KINDS[k]}</option>'
            for k in ALLOWED[key]
        )
        if production():
            choices = '<option value="">Nessuna azione</option>' + choices
        actions = f"""<h2>Azione del pulsante</h2><label>Tipo<select name="kind">{choices}</select></label>
<label>Testo del pulsante<input name="label" required maxlength="54" placeholder="Scopri di più" value="{h(label)}"></label>
<label>Destinazione<input name="target" required maxlength="500" value="{h(value)}" placeholder="https://…"></label>
<small>Inserisci un indirizzo HTTPS, un’email o un numero con prefisso +39 secondo il tipo scelto. La prova apre davvero il collegamento.</small>"""
        if production():
            actions = ('<details><summary>Prova un pulsante nella bozza (facoltativo)</summary>'
                       '<p>La pagina pubblica conserva le azioni del modulo.</p>'
                       + actions.replace(' required ', ' ') + '</details>')
    elif key == "quiz":
        actions = (
            '<label>Risposta corretta<select name="answer">'
            + "".join(
                f'<option value="{v}" {"selected" if d.get("answer") == v else ""}>{v}</option>'
                for v in ("A", "B")
            )
            + "</select></label>"
        )
    else:
        actions = "<p>Scheda informativa senza azioni commerciali. Verifica i dati prima della prova.</p>"
    return shell(
        key,
        "Personalizza la grafica" if production() else "2 di 4 · Personalizza",
        f"""<p>Grafica {h(cur["proposals"][i])} · {h(d["company"])}</p>
<section class="panel"><strong role="alert">{h(error)}</strong>
<form method="post" enctype="multipart/form-data" action="{path(key)}">{hidden(request, head)}<input type="hidden" name="choice" value="{i}">
{fields}
<label>Messaggio personalizzato (facoltativo)<textarea name="message" maxlength="300" rows="3" placeholder="Lascia vuoto per il testo suggerito">{h(d.get("message", ""))}</textarea></label>
<label>Nuova foto facoltativa<input type="file" name="photo" accept="image/png,image/jpeg,image/webp"></label>
<label>Colore<input type="color" name="color" value="{d["accent"] or "#19675c"}"></label>
<label><input name="auto" type="checkbox" value="1" {"checked" if not d["accent"] else ""}> Mantieni la palette proposta</label>
{actions}<button class="primary">{"Continua al QR →" if production() else "Salva e prova la pagina →"}</button></form></section>""",
    )


@router.get(ROOT + "/{key}/prova")
def wizard(request: Request, key: str, choice: int = -1):
    uid = owner(request, key)
    with pg() as conn:
        head, cur = load(conn, uid, key)
        if choice in range(3):
            return edit(request, key, head, cur, choice)
        d = cur["prompt"]
        if cur["selected"] is None or not d.get("guided"):
            return RedirectResponse(ROOT + "/" + key, 303, headers=HEADERS)
        if available():
            panel=controls(request,conn,key,uid,head,cur)
            if production():
                return shell(key, "Conferma grafica", (display(key, cur) if d.get("actions") else "") + '<p>Anteprima dello stile. Testi e azioni della pagina si modificano nel modulo.</p>'
                             + f'<a class="btn" href="{ROOT}/{key}#proposte">Cambia grafica</a>' + panel)
        else:
            panel=""
        active = trial(conn, uid, key, d)
    dest = ""
    if d.get("actions"):
        dest = f"<p>Destinazione · {h(d['actions'][0][2])}</p>"
    label = (
        "Aggiorna lo stesso QR di prova" if active else "Genera il QR di prova · 0 €"
    )
    return shell(
        key,
        "3 di 4 · Prova la pagina",
        f"""<p>Controlla i dati e prova il pulsante, se presente. Nessuna pubblicazione.</p>
{display(key, cur)}{dest}<a href="{path(key)}?choice={cur["selected"]}">Modifica la pagina</a>
<section class="panel"><form method="post" action="{path(key)}/conferma">{hidden(request, head)}
<button class="primary">{label}</button></form></section>{panel}""",
    )


@router.post(ROOT + "/{key}/prova")
def customize(
    request: Request,
    key: str,
    version: int = Form(...),
    csrf_token: str = Form(...),
    choice: int = Form(...),
    title: str = Form(...),
    left1: str = Form(...),
    right1: str = Form(...),
    left2: str = Form(...),
    right2: str = Form(...),
    message: str = Form(""),
    color: str = Form(...),
    auto: str = Form(""),
    kind: str = Form(""),
    target: str = Form(""),
    label: str = Form(""),
    answer: str = Form(""),
    photo: Annotated[UploadFile | None, File()] = None,
):
    uid = owner(request, key)
    require_csrf(request, csrf_token)
    if choice not in range(3):
        raise HTTPException(422)
    with pg() as conn:
        head, cur = lock(conn, uid, key, version)
        if not cur or cur["action"] == "cancel":
            raise HTTPException(404)
        d = dict(cur["prompt"])
        if "topic" not in d:
            prepare(d)
        for k, v, n in zip(
            FIELDS[2:], (title, left1, right1, left2, right2), LIMITS[2:]
        ):
            if not v.strip() or len(v) > n or chr(0) in v:
                raise HTTPException(422)
            d[k] = v.strip()
        if (
            not re.fullmatch("#[0-9a-fA-F]{6}", color)
            or len(message) > 300
            or chr(0) in message + label
        ):
            raise HTTPException(422)
        d.update(
            guided=True,
            project=d.get("project", cur["id"]),
            accent="" if auto else color,
            message=message.strip(),
            actions=[],
        )
        if key == "quiz":
            if answer not in ("A", "B"):
                raise HTTPException(422)
            d["answer"] = answer
        if ALLOWED[key] and (not production() or kind or target or label):
            try:
                if not label.strip() or len(label) > 54:
                    raise ValueError
                destination(key, kind, target)
            except ValueError:
                d["actions"] = [[kind, label, target]]
                result = edit(
                    request,
                    key,
                    head,
                    dict(cur, prompt=d),
                    choice,
                    "Controlla il testo e la destinazione del pulsante.",
                )
                result.status_code = 422
                return result
            d["actions"] = [[kind, label.strip(), target.strip()]]
        if photo and photo.filename:
            try:
                asset = studio_image(photo.file)
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
            d.pop("variations", None)
            d["photo"] = hashlib.sha256(asset.encode()).hexdigest()
            conn.execute(
                "INSERT INTO ai_studio_assets(owner_id,digest,webp) VALUES (%s,%s,%s) ON CONFLICT DO NOTHING",
                (uid, d["photo"], asset),
            )
        save(
            conn,
            uid,
            key,
            d,
            cur["proposals"],
            "approve_preview",
            choice,
            cur["id"],
            cur["model"],
        )
    return RedirectResponse(path(key), 303, headers=HEADERS)


@router.post(ROOT + "/{key}/prova/conferma")
def confirm(
    request: Request, key: str, version: int = Form(...), csrf_token: str = Form(...)
):
    if production():
        raise HTTPException(404)
    uid = owner(request, key)
    require_csrf(request, csrf_token)
    with pg() as conn:
        _, cur = lock(conn, uid, key, version)
        if not cur or cur["selected"] is None or not cur["prompt"].get("guided"):
            raise HTTPException(409)
        from qrfacile_app.module_plans import allocate
        project=cur["prompt"]["project"]
        previous=trial(conn,uid,key,cur["prompt"])
        if not previous:
            allocate(conn,uid,key,f"ai:{project}")
        design=f"{key}:{project}:{cur['selected']}:{cur['proposals'][cur['selected']]}"
        changed=True
        if previous:
            old=conn.execute("SELECT proposals,selected FROM ai_studio_designs WHERE id=%s AND owner_id=%s AND module=%s",(previous["design_id"],uid,key)).fetchone()
            changed=not old or old["selected"]!=cur["selected"] or old["proposals"][old["selected"]]!=cur["proposals"][cur["selected"]]
        if changed:
            allocate(conn,uid,"ai",design)
        conn.execute(
            """INSERT INTO ai_studio_trials(owner_id,module,project,slug,design_id)
        VALUES(%s,%s,%s,%s,%s) ON CONFLICT(owner_id,module,project)
        DO UPDATE SET design_id=EXCLUDED.design_id,active=true""",
            (uid, key, cur["prompt"]["project"], secrets.token_urlsafe(18), cur["id"]),
        )
    return RedirectResponse(path(key) + "/qr", 303, headers=HEADERS)


def url(key, slug):
    base=private_origin()
    if not base or os.getenv("APP_BASE_URL") != base:
        raise HTTPException(503)
    return base + "/prova-ai/" + key + "/" + slug


@router.get(ROOT + "/{key}/prova/qr")
def show(request: Request, key: str, fmt: str = ""):
    if production():
        raise HTTPException(404)
    uid = owner(request, key)
    with pg() as conn:
        head, cur = load(conn, uid, key)
        row = trial(conn, uid, key, cur["prompt"])
    if not row or not row["active"]:
        raise HTTPException(404)
    link = url(key, row["slug"])
    if fmt in ("png", "svg"):
        out = BytesIO()
        options = {"omitsize": True, "light": "white"} if fmt == "svg" else {}
        segno.make_qr(link, error="m").save(
            out, kind=fmt, border=4, scale=16, **options
        )
        return Response(
            out.getvalue(),
            media_type="image/png" if fmt == "png" else "image/svg+xml",
            headers={
                **HEADERS,
                "Content-Disposition": f'inline; filename="prova-{key}.{fmt}"',
            },
        )
    p = path(key)
    warning = (
        "<p>Il QR mostra ancora la versione confermata.</p>"
        if row["design_id"] != cur["id"]
        else ""
    )
    return shell(
        key,
        "4 di 4 · QR pronto",
        f"""<p>Solo staging. Serve Tailscale e lo stesso account. Non stampare sulle confezioni.</p>{warning}
<section class="panel"><img class="code" src="?fmt=png" alt="QR di prova"><a class="btn primary" href="{link}">Apri come visitatore</a>
<div class="actions"><a href="?fmt=png" download="prova-{key}.png">Scarica PNG</a><a href="?fmt=svg" download="prova-{key}.svg">Scarica SVG</a></div>
<a href="{p}?choice={cur["selected"] if cur["selected"] is not None else 0}">Modifica mantenendo il QR</a>
<form action="{p}/stop" method="post">{hidden(request, head)}<button>Sospendi QR di prova</button></form></section>""",
    )


@router.post(ROOT + "/{key}/prova/stop")
def stop(
    request: Request, key: str, version: int = Form(...), csrf_token: str = Form(...)
):
    if production():
        raise HTTPException(404)
    uid = owner(request, key)
    require_csrf(request, csrf_token)
    with pg() as conn:
        _, cur = lock(conn, uid, key, version)
        if not cur or not cur["prompt"].get("project"):
            raise HTTPException(404)
        conn.execute(
            "UPDATE ai_studio_trials SET active=false WHERE owner_id=%s AND module=%s AND project=%s",
            (uid, key, cur["prompt"]["project"]),
        )
    return RedirectResponse(ROOT + "/" + key, 303, headers=HEADERS)


@router.get("/prova-ai/{key}/{slug}")
def resolve(request: Request, key: str, slug: str):
    if production():
        raise HTTPException(404)
    uid = owner(request, key)
    with pg() as conn:
        cur = conn.execute(
            """SELECT d.* FROM ai_studio_trials t JOIN ai_studio_designs d
        ON t.design_id=d.id AND t.module=d.module AND t.owner_id=d.owner_id
        WHERE t.owner_id=%s AND t.module=%s AND t.slug=%s AND t.active""",
            (uid, key, slug),
        ).fetchone()
    if not cur:
        raise HTTPException(404)
    return HTMLResponse(
        f"""<!doctype html><html lang="it"><meta name="viewport" content="width=device-width, initial-scale=1"><meta charset="utf-8">
    <title>{h(cur["prompt"]["title"])}</title><style>{CSS}.cta{{text-decoration:none}}main{{max-width:430px;padding-top:6px}}</style>
    <main><small>Prova privata · {h(SAMPLES[key][0])}</small>{display(key, cur)}</main></html>""",
        headers=HEADERS,
    )
