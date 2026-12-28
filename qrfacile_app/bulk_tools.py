import io
import json
import re
from html import escape
from typing import List

from fastapi import APIRouter, Request, Form, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse
from psycopg.errors import CheckViolation
from psycopg.rows import dict_row

from qrfacile_app.annual_packages import anniversary
from qrfacile_app.auth_core import require_any_role
from qrfacile_app.csrf_core import require_csrf_or_same_origin
from qrfacile_app.db import pg
from qrfacile_app.pricing_config import QR_STANDARD_YEARS, credit_cost_for_duration
from qrfacile_app.util import now_epoch, new_slug

# QR generation (PNG for PDF)
import qrcode
from PIL import Image
try:
    import segno
except Exception:
    segno = None

# PDF
from reportlab.pdfgen import canvas as pdf_canvas
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader

router = APIRouter()


# ----------------------------
# Helpers
# ----------------------------
def _qr_url(request: Request, slug: str) -> str:
    base = request.app.state.app_base_url
    return f"{base}/e/{slug}"


def _qr_png_bytes(url: str) -> bytes:
    if segno:
        qr = segno.make(url, micro=False)
        bio = io.BytesIO()
        qr.save(bio, kind="png", scale=10, border=4)
        return bio.getvalue()
    img = qrcode.make(url)
    bio = io.BytesIO()
    img.save(bio, format="PNG")
    return bio.getvalue()


def _sanitize(s: str) -> str:
    s = (s or "").strip()
    s = re.sub(r"[^a-zA-Z0-9_\-\.]+", "_", s)
    s = re.sub(r"_+", "_", s).strip("_")
    return s[:120] if s else "file"


def _allowed_wineries_macro(cur, user: dict) -> List[int]:
    role = (user.get("role") or "").lower()
    if role == "admin":
        cur.execute("SELECT id FROM wineries ORDER BY id")
        return [int(r["id"]) for r in (cur.fetchall() or [])]
    if role == "studio":
        cur.execute("""
          SELECT DISTINCT wl.winery_id
          FROM label_collaborators lc
          JOIN wine_labels wl ON wl.id=lc.wine_label_id
          JOIN studio_clients sc
            ON sc.studio_user_id=lc.collaborator_user_id
           AND sc.winery_id=wl.winery_id
          WHERE lc.collaborator_user_id=%s AND lc.active=TRUE
            AND lc.can_view=TRUE AND sc.can_view=TRUE
        """, (int(user["id"]),))
        return [int(r["winery_id"]) for r in (cur.fetchall() or [])]
    # winery owner
    cur.execute("SELECT id FROM wineries WHERE owner_user_id=%s", (int(user["id"]),))
    r = cur.fetchone()
    return [int(r["id"])] if r else []


def _studio_acl_where(studio_user_id: int) -> str:
    # General connection and explicit per-label assignment are both required.
    return f"""EXISTS (
        SELECT 1
        FROM label_collaborators lc
        JOIN studio_clients sc
          ON sc.studio_user_id=lc.collaborator_user_id
         AND sc.winery_id=wl.winery_id
        WHERE lc.wine_label_id=wl.id
          AND lc.collaborator_user_id={int(studio_user_id)}
          AND lc.active=TRUE AND lc.can_view=TRUE AND sc.can_view=TRUE
    )"""


def _label_visible_to_studio(cur, label_id: int, studio_user_id: int) -> dict:
    """
    Studio sees label if creator OR ACL micro can_view.
    Returns label row + wine_name/vintage + winery_name + slug.
    """
    cur.execute("""
      SELECT wl.*, qi.slug, qw.wine_name, qw.vintage, w.name AS winery_name
      FROM wine_labels wl
      JOIN qr_items qi ON qi.id=wl.qr_item_id
      JOIN qr_wines qw ON qw.id=wl.wine_id
      JOIN wineries w ON w.id=wl.winery_id
      WHERE wl.id=%s
      LIMIT 1
    """, (int(label_id),))
    lb = cur.fetchone()
    if not lb:
        raise HTTPException(404, "Etichetta non trovata")

    cur.execute("""
      SELECT 1
      FROM label_collaborators lc
      JOIN studio_clients sc
        ON sc.studio_user_id=lc.collaborator_user_id
       AND sc.winery_id=%s
      WHERE lc.wine_label_id=%s AND lc.collaborator_user_id=%s
        AND lc.active=TRUE AND lc.can_view=TRUE AND sc.can_view=TRUE
      LIMIT 1
    """, (int(lb["winery_id"]), int(label_id), int(studio_user_id)))
    if cur.fetchone():
        return lb

    raise HTTPException(403, "Non autorizzato")


def _label_owner_check(cur, user: dict, label_id: int) -> dict:
    """
    Winery/admin can manage label if belongs to winery.
    Returns label row + wine_name/vintage + winery_name + slug.
    """
    role = (user.get("role") or "").lower()
    cur.execute("""
      SELECT wl.*, qi.slug, qw.wine_name, qw.vintage, w.name AS winery_name
      FROM wine_labels wl
      JOIN qr_items qi ON qi.id=wl.qr_item_id
      JOIN qr_wines qw ON qw.id=wl.wine_id
      JOIN wineries w ON w.id=wl.winery_id
      WHERE wl.id=%s
      LIMIT 1
    """, (int(label_id),))
    lb = cur.fetchone()
    if not lb:
        raise HTTPException(404, "Etichetta non trovata")

    if role == "admin":
        return lb

    if role != "winery":
        raise HTTPException(403, "Non autorizzato")

    cur.execute("SELECT id FROM wineries WHERE owner_user_id=%s", (int(user["id"]),))
    w = cur.fetchone()
    if not w or int(w["id"]) != int(lb["winery_id"]):
        raise HTTPException(403, "Non autorizzato")

    return lb


def _parse_lots(text: str) -> List[str]:
    """
    One lot per line. Trims empties and repetitions: every lot uses wine units.
    """
    lots = list(dict.fromkeys(line.strip() for line in (text or "").splitlines() if line.strip()))
    if len(lots) > 500:
        raise HTTPException(422, "Puoi creare al massimo 500 lotti per volta")
    if any(len(lot) > 60 for lot in lots):
        raise HTTPException(422, "Ogni lotto può avere al massimo 60 caratteri")
    return lots


# Data the wine page shows. Photos are not copied: their files belong to the source wine.
_COPY_WINE_DATA = (
    """INSERT INTO wine_meta(wine_id, extra_ingredients, story_text, public_theme, updated_at)
       SELECT %(new)s, extra_ingredients, story_text, public_theme, %(ts)s FROM wine_meta WHERE wine_id=%(old)s""",
    """INSERT INTO wine_nutrition(wine_id, energy_kj, energy_kcal, fat, saturates, carbs, sugars, protein, salt, updated_at)
       SELECT %(new)s, energy_kj, energy_kcal, fat, saturates, carbs, sugars, protein, salt, %(ts)s
       FROM wine_nutrition WHERE wine_id=%(old)s""",
    """INSERT INTO wine_ingredients(wine_id, ingredient_id)
       SELECT %(new)s, ingredient_id FROM wine_ingredients WHERE wine_id=%(old)s""",
    """INSERT INTO wine_allergens(wine_id, allergen_id, custom_text)
       SELECT %(new)s, allergen_id, custom_text FROM wine_allergens WHERE wine_id=%(old)s""",
    """INSERT INTO wine_recycle_items(wine_id, component, code, note, updated_at, product, extra_code)
       SELECT %(new)s, component, code, note, %(ts)s, product, extra_code
       FROM wine_recycle_items WHERE wine_id=%(old)s""",
)


def _clone_wine(cur, source: dict, qr_item_id: int, lot: str, years: int, ts: int) -> int:
    """/e/{slug} finds its page through qr_wines.qr_item_id: every new QR needs its own wine row."""
    cur.execute("""
      INSERT INTO qr_wines(qr_item_id, winery_id, wine_master_id, wine_name, vintage, lot, alcohol, volume_ml,
                           qr_duration_years, expires_at, created_at, updated_at)
      SELECT %s, winery_id, wine_master_id, wine_name, vintage, %s, alcohol, volume_ml, %s, %s, %s, %s
      FROM qr_wines WHERE id=%s
      RETURNING id
    """, (qr_item_id, lot, years, anniversary(ts, years), ts, ts, int(source["id"])))
    wine_id = int(cur.fetchone()["id"])
    for statement in _COPY_WINE_DATA:
        cur.execute(statement, {"new": wine_id, "old": int(source["id"]), "ts": ts})
    return wine_id


# ----------------------------
# Bulk clone (UI)
# ----------------------------
@router.get("/app/bulk/clone", response_class=HTMLResponse)
def bulk_clone_form(request: Request, label_id: int = 0):
    user = require_any_role(request, ["winery", "studio", "admin"])
    if label_id:
        with pg() as conn, conn.cursor(row_factory=dict_row) as cur:
            if user["role"] == "studio":
                src = _label_visible_to_studio(cur, label_id, int(user["id"]))
            else:
                src = _label_owner_check(cur, user, label_id)
        require_any_role(request, ["winery", "studio", "admin"], winery_id=src["winery_id"], need="create")
    return HTMLResponse(f"""
<!doctype html>
<html lang="it">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Copia un vino in più lotti</title>
<link rel="stylesheet" href="/static/app.css">
</head>
<body>
<div class="container">
  <div class="h1">Copia un vino in più lotti</div>
  <div class="p">Per ogni lotto creiamo una bozza con il suo QR e gli stessi dati del vino. Ogni lotto usa i QR vino della cantina, come un lotto nuovo. Controlla i dati, aggiungi le foto e pubblica ogni lotto.</div>

  <form class="card" method="post" action="/app/bulk/clone" style="max-width:760px">
    <label>ID etichetta sorgente</label>
    <input aria-label="ID etichetta sorgente" class="input" name="label_id" value="{label_id or ''}" required>

    <div style="margin-top:12px">
      <label>Lista lotti (uno per riga)</label>
      <textarea aria-label="Lista lotti (uno per riga)" class="input" name="lots" rows="10" style="min-height:220px" placeholder="L24-001&#10;L24-002&#10;L24-003"></textarea>
    </div>

    <div style="margin-top:12px;display:flex;gap:10px;flex-wrap:wrap">
      <button class="btn btn-primary" type="submit">Clona</button>
      <a class="btn" href="/app/labels/search">Ricerca</a>
      <a class="btn" href="/app/dashboard">Dashboard</a>
    </div>

    <div class="note" style="margin-top:12px">
      Studio: serve permesso <b>create</b> sulla cantina. Cantina: puoi clonare solo le tue etichette.
    </div>
  </form>
</div>
</body>
</html>
""")


@router.post("/app/bulk/clone")
def bulk_clone_post(request: Request, label_id: int = Form(...), lots: str = Form("")):
    require_csrf_or_same_origin(request)
    user = require_any_role(request, ["winery", "studio", "admin"])
    ts = now_epoch()
    lot_list = _parse_lots(lots)
    if not lot_list:
        raise HTTPException(400, "Inserisci almeno un lotto")

    created = []
    not_enough = "I QR vino della cantina non bastano per questi lotti. Nessun lotto è stato creato."

    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            role = (user.get("role") or "").lower()

            # load source label with permission rules
            if role == "studio":
                src = _label_visible_to_studio(cur, int(label_id), int(user["id"]))
                # ENFORCEMENT: studio must have create on winery_id
                require_any_role(request, ["studio", "admin"], winery_id=int(src["winery_id"]), need="create")
            else:
                src = _label_owner_check(cur, user, int(label_id))

            # Same rule and cost as /app/new-wine: one QR per lot, paid by the winery.
            cur.execute("SELECT * FROM qr_wines WHERE id=%s", (int(src["wine_id"]),))
            source_wine = cur.fetchone()
            years = int(source_wine.get("qr_duration_years") or QR_STANDARD_YEARS)
            cost = credit_cost_for_duration(years)

            # owner_user_id: cantina owner_user_id (NOT studio id)
            cur.execute("SELECT owner_user_id FROM wineries WHERE id=%s", (int(src["winery_id"]),))
            ow = cur.fetchone()
            owner_user_id = int(ow["owner_user_id"]) if ow and ow.get("owner_user_id") else None
            if not owner_user_id:
                raise HTTPException(500, "Owner cantina non trovato")

            cur.execute(
                "SELECT COALESCE(SUM(delta),0) AS balance FROM available_credit_ledger WHERE user_id=%s AND credit_type='wine'",
                (owner_user_id,),
            )
            if int(cur.fetchone()["balance"]) < cost * len(lot_list):
                raise HTTPException(409, not_enough)

            for lot in lot_list:
                # create new qr_items
                slug = new_slug()
                public_path = f"/e/{slug}"
                payload = json.dumps(
                    {"type": "wine_label", "label_type": src["label_type"], "lang": src["language"]},
                    ensure_ascii=False
                )

                cur.execute("""
                  INSERT INTO qr_items(owner_user_id, winery_id, qr_type, status, slug, title, public_path, has_back, payload, created_at, updated_at)
                  VALUES (%s,%s,'cantina','bozza',%s,%s,%s,1,%s::jsonb,%s,%s)
                  RETURNING id
                """, (
                    owner_user_id,
                    int(src["winery_id"]),
                    slug,
                    f"{src['wine_name']} ({src['label_type']})",
                    public_path,
                    payload,
                    ts,
                    ts
                ))
                qr_item_id = int(cur.fetchone()["id"])
                wine_id = _clone_wine(cur, source_wine, qr_item_id, lot, years, ts)

                # clone wine_labels
                cur.execute("""
                  INSERT INTO wine_labels(
                    wine_id, winery_id, qr_item_id,
                    label_type, language, lot_override, title_override,
                    active, public_enabled, published_at,
                    created_at, updated_at,
                    created_by_user_id
                  )
                  VALUES (%s,%s,%s,%s,%s,%s,%s,TRUE,FALSE,NULL,%s,%s,%s)
                """, (
                    wine_id,
                    int(src["winery_id"]),
                    qr_item_id,
                    src["label_type"],
                    src["language"],
                    lot,
                    src.get("title_override"),
                    ts, ts,
                    int(user["id"]) if role == "studio" else None
                ))
                try:
                    cur.execute(
                        """INSERT INTO credit_ledger(user_id, credit_type, delta, reason, ref_table, ref_id, created_at)
                           VALUES (%s,'wine',%s,'wine_lot_create','qr_wines',%s,%s)""",
                        (owner_user_id, -cost, wine_id, ts),
                    )
                except CheckViolation as exc:  # another request used the last units meanwhile
                    if exc.diag.message_primary != "Insufficient available wine units":
                        raise
                    raise HTTPException(409, not_enough) from exc
                created.append((wine_id, lot))

        conn.commit()

    items = "".join(f"<li><a href='/app/wine/{wine_id}'>Lotto {escape(lot)}</a></li>" for wine_id, lot in created)
    return HTMLResponse(
        f"<h2>Lotti creati: {len(created)}</h2><p>Sono bozze: controlla i dati, aggiungi le foto e pubblica ogni lotto.</p>"
        f"<ul>{items}</ul><p><a href='/app/labels/search'>Torna alla ricerca</a></p>"
    )


# ----------------------------
# PDF multipagina (pack tipografia)
# ----------------------------
@router.get("/app/labels/printpack.pdf")
def printpack_pdf(
    request: Request,
    q: str = "",
    lot: str = "",
    label_type: str = "",
    language: str = "",
    winery_id: int = 0,
    limit: int = 200,
):
    """
    Genera PDF multipagina con griglia 3x4 (12 QR per pagina) + titolo su ogni cella.
    Rispetta ACL macro e micro (studio).
    """
    user = require_any_role(request, ["winery", "studio", "admin"])

    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            role = (user.get("role") or "").lower()
            allowed = _allowed_wineries_macro(cur, user)
            if not allowed:
                raise HTTPException(403, "Nessuna cantina associata")

            if winery_id:
                if int(winery_id) not in allowed:
                    raise HTTPException(403, "Cantina non autorizzata")
                allowed = [int(winery_id)]

            limit = max(1, min(int(limit), 1000))

            cond = ["wl.winery_id = ANY(%s)"]
            params = [allowed]

            if q:
                cond.append("LOWER(qw.wine_name) LIKE %s")
                params.append(f"%{q.lower()}%")
            if lot:
                cond.append("(COALESCE(wl.lot_override,'') ILIKE %s OR COALESCE(qw.lot,'') ILIKE %s)")
                params.extend([f"%{lot}%", f"%{lot}%"])
            if label_type:
                cond.append("wl.label_type=%s")
                params.append(label_type)
            if language:
                cond.append("wl.language=%s")
                params.append(language)

            if role == "studio":
                cond.append(_studio_acl_where(int(user["id"])))

            where = " AND ".join(cond)

            cur.execute(f"""
              SELECT wl.label_type, wl.language, wl.lot_override,
                     qw.wine_name, qw.vintage, COALESCE(qw.lot,'') AS wine_lot,
                     w.name AS winery_name,
                     qi.slug
              FROM wine_labels wl
              JOIN qr_wines qw ON qw.id=wl.wine_id
              JOIN wineries w ON w.id=wl.winery_id
              JOIN qr_items qi ON qi.id=wl.qr_item_id AND qi.id=qw.qr_item_id
              WHERE {where}
              ORDER BY wl.id DESC
              LIMIT %s
            """, params + [limit])
            # The join on qw.qr_item_id leaves out codes whose /e/{slug} would be a 404.
            rows = cur.fetchall() or []

    if not rows:
        raise HTTPException(404, "Nessun QR da stampare con questi filtri")

    # Build PDF
    buf = io.BytesIO()
    c = pdf_canvas.Canvas(buf, pagesize=A4)
    W, H = A4

    cols, rows_per_page = 3, 4
    cell_w = (W - 2 * 12 * mm) / cols
    cell_h = (H - 2 * 12 * mm) / rows_per_page
    margin_x = 12 * mm
    margin_y = 12 * mm

    def draw_cell(ix, iy, title, qr_png):
        x = margin_x + ix * cell_w
        y = H - margin_y - (iy + 1) * cell_h
        c.setFont("Helvetica", 8)
        c.drawString(x + 3, y + cell_h - 10, title[:55])
        img = ImageReader(io.BytesIO(qr_png))
        size = min(cell_w, cell_h) - 18
        c.drawImage(img, x + (cell_w - size) / 2, y + 8, width=size, height=size, preserveAspectRatio=True, mask='auto')

    for idx, r in enumerate(rows):
        page_i = idx // (cols * rows_per_page)
        pos = idx % (cols * rows_per_page)
        ix = pos % cols
        iy = pos // cols
        if pos == 0 and idx > 0:
            c.showPage()

        slug = r["slug"]
        url = _qr_url(request, slug)
        qr_png = _qr_png_bytes(url)
        lot_txt = (r.get("lot_override") or r.get("wine_lot") or "").strip()
        title = f"{r.get('winery_name','')} · {r.get('wine_name','')} · {lot_txt}"
        draw_cell(ix, iy, title, qr_png)

    c.showPage()
    c.save()
    buf.seek(0)

    return StreamingResponse(
        buf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="qrfacile_printpack.pdf"'},
    )
