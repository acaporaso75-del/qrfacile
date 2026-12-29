import time
from datetime import datetime, timezone
from urllib.parse import quote

from fastapi import APIRouter, Request, Form, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from psycopg.rows import dict_row

from qrfacile_app.auth_core import require_any_role
from qrfacile_app.csrf_core import require_csrf_or_same_origin
from qrfacile_app.db import pg
from qrfacile_app.ui_shell import page, top_actions, esc
from qrfacile_app.wine_compliance_engine_ui import italian_datetime

router = APIRouter()

MAX_DELTA = 2_147_483_647  # massimo della colonna INTEGER credit_ledger.delta
REPEAT_SECONDS = 10
CREDIT_LABELS = {"wine": "QR vino", "generic": "QR link"}
ROLE_LABELS = {"winery": "Cantina", "studio": "Studio grafico", "collaborator": "Collaboratore", "admin": "Amministratore", "business": "Azienda"}
REASON_LABELS = {"admin_manual_load": "Aggiunti a mano", "admin_manual_adjust": "Tolti a mano"}


def _now_epoch() -> int:
    return int(time.time())


def _fmt_ts(ts: int | None) -> str:
    if not ts:
        return "-"
    try:
        return italian_datetime(datetime.fromtimestamp(int(ts), timezone.utc))
    except Exception:
        return "-"


def _reason_text(reason: str) -> str:
    """Il motivo salvato resta com'è: qui cambia solo come si legge."""
    code, _, note = reason.partition(":")
    return ": ".join(part for part in (REASON_LABELS.get(code, code), note) if part)


def _balances(cur, user_id: int) -> dict:
    cur.execute(
        """
        SELECT credit_type, COALESCE(SUM(delta),0) AS bal
        FROM available_credit_ledger
        WHERE user_id=%s
        GROUP BY credit_type
        """,
        (int(user_id),),
    )
    out = {"wine": 0, "generic": 0}
    for r in (cur.fetchall() or []):
        ct = (r.get("credit_type") or "").strip().lower()
        if ct:
            out[ct] = int(r.get("bal") or 0)
    return out


def _find_users(cur, q: str) -> list[dict]:
    q = (q or "").strip()
    if not q:
        return []

    if q.isdigit():
        cur.execute(
            """
            SELECT id, email, role
            FROM users
            WHERE id=%s
            ORDER BY id DESC
            LIMIT 20
            """,
            (int(q),),
        )
        return cur.fetchall() or []

    like = f"%{q.lower()}%"
    cur.execute(
        """
        SELECT id, email, role
        FROM users
        WHERE lower(email) LIKE %s
        ORDER BY id DESC
        LIMIT 20
        """,
        (like,),
    )
    return cur.fetchall() or []


def _recent_manual_entries(cur) -> list[dict]:
    cur.execute(
        """
        SELECT
          cl.user_id,
          u.email,
          u.role,
          cl.credit_type,
          cl.delta,
          cl.reason,
          cl.ref_table,
          cl.ref_id,
          cl.created_at
        FROM credit_ledger cl
        JOIN users u ON u.id = cl.user_id
        WHERE cl.reason LIKE 'admin_manual_%'
        ORDER BY cl.created_at DESC
        LIMIT 50
        """
    )
    return cur.fetchall() or []


@router.get("/admin/credits", response_class=HTMLResponse)
def admin_credits_page(request: Request, q: str = "", msg: str = "", err: str = ""):
    u = require_any_role(request, ("admin",))
    q = (q or "").strip()

    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            users = _find_users(cur, q) if q else []
            recent = _recent_manual_entries(cur)

            enriched = []
            for usr in users:
                bal = _balances(cur, int(usr["id"]))
                enriched.append({
                    **usr,
                    "bal_wine": bal.get("wine", 0),
                    "bal_generic": bal.get("generic", 0),
                })

    actions = top_actions(
        ("/admin", "Admin"),
        ("/app/dashboard", "Dashboard"),
        ("/logout", "Esci"),
    )

    search_html = f"""
    <div class="card" style="margin-top:14px">
      <div class="h2">Carica crediti manualmente</div>
      <div class="p">
        Cerca un utente per email o ID. Puoi usare questa funzione sia per prove interne
        sia per regalare crediti.
      </div>

      <form method="get" action="/admin/credits" style="margin-top:12px;display:flex;gap:10px;flex-wrap:wrap">
        <input class="input" name="q" value="{esc(q)}" placeholder="Email utente o ID..." style="min-width:320px">
        <button class="btn btn-primary" type="submit">Cerca</button>
        <a class="btn" href="/admin/credits">Svuota ricerca</a>
      </form>
    </div>
    """

    users_html = ""
    if q:
        if not enriched:
            users_html = f"""
            <div class="card" style="margin-top:14px">
              <div class="h2">Risultati</div>
              <div class="p">Nessun utente trovato per: <b>{esc(q)}</b></div>
            </div>
            """
        else:
            blocks = []
            for usr in enriched:
                blocks.append(f"""
                <div class="card" style="margin-top:14px">
                  <div class="h2">{esc(usr.get("email") or "")}</div>
                  <div class="p">
                    ID: <b>{int(usr['id'])}</b> · ruolo: <b>{esc(ROLE_LABELS.get(usr.get('role'), usr.get('role') or ''))}</b>
                  </div>

                  <div class="note" style="margin-top:10px">
                    Saldo attuale · QR vino: <b>{int(usr.get('bal_wine') or 0)}</b> · QR link: <b>{int(usr.get('bal_generic') or 0)}</b>
                  </div>

                  <form method="post" action="/admin/credits/load" style="margin-top:12px">
                    <input type="hidden" name="target_user_id" value="{int(usr['id'])}">

                    <div class="grid2">
                      <div>
                        <label>Tipo credito</label>
                        <select name="credit_type">
                          <option value="wine">QR vino</option>
                          <option value="generic">QR link</option>
                        </select>
                      </div>

                      <div>
                        <label>Quantità</label>
                        <input class="input" name="delta" value="10" placeholder="es. 10 oppure -5">
                      </div>
                    </div>

                    <div style="margin-top:12px">
                      <label>Nota interna</label>
                      <input class="input" name="note" placeholder="es. prova interna / regalo commerciale / correzione manuale">
                    </div>

                    <div class="row" style="margin-top:14px;gap:10px;flex-wrap:wrap">
                      <button class="btn btn-primary" type="submit">Salva movimento</button>
                    </div>
                  </form>
                </div>
                """)
            users_html = "".join(blocks)

    recent_rows = []
    for r in recent:
        delta = int(r.get("delta") or 0)
        sign = "+" if delta > 0 else ""
        recent_rows.append(f"""
        <tr role="row">
          <td role="cell" data-title="Data">{esc(_fmt_ts(r.get("created_at")))}</td>
          <td role="cell" data-title="Utente">{esc(r.get("email") or "")}</td>
          <td role="cell" data-title="Ruolo">{esc(ROLE_LABELS.get(r.get("role"), r.get("role") or ""))}</td>
          <td role="cell" data-title="Tipo">{esc(CREDIT_LABELS.get(r.get("credit_type"), r.get("credit_type") or ""))}</td>
          <td role="cell" data-title="Quantità"><b>{sign}{delta}</b></td>
          <td role="cell" data-title="Motivo">{esc(_reason_text(r.get("reason") or ""))}</td>
          <td role="cell" data-title="ID admin">{esc(str(r.get("ref_id") or "-"))}</td>
        </tr>
        """)

    recent_html = f"""
    <style>
      .creditTable td{{overflow-wrap:anywhere}}
      /* Sotto i 1300 px sette colonne non ci stanno: un riquadro per movimento, niente scorrimento di lato. */
      @media(max-width:1300px){{
        .creditTable,.creditTable tbody,.creditTable tr,.creditTable td{{display:block}}.creditTable thead{{display:none}}
        .creditTable tr{{border:1px solid var(--line);border-radius:14px;padding:6px 12px;margin-top:12px}}
        .creditTable td{{border:0;padding:7px 0}}
        .creditTable td[data-title]{{display:grid;grid-template-columns:90px minmax(0,1fr);gap:10px}}
        .creditTable td[data-title]::before{{content:attr(data-title);font-size:12px;font-weight:800;color:var(--muted)}}
      }}
    </style>
    <div class="card" style="margin-top:14px">
      <div class="h2">Ultimi movimenti manuali</div>
      <div style="margin-top:12px;overflow:auto">
        <table class="creditTable" role="table">
          <thead>
            <tr>
              <th>Data</th>
              <th>Utente</th>
              <th>Ruolo</th>
              <th>Tipo</th>
              <th>Quantità</th>
              <th>Motivo</th>
              <th>ID admin</th>
            </tr>
          </thead>
          <tbody>
            {''.join(recent_rows) if recent_rows else "<tr><td colspan='7' class='muted'>Nessun movimento manuale.</td></tr>"}
          </tbody>
        </table>
      </div>
    </div>
    """

    body = f"""
    <div class="h1" style="margin-top:14px">Crediti manuali</div>
    <div class="p">Per prove interne, regali e correzioni a mano.</div>

    {search_html}
    {users_html}
    {recent_html}
    """

    return HTMLResponse(page(
        title="QRFACILE · Crediti manuali",
        subtitle="Admin · Crediti manuali",
        body_html=body,
        actions_html=actions,
        msg=msg,
        err=err,
        user_email=u.get("email", ""),
        role="admin",
        credits=None,
    ))


@router.post("/admin/credits/load")
def admin_credits_load(
    request: Request,
    target_user_id: int = Form(...),
    credit_type: str = Form(...),
    delta: str = Form(...),
    note: str = Form(""),
):
    require_csrf_or_same_origin(request)
    u = require_any_role(request, ("admin",))
    admin_id = int(u["id"])

    credit_type = (credit_type or "").strip().lower()
    if credit_type not in ("wine", "generic"):
        raise HTTPException(400, "Tipo credito non valido")

    try:
        delta_int = int(str(delta).strip())
    except Exception:
        raise HTTPException(400, "Quantità non valida")

    if abs(delta_int) > MAX_DELTA:
        raise HTTPException(400, "Quantità non valida")
    if delta_int == 0:
        raise HTTPException(400, "La quantità non può essere zero")

    note = (note or "").strip()[:250]
    reason = "admin_manual_load" if delta_int > 0 else "admin_manual_adjust"
    if note:
        reason = f"{reason}:{note}"

    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("SELECT id, email FROM users WHERE id=%s LIMIT 1", (int(target_user_id),))
            tgt = cur.fetchone()
            if not tgt:
                raise HTTPException(404, "Utente non trovato")

            # Un doppio clic manda due volte lo stesso modulo: il secondo non aggiunge altri crediti.
            cur.execute("SELECT pg_advisory_xact_lock(hashtext('admin-credits'), %s)", (admin_id,))
            cur.execute(
                """
                SELECT 1 FROM credit_ledger
                WHERE user_id=%s AND credit_type=%s AND delta=%s AND reason=%s
                  AND ref_table='admin_manual' AND ref_id=%s AND created_at >= %s
                LIMIT 1
                """,
                (int(target_user_id), credit_type, delta_int, reason, admin_id, _now_epoch() - REPEAT_SECONDS),
            )
            if cur.fetchone():
                return RedirectResponse(
                    f"/admin/credits?q={int(target_user_id)}"
                    "&msg=Movimento%20gi%C3%A0%20salvato%20poco%20fa%3A%20non%20%C3%A8%20stato%20ripetuto",
                    status_code=303,
                )

            if delta_int < 0:
                # Stesso blocco del trigger sui crediti: il saldo letto qui resta vero fino al salvataggio.
                cur.execute("SELECT pg_advisory_xact_lock(72825, hashtext(%s))", (str(int(target_user_id)),))
                available = _balances(cur, int(target_user_id))[credit_type]
                if available < -delta_int:
                    err = (f"Non puoi togliere {-delta_int} crediti {CREDIT_LABELS[credit_type]} (disponibili: {available}). "
                           "Nessun movimento salvato.")
                    return RedirectResponse(f"/admin/credits?q={int(target_user_id)}&err={quote(err)}", status_code=303)

            cur.execute(
                """
                INSERT INTO credit_ledger
                  (user_id, credit_type, delta, reason, ref_table, ref_id, created_at)
                VALUES
                  (%s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    int(target_user_id),
                    credit_type,
                    delta_int,
                    reason,
                    "admin_manual",
                    admin_id,
                    _now_epoch(),
                ),
            )
            conn.commit()

    return RedirectResponse(
        f"/admin/credits?q={int(target_user_id)}&msg=Movimento%20salvato",
        status_code=303,
    )
