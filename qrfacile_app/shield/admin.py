import os
from uuid import UUID

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from .. import admin_otp
from ..auth_core import require_any_role
from ..csrf_core import csrf_input, require_csrf
from ..db import pg
from ..modules.admin_ui import readable_time
from ..ui_shell import esc, page, top_actions
from ..upload_guard import Refused
from . import digest, flag, mode
from .events import emit
from .files import rescan
from .urls import normalize, recheck, restore

router = APIRouter()
PRIVATE = {"Cache-Control": "no-store"}
WRONG_CODE = "Codice sbagliato, scaduto o già usato. Torna indietro e scrivi quello che vedi ora nell’app dei codici."
NOT_READY = (
    "Il secondo fattore non è configurato per il tuo account, oppure il server non riesce a leggerlo. "
    "Per ora nessun codice può funzionare e non è stato modificato nulla. "
    "Chiedi a chi gestisce il server di configurarlo."
)


def admin(request):
    user = require_any_role(request, ("admin",))
    if mode() == "DISABLED":
        raise HTTPException(404)
    return int(user["id"])


def require_code(actor, otp):
    """Always 403 without a good code; the reason is told only here, to an admin already recognised."""
    if not admin_otp.accept(actor, otp):
        raise HTTPException(403, WRONG_CODE if admin_otp.ready(actor) else NOT_READY)


@router.get("/admin/shield")
def dashboard(
    request: Request,
    days: int = 1,
    q: str = "",
    severity: str = "",
    export: bool = False,
):
    admin(request)
    if days not in (1, 7, 30) or len(q) > 60:
        raise HTTPException(422)
    with pg() as db:
        # Mezzanotte italiana, qualunque sia il fuso del database: i giorni si tolgono prima di tornare all'istante.
        since = db.execute(
            """SELECT (date_trunc('day',now() AT TIME ZONE 'Europe/Rome')-%s*interval '1 day')
               AT TIME ZONE 'Europe/Rome' AS t""",
            (days - 1,),
        ).fetchone()["t"]
        metrics = db.execute(
            """SELECT count(*) AS scansioni,count(*) FILTER(WHERE state='CLEAN') AS puliti,
            count(*) FILTER(WHERE state IN ('PENDING','SCANNING','ERROR','REVIEW_REQUIRED')) AS attesa,
            count(*) FILTER(WHERE state='REJECTED') AS rifiutati,count(*) FILTER(WHERE state='QUARANTINED') AS quarantena,
            round(avg(duration_ms))::int AS media_ms FROM shield_scans WHERE ts>=%s""",
            (since,),
        ).fetchone()
        metrics.update(
            db.execute(
                """SELECT count(*) FILTER(WHERE state='VERIFIED') AS verificati,
            count(*) FILTER(WHERE state NOT IN ('VERIFIED','LOW_RISK')) AS url_da_rivedere FROM shield_checks WHERE ts>=%s""",
                (since,),
            ).fetchone()
        )
        metrics.update(
            db.execute(
                """SELECT count(*) FILTER(WHERE closed_at IS NULL AND severity!='P4') AS aperti,
            count(distinct tenant) FILTER(WHERE kind='SHIELD_ACCOUNT_ABUSE') AS account_segnalati FROM shield_events WHERE ts>=%s""",
                (since,),
            ).fetchone()
        )
        metrics.update(
            db.execute("""SELECT count(*) FILTER(WHERE NOT dead AND sent IS NULL) AS coda_marta,
            count(*) FILTER(WHERE dead) AS non_consegnati,
            (SELECT count(*) FROM qr_items WHERE qr_type='external' AND status='sospesa') AS qr_sospesi FROM shield_outbox""").fetchone()
        )
        av = db.execute(
            "SELECT * FROM shield_health WHERE component='ClamAV' AND ts>now()-interval '5 minutes'"
        ).fetchone()
        events = db.execute(
            """SELECT id,ts,kind,severity,reason,qr,file_id,repeats,closed_at FROM shield_events
            WHERE ts>=%s AND (%s='' OR severity=%s) AND (id::text=%s OR qr::text=%s OR position(lower(%s) in lower(kind))>0)
            ORDER BY ts DESC LIMIT 100""",
            (since, severity, severity, q, q, q),
        ).fetchall()
        history = db.execute(
            """SELECT id,qr,ts,kind,reason FROM shield_versions WHERE ts>=%s
               AND (%s='' OR qr::text=%s) ORDER BY id DESC LIMIT 20""",
            (since, q, q),
        ).fetchall()
    if export:
        return JSONResponse(
            {"days": days, "mode": mode(), "counts": metrics}, headers=PRIVATE
        )
    av_status = (
        f"{av['state']} · {av['detail']} · {readable_time(av['ts'])}"
        if av
        else "non verificabile"
    )
    marta = (
        "test configurato, ricezione da verificare"
        if flag("MARTA_ENABLED")
        else "disabilitata"
    )
    urls = "solo regole locali" if flag("URL_CHECK_ENABLED") else "non disponibile"
    body = f"""<section class="card"><h1 class="h1">QRFACILE Shield</h1>
    <p>{mode()} · Copertura parziale</p><p>ClamAV · {esc(av_status)}</p>
    <p>Antiphishing · {urls} · Marta · {marta}</p>
    <form method="get"><label>Periodo<select class="input" name="days">"""
    for n, label in [(1, "Oggi"), (7, "7 giorni"), (30, "30 giorni")]:
        body += (
            f'<option value="{n}" {"selected" if days == n else ""}>{label}</option>'
        )
    body += f"""</select></label>
    <label>Cerca<input name="q" class="input" placeholder="Evento, codice o QR" value="{esc(q)}"></label>
    <label>Gravità<input name="severity" class="input" placeholder="P1 – P4" value="{esc(severity)}"></label>
    <div class="row" style="margin-top:12px"><button class="btn">Filtra</button> <a class="btn" href="?days={days}&amp;export=true">Esporta conteggi</a></div></form></section>
    <section style="display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px">"""
    for label, value in metrics.items():
        body += f'<div class="card">{label.replace("_", " ").capitalize()}<h2>{value if value is not None else "—"}</h2></div>'
    body += '</section><section class="card"><h2>Incidenti</h2>'
    for e in events:
        body += f'<p style="overflow-wrap:anywhere">{readable_time(e["ts"])} · {esc(e["severity"])} · {esc(e["kind"])} × {e["repeats"]} · QR {e["qr"] or "—"} · {esc(e["reason"])} · {e["id"]} · {"chiuso" if e["closed_at"] else "aperto"}</p>'
    body += '</section><section class="card"><h2>Versioni recenti</h2>'
    for v in history:
        body += f"<p>QR {v['qr']} · v{v['id']} · {readable_time(v['ts'])} · {esc(v['kind'])} · {esc(v['reason'])}</p>"
    body += f"""<h2>Riesame con secondo fattore</h2><form method="post" action="/admin/shield/action">{csrf_input(request)}
      <label>Incidente<input class="input" name="event" placeholder="ID incidente" required></label>
      <label>Azione<select class="input" name="action"><option value="close">Chiudi</option><option value="retry">Riprova consegna</option>
      <option value="scan">Nuova scansione</option><option value="check">Ricontrolla QR</option>
      <option value="restore">Ripristina versione Link</option><option value="allow">Autorizza URL per 24 ore</option>
      <option value="block">Blocca URL</option></select></label>
      <label>Versione (solo per il ripristino)<input class="input" type="number" name="version" value="0"></label>
      <label>Indirizzo (solo per autorizzare o bloccare)<input class="input" name="target" autocomplete="off" placeholder="URL per la regola"></label>
      <label>Codice del secondo fattore<input class="input" type="password" name="otp" required autocomplete="one-time-code" placeholder="Codice OTP"></label>
      <button class="btn" style="margin-top:12px">Esegui</button></form></section>"""
    from . import wine

    if wine.enabled():
        body += f"""<section class="card"><h2>Etichette vino</h2>
        <p>Riesamina e fissa le informazioni pubbliche di un lotto nelle due lingue.
        Le modifiche successive richiederanno una nuova approvazione.</p>
        <form method="post" action="/admin/shield/wine">{csrf_input(request)}
        <label>Codice dell’etichetta<input class="input" name="slug" required placeholder="Codice etichetta"></label>
        <button class="btn" style="margin-top:12px">Esamina</button></form></section>"""
    work = os.getenv("SHIELD_WORKLIST_PATH", "")
    if work.startswith("/marta/") and not any(c in work for c in ("\\", "?", "#")):
        body += f'<a class="btn" href="{esc(work)}">Worklist Marta</a>'
    return HTMLResponse(
        page(
            "QRFACILE Shield",
            "Admin",
            body,
            top_actions(("/admin", "Admin"), ("/admin/abuse-reports", "Segnalazioni")),
            role="admin",
        ),
        headers=PRIVATE,
    )


@router.post("/admin/shield/action")
def action(
    request: Request,
    event: UUID = Form(...),  # noqa: B008
    csrf_token: str = Form(...),
    action: str = Form(...),
    otp: str = Form(...),
    version: int = Form(0),
    target: str = Form(""),
):
    actor = admin(request)
    require_csrf(request, csrf_token)
    require_code(actor, otp)
    with pg() as db:
        cur = db.cursor()
        e = db.execute(
            "SELECT * FROM shield_events WHERE id=%s FOR UPDATE", (event,)
        ).fetchone()
        if not e:
            raise HTTPException(404)
        tenant, qr = e["tenant"], e["qr"]
        if action == "close":
            cur.execute(
                "UPDATE shield_events SET closed_at=now(),closed_by=%s WHERE id=%s AND closed_at IS NULL",
                (actor, event),
            )
        elif action == "retry":
            cur.execute(
                "UPDATE shield_outbox SET dead=false,attempts=0,due=now() WHERE event_id=%s AND dead",
                (event,),
            )
        elif action == "restore" and qr:
            if not restore(cur, qr, tenant, version, actor):
                raise HTTPException(409)
        elif action == "check" and qr:
            recheck(cur, qr)
        elif action == "scan" and e["file_id"]:
            try:
                rescan(e["file_id"], tenant)
            except Refused:
                raise HTTPException(409, "File non rilasciato") from None
        elif action in ("allow", "block") and tenant and normalize(target):
            fp = digest(normalize(target))
            if not db.execute(
                "SELECT 1 FROM shield_checks WHERE tenant=%s AND digest=%s",
                (tenant, fp),
            ).fetchone():
                raise HTTPException(409)
            cur.execute(
                """INSERT INTO shield_rules VALUES(%s,%s,%s,CASE WHEN %s THEN now()+interval '24 hours' ELSE 'infinity'::timestamptz END,%s)
            ON CONFLICT(tenant,digest,decision) DO UPDATE SET expires=excluded.expires,actor=excluded.actor""",
                (
                    tenant,
                    fp,
                    "VERIFIED" if action == "allow" else "BLOCKED",
                    action == "allow",
                    actor,
                ),
            )
            if action == "block" and qr:
                recheck(cur, qr)
        else:
            raise HTTPException(422)
        emit(
            cur,
            "ADMIN_REVIEW",
            "ADMIN_" + action.upper(),
            "REVIEWED",
            tenant,
            qr,
            actor=actor,
        )
    return RedirectResponse("/admin/shield", 303)


@router.post("/admin/shield/wine")
def wine_review(
    request: Request,
    slug: str = Form(...),
    csrf_token: str = Form(...),
    fingerprint: str = Form(""),
    otp: str = Form(""),
):
    from html import escape

    from . import wine

    actor = admin(request)
    require_csrf(request, csrf_token)
    if not wine.enabled():
        raise HTTPException(404)
    if fingerprint:
        require_code(actor, otp)
    with pg() as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        if fingerprint:
            wine.approve(db, slug, actor, fingerprint)
            return RedirectResponse("/admin/shield", 303)
        data, fp = wine.candidate(db, slug, actor)
    body = (
        '<section class="card"><h2>Verifica entrambe le lingue prima di approvare</h2>'
    )
    for lang, html in data["pages"].items():
        body += f'<iframe sandbox title="{lang}" width="100%" height="480" srcdoc="{escape(html)}"></iframe>'
    body += f"""<form method="post" action="/admin/shield/wine">{csrf_input(request)}
      <input type="hidden" name="slug" value="{escape(slug)}">
      <input type="hidden" name="fingerprint" value="{fp}">
      <label>Codice del secondo fattore<input class="input" type="password" name="otp" required autocomplete="one-time-code" placeholder="Codice OTP"></label>
      <button class="btn" style="margin-top:12px">Approva e fissa le due versioni per questo lotto</button></form></section>"""
    return HTMLResponse(
        page(
            "Etichette vino",
            "Admin",
            body,
            top_actions(("/admin/shield", "Shield")),
            role="admin",
        ),
        headers=PRIVATE,
    )
