import errno
import time
from urllib.parse import urlencode
from fastapi import APIRouter, Request, UploadFile, File, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from psycopg.rows import dict_row

from qrfacile_app.db import pg
from qrfacile_app.auth import require_any_role
from qrfacile_app.csrf_core import require_csrf_or_same_origin
from qrfacile_app import ui
from qrfacile_app.g6_parole import label_type_name, language_words
from qrfacile_app.media_labels import LabelImageInputError, process_label_image
from qrfacile_app.services.collaboration_access import EffectiveLabelPermission, require_label_permission
from qrfacile_app.ui_shell import logout_form, winery_word

router = APIRouter()


def _fmt_ts(ts: int | None) -> str:
    if not ts:
        return "-"
    try:
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(int(ts)))
    except Exception:
        return "-"


def _load_label(cur, permission: EffectiveLabelPermission) -> dict:
    cur.execute(
        """
      SELECT
        wl.id AS label_id,
        wl.winery_id,
        wl.wine_id,
        wl.qr_item_id,
        wl.label_type,
        wl.language,
        wl.title_override,
        wl.public_enabled,
        wl.updated_at,
        wl.label_img_original,
        wl.label_img_optimized,
        wl.label_img_thumb,
        qw.wine_name,
        qw.vintage,
        qw.lot AS wine_lot,
        w.name AS winery_name
      FROM wine_labels wl
      JOIN qr_wines qw ON qw.id = wl.wine_id
      JOIN wineries w ON w.id = wl.winery_id
      WHERE wl.id=%s AND wl.winery_id=%s AND wl.wine_id=%s
      LIMIT 1
    """,
        (permission.label_id, permission.winery_id, permission.wine_id),
    )
    r = cur.fetchone()
    if not r:
        raise HTTPException(404, "Etichetta non trovata")
    return r


@router.get("/app/label/{label_id}/image", response_class=HTMLResponse)
def label_image_page(request: Request, label_id: int, msg: str = "", err: str = ""):
    user = require_any_role(request, ("winery", "studio", "admin"))
    permission = require_label_permission(user, label_id, "view")

    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            label = _load_label(cur, permission)

    wine_id = int(label["wine_id"])
    winery_name = label.get("winery_name") or "-"
    wine_name = label.get("wine_name") or "-"
    details = " · ".join(ui.esc(text) for text in (
        winery_name, label_type_name(label.get("label_type")), language_words(label.get("language"))) if text)

    thumb = (label.get("label_img_thumb") or "").strip()
    opt = (label.get("label_img_optimized") or "").strip()
    orig = (label.get("label_img_original") or "").strip()

    msg_html = f"<div class='note'><b>OK:</b> {ui.esc(msg)}</div>" if msg else ""

    if err:
        msg_html = f"<div class='note' role='alert'>{ui.esc(err)}</div>"

    def img_block(path: str, title: str) -> str:
        if not path:
            return f"<div class='card'><b>{ui.esc(title)}</b><div class='muted'>Nessun file</div></div>"
        return f"""
        <div class="card">
          <b>{ui.esc(title)}</b>
          <div style="margin-top:10px">
            <img src="/uploads/{ui.esc(path)}" style="width:100%;border-radius:16px;border:1px solid var(--line);background:#fff">
          </div>
          <div style="margin-top:10px;display:flex;gap:10px;flex-wrap:wrap">
            <a class="btn" href="/uploads/{ui.esc(path)}" target="_blank">Apri file</a>
          </div>
        </div>
        """

    if permission.can_media:
        upload_form = f"""
        <form class="card" method="post" action="/app/label/{int(label_id)}/image" enctype="multipart/form-data" style="max-width:860px;margin-top:14px">
          <div class="h2">Carica immagine etichetta</div>
          <div class="p">Carica un file JPG, PNG o WEBP. Prepariamo noi una versione più leggera e una miniatura.</div>
          <input type="file" name="image" style="margin-top:12px" aria-label="Immagine dell'etichetta" accept="image/jpeg,image/png,image/webp" required>
          <div style="margin-top:12px;display:flex;gap:10px;flex-wrap:wrap">
            <button class="btn btn-primary" type="submit">Carica</button>
            <a class="btn" href="/app/label/{int(label_id)}">Torna etichetta</a>
          </div>
        </form>
        """
    else:
        upload_form = (
            "<div class='note'>Puoi vedere questa etichetta. Per caricare immagini serve il permesso sulle immagini. "
            f"Chiedilo alla {winery_word(winery_name)}{ui.esc(winery_name)}.</div>"
        )

    html = f"""<!doctype html>
<html lang="it">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Immagine etichetta #{int(label_id)}</title>
<link rel="stylesheet" href="/static/app.css">
</head>
<body>
<div class="container">

  <div class="topbar">
    <div class="brand">
      <div class="brand-dot"></div>
      <div>
        <div class="brand-title">QRFACILE</div>
        <div class="brand-sub">Etichetta · Immagine</div>
      </div>
    </div>
    <div style="display:flex;gap:10px;flex-wrap:wrap">
      <a class="pill" href="/app/label/{int(label_id)}">← Etichetta</a>
      <a class="pill" href="/app/wine/{int(wine_id)}">Vino</a>
      <a class="pill" href="/app/labels/search">Ricerca avanzata</a>
      {logout_form("Esci", "pill")}
    </div>
  </div>

  <div class="h1">Etichetta #{int(label_id)} · {ui.esc(wine_name)}</div>
  <div class="p">{details}</div>

  {msg_html}

  {upload_form}

  <div class="section" style="margin-top:16px">
    <div class="h2">Anteprime</div>
    <div style="margin-top:12px;display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,260px),1fr));gap:12px">
      {img_block(thumb, "Miniatura")}
      {img_block(opt, "Ottimizzata")}
    </div>
    <div style="margin-top:12px">
      {img_block(orig, "Originale")}
    </div>
  </div>

</div>
</body>
</html>
"""
    return HTMLResponse(html)


@router.post("/app/label/{label_id}/image")
def label_image_upload(request: Request, label_id: int, image: UploadFile = File(...)):
    require_csrf_or_same_origin(request)
    user = require_any_role(request, ("winery", "studio", "admin"))
    permission = require_label_permission(user, label_id, "media")

    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            _load_label(cur, permission)
            try:
                result = process_label_image(image, winery_id=permission.winery_id, label_id=int(label_id))
            except LabelImageInputError as exc:
                query = urlencode({"err": str(exc)})
                return RedirectResponse(f"/app/label/{int(label_id)}/image?{query}", status_code=303)
            except OSError as exc:
                if exc.errno != errno.ENOSPC:
                    raise
                query = urlencode({"err": "Spazio insufficiente per salvare la nuova immagine. Riprova più tardi o chiedi aiuto dalla pagina Assistenza."})
                return RedirectResponse(f"/app/label/{int(label_id)}/image?{query}", status_code=303)

            ts = int(time.time())

            cur.execute(
                """
                UPDATE wine_labels
                SET
                  label_img_original=%s,
                  label_img_optimized=%s,
                  label_img_thumb=%s,
                  updated_at=%s
                WHERE id=%s AND winery_id=%s AND wine_id=%s
                """,
                (
                    result["label_img_original"],
                    result["label_img_optimized"],
                    result["label_img_thumb"],
                    ts,
                    int(label_id),
                    permission.winery_id,
                    permission.wine_id,
                ),
            )
            if cur.rowcount != 1:
                raise HTTPException(409, "Etichetta cambiata. Riapri la pagina prima di riprovare.")
            conn.commit()

    return RedirectResponse(
        f"/app/label/{int(label_id)}/image?msg=Caricato",
        status_code=303,
    )

