import time
from fastapi import APIRouter, Request, Form, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from psycopg.rows import dict_row

from qrfacile_app.db import pg
from qrfacile_app.auth_core import require_any_role, studio_allowed_wineries
from qrfacile_app.csrf_core import require_csrf_or_same_origin
from qrfacile_app.export_qr_ui import _admin_active_winery_id
from qrfacile_app.ui_shell import page, top_actions, pill, esc

router = APIRouter()

def now() -> int:
    return int(time.time())

def _allowed_winery_ids(user: dict, need: str = "view") -> list[int]:
    role = (user.get("role") or "").lower().strip()
    if role == "admin":
        with pg() as conn:
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute("SELECT id FROM wineries ORDER BY id")
                return [int(r["id"]) for r in (cur.fetchall() or [])]
    if role == "studio":
        return studio_allowed_wineries(int(user["id"]), need=need)
    # An owner may have more than one winery: all of them, never the first one found.
    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("SELECT id FROM wineries WHERE owner_user_id=%s ORDER BY id", (int(user["id"]),))
            return [int(r["id"]) for r in (cur.fetchall() or [])]

# The one way described to who has no winery yet, here and in the dashboard: Area Studio sends this invitation.
CONNECT_A_WINERY = "Invita la cantina da Area Studio: si collega a te quando accetta l’invito."


def _wineries(cur, ids: list[int]) -> list[dict]:
    cur.execute(
        """
        SELECT id AS winery_id, name
        FROM wineries
        WHERE id = ANY(%s)
        ORDER BY lower(name)
        """,
        (ids,),
    )
    return cur.fetchall() or []

@router.get("/app/new-wine-master", response_class=HTMLResponse)
def new_wine_master_get(request: Request, winery_id: int = 0, msg: str = "", err: str = ""):
    u = require_any_role(request, ("winery", "studio", "admin"), winery_id=winery_id or None, need="view")
    role = (u.get("role") or "").lower().strip()
    allowed_view = _allowed_winery_ids(u, need="view")
    allowed_create = _allowed_winery_ids(u, need="create")

    if not allowed_view:
        # Whoever works for a winery is not doing anything wrong: a winery must connect them first.
        helper = role == "studio"
        how_to = """
          <div class="p">Per creare un'etichetta devi essere collegato a una cantina. """ + CONNECT_A_WINERY + """</div>
          <a class="btn btn-primary" href="/studio" style="margin-top:14px">Vai ad Area Studio</a>""" if helper else ""
        return HTMLResponse(page(
            title="QRFACILE · Nuova etichetta",
            subtitle="Nuova etichetta",
            body_html=f"<div class='card'><div class='h2'>Nessuna cantina disponibile</div>{how_to}</div>",
            err="" if helper else "Nessuna cantina",
            user_email=str(u.get("email") or ""),
            role=role,
            credits=u.get("credits") if isinstance(u.get("credits"), dict) else None,
        ), status_code=200)

    # Only the wineries the save accepts, among those this person may still see.
    offered = [wid for wid in allowed_view if wid in set(allowed_create)]
    wlist = []
    # The winery asked for, or the active one of the admin, or the only one there is: never the first of several.
    chosen = int(winery_id or 0)
    if offered:
        with pg() as conn:
            with conn.cursor(row_factory=dict_row) as cur:
                wlist = _wineries(cur, offered)
                if not chosen and role == "admin":
                    chosen = _admin_active_winery_id(cur, int(u["id"])) or 0
                elif not chosen and len(offered) == 1:
                    chosen = offered[0]
    choose = "" if chosen in offered else "<option value='' selected>— Scegli la cantina —</option>"
    # The new lot starts from the winery chosen here. The owner of one winery finds it already there.
    several = bool(choose) or len(offered) > 1
    lot_href = "/app/new-wine" + ("" if choose or (role == "winery" and not several) else f"?winery_id={chosen}")
    lot_script = "" if not several else """
    <script>
      (function () {
        const winery = document.getElementById("new-master-winery");
        const lot = document.getElementById("new-master-lot");
        function follow() {
          lot.href = "/app/new-wine" + (winery.value ? "?winery_id=" + encodeURIComponent(winery.value) : "");
        }
        winery.addEventListener("change", follow);
        window.addEventListener("pageshow", follow);
      })();
    </script>
    """

    actions = top_actions(("/app/start", "Menu"), ("/app/dashboard", "Dashboard"), ("/logout", "Logout"))
    body = """
    <div class="h1" style="margin-top:14px">Nuova etichetta</div>
    <div class="note" style="margin-top:14px">Per creare una nuova etichetta chiedi alla cantina il permesso di creare.</div>
    """ if not wlist else f"""
    <div class="h1" style="margin-top:14px">Nuova etichetta</div>
    <div class="p">Crea una nuova etichetta/prodotto. I lotti verranno creati dopo.</div>

    <form class="card" method="post" action="/app/new-wine-master" style="margin-top:14px;max-width:900px">
      <label>Cantina</label>
      <select id="new-master-winery" aria-label="Cantina" name="winery_id" required>
        {choose}{''.join([f"<option value='{int(w['winery_id'])}' {'selected' if int(w['winery_id'])==chosen else ''}>{esc(w.get('name') or '')}</option>" for w in wlist])}
      </select>

      <label style="margin-top:12px">Nome etichetta/prodotto</label>
      <input aria-label="Nome etichetta/prodotto" class="input" name="name" placeholder="es. Falanghina del Sannio DOC" required>

      <div class="note" style="margin-top:12px">
        Nota: questa è la scheda etichetta/prodotto. Ogni lotto collegato genererà il proprio QR definitivo.
      </div>

      <div class="row" style="margin-top:14px">
        <button class="btn btn-primary" type="submit">Crea etichetta</button>
        <a class="btn" id="new-master-lot" href="{lot_href}">Crea subito un lotto</a>
      </div>
    </form>
    {lot_script}
    """
    return HTMLResponse(page(
        title="QRFACILE · Nuova etichetta",
        subtitle="Nuova etichetta",
        body_html=body,
        actions_html=actions,
        msg=msg,
        err=err,
        user_email=u.get("email",""),
        role=role,
        credits=None,
    ))

@router.post("/app/new-wine-master")
def new_wine_master_post(request: Request, winery_id: int = Form(...), name: str = Form(...)):
    require_csrf_or_same_origin(request)
    u = require_any_role(request, ("winery", "studio", "admin"))

    # enforce create
    require_any_role(request, ("winery", "studio", "admin"), winery_id=int(winery_id), need="create")

    nm = (name or "").strip()
    if not nm:
        return RedirectResponse(f"/app/new-wine-master?winery_id={int(winery_id)}&err=Nome%20obbligatorio", status_code=303)

    ts = now()

    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            # upsert (winery_id, lower(name))
            cur.execute(
                """
                SELECT id
                FROM wines_master
                WHERE winery_id=%s AND lower(name)=lower(%s)
                LIMIT 1
                """,
                (int(winery_id), nm),
            )
            r = cur.fetchone()
            if r:
                wine_master_id = int(r["id"])
            else:
                cur.execute(
                    """
                    INSERT INTO wines_master (winery_id, name, created_at, updated_at)
                    VALUES (%s,%s,%s,%s)
                    RETURNING id
                    """,
                    (int(winery_id), nm, ts, ts),
                )
                wine_master_id = int(cur.fetchone()["id"])
            conn.commit()

    return RedirectResponse(f"/app/new-wine?winery_id={int(winery_id)}&wine_master_id={wine_master_id}&msg=Etichetta%20creata", status_code=303)
