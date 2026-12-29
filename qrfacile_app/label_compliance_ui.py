from datetime import datetime
from typing import Set

from fastapi import APIRouter, Request, HTTPException
from fastapi.responses import HTMLResponse
from psycopg.rows import dict_row

from qrfacile_app.db import pg
from qrfacile_app.auth import require_any_role
from qrfacile_app import ui
from qrfacile_app.g6_parole import label_type_name, language_words
from qrfacile_app.module_plans import ROME
from qrfacile_app.services.collaboration_access import require_label_permission
from qrfacile_app.ui_shell import logout_form

router = APIRouter()


def _fmt_ts(ts: int | None) -> str:
    if not ts:
        return "-"
    try:
        return datetime.fromtimestamp(int(ts), ROME).strftime("%d/%m/%Y alle %H:%M")
    except Exception:
        return "-"


def _cols(cur, table: str) -> Set[str]:
    cur.execute(
        """
        SELECT column_name
        FROM information_schema.columns
        WHERE table_schema='public' AND table_name=%s
        """,
        (table,),
    )
    return {r["column_name"] for r in (cur.fetchall() or [])}


def _load_label(cur, label_id: int) -> dict:
    cur.execute("""
      SELECT
        wl.id AS label_id,
        wl.winery_id,
        wl.wine_id,
        wl.label_type,
        wl.language,
        wl.updated_at,
        qw.wine_name,
        qw.vintage,
        qw.lot AS wine_lot,
        w.name AS winery_name,
        w.owner_user_id
      FROM wine_labels wl
      JOIN qr_wines qw ON qw.id = wl.wine_id
      JOIN wineries w ON w.id = wl.winery_id
      WHERE wl.id=%s
      LIMIT 1
    """, (int(label_id),))
    r = cur.fetchone()
    if not r:
        raise HTTPException(404, "Etichetta non trovata")
    return r


@router.get("/app/label/{label_id}/compliance", response_class=HTMLResponse)
def label_compliance_page(request: Request, label_id: int):
    user = require_any_role(request, ("winery", "studio", "admin"))
    require_label_permission(user, int(label_id), "view")

    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            label = _load_label(cur, int(label_id))

            # ------------ nutrition ------------
            nut = {}
            try:
                ncols = _cols(cur, "label_nutrition")
                if "label_id" in ncols:
                    fields = [f for f in [
                        "energy_kj", "energy_kcal", "fat", "saturates", "carbs", "sugars", "protein", "salt", "updated_at"
                    ] if f in ncols]
                    if fields:
                        cur.execute(
                            f"SELECT {', '.join(fields)} FROM label_nutrition WHERE label_id=%s LIMIT 1",
                            (int(label_id),),
                        )
                        nut = cur.fetchone() or {}
            except Exception:
                nut = {}

            # ------------ ingredients (NO custom_text) ------------
            ingredients = []
            try:
                icols = _cols(cur, "label_ingredients")
                if "label_id" in icols and "ingredient_id" in icols:
                    cur.execute("""
                      SELECT im.name AS name
                      FROM label_ingredients li
                      JOIN ingredients_master im ON im.id = li.ingredient_id
                      WHERE li.label_id=%s
                      ORDER BY im.name
                      LIMIT 400
                    """, (int(label_id),))
                    ingredients = [r["name"] for r in (cur.fetchall() or []) if r.get("name")]
            except Exception:
                ingredients = []

            # ------------ allergens (try custom_text only if exists) ------------
            allergens = []
            try:
                acols = _cols(cur, "label_allergens")
                if "label_id" in acols:
                    has_custom = "custom_text" in acols
                    has_id = "allergen_id" in acols
                    if has_id and has_custom:
                        cur.execute("""
                          SELECT COALESCE(am.name, la.custom_text) AS name
                          FROM label_allergens la
                          LEFT JOIN allergens_master am ON am.id = la.allergen_id
                          WHERE la.label_id=%s
                          ORDER BY am.name NULLS LAST, la.custom_text NULLS LAST
                          LIMIT 300
                        """, (int(label_id),))
                    elif has_id:
                        cur.execute("""
                          SELECT am.name AS name
                          FROM label_allergens la
                          JOIN allergens_master am ON am.id = la.allergen_id
                          WHERE la.label_id=%s
                          ORDER BY am.name
                          LIMIT 300
                        """, (int(label_id),))
                    elif has_custom:
                        cur.execute("""
                          SELECT la.custom_text AS name
                          FROM label_allergens la
                          WHERE la.label_id=%s
                          ORDER BY la.custom_text
                          LIMIT 300
                        """, (int(label_id),))
                    else:
                        cur.execute("SELECT NULL AS name WHERE 1=0")
                    allergens = [r["name"] for r in (cur.fetchall() or []) if r.get("name")]
            except Exception:
                allergens = []

            # ------------ recycle (label_recycle_items) ------------
            recycle = []
            try:
                rcols = _cols(cur, "label_recycle_items")
                if "label_id" in rcols:
                    fields = [f for f in ["component", "product", "code", "extra_code", "note", "updated_at"] if f in rcols]
                    if not fields:
                        fields = ["component", "code"]
                    cur.execute(
                        f"SELECT {', '.join(fields)} FROM label_recycle_items WHERE label_id=%s ORDER BY component LIMIT 80",
                        (int(label_id),),
                    )
                    recycle = cur.fetchall() or []
            except Exception:
                recycle = []

    def cell(v) -> str:
        return ui.esc("" if v is None else str(v))

    winery_name = label.get("winery_name") or "-"
    wine_name = label.get("wine_name") or "-"
    updated = int(label.get("updated_at") or 0)
    details = " · ".join(ui.esc(text) for text in (
        winery_name, wine_name, label_type_name(label.get("label_type")), language_words(label.get("language")),
        f"aggiornata il {_fmt_ts(updated)}" if updated else "") if text)

    def section(title: str, content: str) -> str:
        return f"""
  <div class="card" style="margin-top:14px">
    <div class="section-title">{title}</div>
    {content}
  </div>"""

    # Only what is really written on the label: a missing value says nothing, because the mandatory data belong to the lot.
    values = [
        (name, f"{cell(nut[key])} {unit}")
        for key, name, unit in (
            ("energy_kj", "Energia", "kJ"), ("energy_kcal", "Energia", "kcal"), ("fat", "Grassi", "g"), ("saturates", "Saturi", "g"),
            ("carbs", "Carboidrati", "g"), ("sugars", "Zuccheri", "g"), ("protein", "Proteine", "g"), ("salt", "Sale", "g"),
        )
        if nut.get(key) is not None
    ]
    if nut.get("energy_kj") is not None and nut.get("energy_kcal") is not None:
        values[:2] = [("Energia", " / ".join(text for _name, text in values[:2]))]
    if values and nut.get("updated_at"):
        values.append(("Aggiornato", cell(_fmt_ts(int(nut["updated_at"])))))

    old_html = ""
    if values:
        boxes = "".join(f'<div class="card"><b>{name}</b><div class="muted">{text}</div></div>' for name, text in values)
        old_html += section("Valori nutrizionali", f'<div class="grid" style="margin-top:10px">{boxes}</div>')
    if ingredients:
        old_html += section("Ingredienti", f'<div class="p">{", ".join(ui.esc(x) for x in ingredients)}</div>')
    if allergens:
        old_html += section("Allergeni", f'<div class="p">{", ".join(ui.esc(x) for x in allergens)}</div>')
    if recycle:
        rec_rows = "".join(f"""
        <tr>
          <td>{cell(r.get("component"))}</td>
          <td>{cell(r.get("product"))}</td>
          <td><b>{cell(r.get("code"))}</b></td>
          <td>{cell(r.get("extra_code"))}</td>
          <td>{cell(r.get("note"))}</td>
        </tr>""" for r in recycle)
        old_html += section("Riciclabilità", f"""<div style="overflow-x:auto"><table>
      <thead>
        <tr>
          <th>Componente</th><th>Prodotto</th><th>Codice</th><th>Extra</th><th>Note</th>
        </tr>
      </thead>
      <tbody>{rec_rows}
      </tbody>
    </table></div>""")

    old_note = (
        '<div class="p">Qui sotto trovi solo i dati salvati in passato su questa etichetta: potrebbero non essere tutti.</div>'
        if old_html else ""
    )
    data_html = f"""<div class="card" style="margin-top:14px">
    <div class="p">I dati obbligatori si scrivono una volta sola, nel lotto, e valgono per tutte le sue etichette.</div>
    {old_note}
    <a class="btn btn-primary" style="margin-top:14px" href="/app/wine/{int(label['wine_id'])}/compliance">Apri i dati obbligatori</a>
  </div>{old_html}"""

    html_out = f"""<!doctype html>
<html lang="it">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Dati dell’etichetta #{int(label_id)}</title>
<link rel="stylesheet" href="/static/app.css">
<style>
table{{width:100%;border-collapse:separate;border-spacing:0 10px}}
th{{text-align:left;color:var(--muted);font-size:12px}}
td{{background:rgba(255,255,255,.92);border:1px solid var(--line);padding:10px;border-left:none}}
td:first-child{{border-left:1px solid var(--line);border-top-left-radius:12px;border-bottom-left-radius:12px}}
td:last-child{{border-top-right-radius:12px;border-bottom-right-radius:12px}}
.grid{{display:grid;grid-template-columns:repeat(4,1fr);gap:10px}}
@media (max-width:900px){{.grid{{grid-template-columns:repeat(2,1fr)}}}}
</style>
</head>
<body>
<div class="container">

  <div class="topbar">
    <div class="brand">
      <div class="brand-dot"></div>
      <div>
        <div class="brand-title">QRFACILE</div>
        <div class="brand-sub">Etichetta · Dati</div>
      </div>
    </div>
    <div style="display:flex;gap:10px;flex-wrap:wrap">
      <a class="pill" href="/app/label/{int(label_id)}">← Etichetta</a>
      <a class="pill" href="/app/labels/search">Ricerca avanzata</a>
      {logout_form("Logout", "pill")}
    </div>
  </div>

  <div class="h1">Dati dell’etichetta #{int(label_id)}</div>
  <div class="p">{details}</div>

  {data_html}

</div>
</body>
</html>
"""
    return HTMLResponse(html_out)
