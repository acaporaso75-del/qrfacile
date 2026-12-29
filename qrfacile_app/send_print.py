import io
import re
from email.message import EmailMessage
from urllib.parse import urlencode

from fastapi import APIRouter, Request, Form, HTTPException
from fastapi.responses import RedirectResponse, HTMLResponse
from psycopg.rows import dict_row

from qrfacile_app.auth_core import require_any_role
from qrfacile_app.services.collaboration_access import require_label_permission
from qrfacile_app.csrf_core import require_csrf_or_same_origin
from qrfacile_app.navigation_security import safe_local_path
from qrfacile_app.ui_shell import esc, page, top_actions
from qrfacile_app.db import pg
from qrfacile_app.services.transactional_email import send_email_message
from qrfacile_app.audit import audit_log
from qrfacile_app.audit_core import client_details
from qrfacile_app.export_qr_ui import (
    EMAIL_LIMIT_MESSAGE, STUDIO_EMAIL_MESSAGE, _normalize_email, _require_export_access,
    plain_text_line, release_email_send, reserve_email_send,
)

import qrcode
from PIL import Image
try:
    import segno
except Exception:
    segno = None

router = APIRouter()

NOTE_MAX_LENGTH = 500


def _sanitize(s: str) -> str:
    s = (s or "").strip()
    s = re.sub(r"[^a-zA-Z0-9_\-\.]+", "_", s)
    s = re.sub(r"_+", "_", s).strip("_")
    return s[:120] if s else "file"


def _qr_url(request: Request, slug: str) -> str:
    base = request.app.state.app_base_url
    return f"{base}/e/{slug}"


def _qr_png(url: str) -> bytes:
    if segno:
        qr = segno.make(url, micro=False)
        bio = io.BytesIO()
        qr.save(bio, kind="png", scale=10, border=4)
        return bio.getvalue()
    img = qrcode.make(url)
    bio = io.BytesIO()
    img.save(bio, format="PNG")
    return bio.getvalue()


def _qr_jpg(url: str) -> bytes:
    png = _qr_png(url)
    img = Image.open(io.BytesIO(png))
    if img.mode != "RGB":
        img = img.convert("RGB")
    bio = io.BytesIO()
    img.save(bio, format="JPEG", quality=92, optimize=True, progressive=True)
    return bio.getvalue()


def _qr_svg(url: str) -> bytes:
    if not segno:
        raise HTTPException(501, "SVG non disponibile: installa segno")
    qr = segno.make(url, micro=False)
    bio = io.BytesIO()
    qr.save(bio, kind="svg", border=4, xmldecl=True)
    return bio.getvalue()


def _send_mail(to_email: str, subject: str, body: str, filename: str, data: bytes, mime: str):
    msg = EmailMessage()
    msg["To"] = to_email
    msg["Subject"] = subject
    msg.set_content(body)

    maintype, subtype = mime.split("/", 1)
    msg.add_attachment(data, maintype=maintype, subtype=subtype, filename=filename)
    return send_email_message(msg)


def _clean_note(note: str) -> str:
    if len(note or "") > NOTE_MAX_LENGTH:
        raise HTTPException(422, f"La nota può avere al massimo {NOTE_MAX_LENGTH} caratteri")
    return plain_text_line(note)


def _require_email_access(request: Request, wine_id: int) -> None:
    """Same rules as POST /app/wine/{id}/export/send."""
    user = _require_export_access(request, wine_id)
    if (user.get("role") or "").lower().strip() == "studio":
        raise HTTPException(403, STUDIO_EMAIL_MESSAGE)


def _check_access(cur, user: dict, slug: str) -> dict:
    cur.execute("""
      SELECT wl.id AS label_id, wl.wine_id, wl.label_type, wl.language,
             qw.qr_item_id=qi.id AS qr_opens,
             COALESCE(wl.lot_override,'') AS lot_override,
             qw.wine_name, qw.vintage,
             w.name AS winery_name,
             qi.slug
      FROM wine_labels wl
      JOIN qr_items qi ON qi.id=wl.qr_item_id
      JOIN qr_wines qw ON qw.id=wl.wine_id
      JOIN wineries w ON w.id=wl.winery_id
      WHERE qi.slug=%s
      LIMIT 1
    """, (slug,))
    r = cur.fetchone()
    if not r:
        raise HTTPException(404, "Etichetta non trovata")

    require_label_permission(user, int(r["label_id"]), "export")
    if not r["qr_opens"]:
        # /e/{slug} finds the wine through qr_wines.qr_item_id: this code would be a 404.
        raise HTTPException(409, "Questo QR non apre nessuna pagina: non stamparlo. Usa il QR del vino.")
    return r


@router.get("/app/print/send", response_class=HTMLResponse)
def send_form(request: Request, slug: str = "", back: str = "/app/dashboard", sent: str = ""):
    user = require_any_role(request, ["winery", "studio", "admin"])
    if slug:
        with pg() as conn, conn.cursor(row_factory=dict_row) as cur:
            info = _check_access(cur, user, slug)
        _require_email_access(request, int(info["wine_id"]))
    back = safe_local_path(back)

    msg = ""
    if not slug:
        body = """
<div class="card">
  <h1 class="h1">Invio alla tipografia</h1>
  <div class="p">Scegli prima l’etichetta di cui inviare il QR.</div>
  <a class="btn btn-primary" style="margin-top:14px" href="/app/labels/search">Cerca un’etichetta</a>
</div>
"""
    elif sent == "1":
        msg = "Email inviata alla tipografia con il QR allegato."
        again = urlencode({"slug": slug, "back": back})
        body = f"""
<div class="card" style="margin-top:14px">
  <h1 class="h1">Invio alla tipografia</h1>
  <div class="row" style="margin-top:14px">
    <a class="btn btn-primary" href="{esc(back)}">Torna indietro</a>
    <a class="btn" href="/app/print/send?{esc(again)}">Invia di nuovo</a>
  </div>
</div>
"""
    else:
        body = f"""
<div class="card">
  <h1 class="h1">Invio alla tipografia</h1>
  <div class="p">La tipografia riceve per email il file del QR, non l’etichetta.</div>
  <form method="post" action="/app/print/send">
    <input type="hidden" name="back" value="{esc(back)}">
    <label for="print-slug">Codice pagina</label>
    <input class="input" id="print-slug" name="slug" value="{esc(slug)}" readonly>

    <div class="grid2">
      <div>
        <label for="print-fmt">Formato</label>
        <select id="print-fmt" name="fmt">
          <option value="png">PNG</option>
          <option value="jpg">JPG</option>
          <option value="svg">SVG (vettoriale)</option>
        </select>
      </div>
      <div>
        <label for="print-email">Email tipografia</label>
        <input class="input" id="print-email" name="to_email" type="email" required autocomplete="off" placeholder="tipografia@...">
      </div>
    </div>

    <label for="print-note">Note (opzionale)</label>
    <input class="input" id="print-note" name="note" maxlength="{NOTE_MAX_LENGTH}" placeholder="es. 10.000 pezzi, lotto L24-001">

    <div style="margin-top:14px">
      <button class="btn btn-primary" type="submit">Invia</button>
    </div>
  </form>
</div>
"""
    return HTMLResponse(page(
        title="QRFACILE · Invio tipografia",
        subtitle="Invio alla tipografia",
        body_html=body,
        actions_html=top_actions((back, "Indietro"), ("/app/dashboard", "Dashboard")),
        msg=msg,
        user_email=user.get("email", ""),
        role=(user.get("role") or "").lower().strip(),
    ))


@router.post("/app/print/send")
def send_post(
    request: Request,
    slug: str = Form(...),
    fmt: str = Form("png"),
    to_email: str = Form(...),
    note: str = Form(""),
    back: str = Form("/app/dashboard"),
):
    require_csrf_or_same_origin(request)
    user = require_any_role(request, ["winery", "studio", "admin"])
    fmt = (fmt or "png").lower().strip()
    if fmt not in ("png", "jpg", "svg"):
        raise HTTPException(400, "Formato non valido")

    with pg() as conn, conn.cursor(row_factory=dict_row) as cur:
        info = _check_access(cur, user, slug)
    _require_email_access(request, int(info["wine_id"]))

    to_email = _normalize_email(to_email)
    if not to_email:
        raise HTTPException(422, "Inserisci un solo indirizzo email valido")
    note = _clean_note(note)

    url = _qr_url(request, slug)

    if fmt == "png":
        data = _qr_png(url); mime = "image/png"
    elif fmt == "jpg":
        data = _qr_jpg(url); mime = "image/jpeg"
    else:
        data = _qr_svg(url); mime = "image/svg+xml"

    winery = _sanitize(info["winery_name"])
    wine = _sanitize(info["wine_name"])
    vintage = _sanitize(info.get("vintage", "") or "")
    lot = _sanitize(info.get("lot_override", "") or "")
    lt = _sanitize(info.get("label_type", "label"))
    lang = _sanitize(info.get("language", "it"))

    filename = _sanitize(f"{winery}_{wine}_{vintage}_{lot}_{lt}_{lang}_{slug}.{fmt}")

    subject = f"QRFACILE — QR per stampa ({wine})"
    body = f"""In allegato il QR richiesto.

Cantina: {plain_text_line(info['winery_name'])}
Vino: {plain_text_line(info['wine_name'])}
Annata: {plain_text_line(info.get('vintage'))}
Lotto: {plain_text_line(info.get('lot_override'))}
Tipo: {info.get('label_type','')}
Lingua: {info.get('language','')}
Slug: {slug}
"""
    if note:
        body += f"""
--- Nota scritta dal cliente, non da QRFacile ---
> {note}
--- Fine della nota del cliente ---
"""

    reservation = reserve_email_send(int(user["id"]))
    if reservation is None:
        raise HTTPException(429, EMAIL_LIMIT_MESSAGE)
    sent, send_error = _send_mail(to_email, subject, body, filename, data, mime)
    if not sent:
        release_email_send(reservation, send_error)
        if send_error == "smtp_recipient_refused":
            raise HTTPException(404, "Destinatario non trovato")
        raise HTTPException(503, "Invio non riuscito. Riprova.")
    audit_log(user, "print_send_email", "label", int(info["label_id"]),
              *client_details(request),
              {"to": to_email, "fmt": fmt})
    done = urlencode({"slug": slug, "back": safe_local_path(back), "sent": "1"})
    return RedirectResponse(f"/app/print/send?{done}", status_code=303)
