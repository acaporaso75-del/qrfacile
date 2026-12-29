from urllib.parse import quote

from fastapi import APIRouter, Request, Form, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from psycopg.rows import dict_row

from qrfacile_app.auth import require_any_role
from qrfacile_app.csrf_core import require_csrf_or_same_origin
from qrfacile_app.db import pg
from qrfacile_app.modules.admin_ui import readable_time
from qrfacile_app.studio_payout_ui import _euro
from qrfacile_app.ui_shell import page, top_actions, esc
from qrfacile_app.ui_layout import pill

router = APIRouter()

NOT_MATCHING = "Le commissioni di questa richiesta non danno il suo importo: non è cambiato nulla, serve un controllo"


def _same_total(commissions, payout) -> bool:
    """Le commissioni collegate danno, al centesimo, l'importo della richiesta."""
    total = sum(r["amount_eur"] or 0 for r in commissions)
    return round(float(total), 2) == round(float(payout["amount_eur"] or 0), 2)


def _is_admin(user: dict) -> bool:
    return (user.get("role") or "").lower().strip() == "admin"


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


def _pill_status(st: str) -> str:
    s = (st or "").lower()
    if s == "paid":
        return pill("Pagata", "green")
    if s == "requested":
        return pill("In attesa", "warn")
    if s == "rejected":
        return pill("Rifiutata", "muted")
    return pill(s.upper() or "—", "muted")


@router.get("/admin/payouts", response_class=HTMLResponse)
def admin_payouts(request: Request, status: str = "requested", msg: str = "", err: str = ""):
    user = require_any_role(request, ("admin", "studio", "winery"))
    if not _is_admin(user):
        raise HTTPException(403, "Forbidden")

    uid = int(user["id"])
    status = (status or "requested").strip().lower()
    if status not in ("requested", "paid", "rejected", "all"):
        status = "requested"

    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            balances = _balances(cur, uid)

            if status == "all":
                cur.execute("""
                    SELECT pr.*, u.email AS studio_email
                    FROM payout_requests pr
                    JOIN users u ON u.id = pr.studio_user_id
                    ORDER BY pr.id DESC
                    LIMIT 300
                """)
            else:
                cur.execute("""
                    SELECT pr.*, u.email AS studio_email
                    FROM payout_requests pr
                    JOIN users u ON u.id = pr.studio_user_id
                    WHERE lower(pr.status)=lower(%s)
                    ORDER BY pr.id DESC
                    LIMIT 300
                """, (status,))
            rows = cur.fetchall() or []

    actions = (
        pill(f"QR vino: {balances.get('wine',0)}", "green")
        + " "
        + pill(f"QR link: {balances.get('generic',0)}")
        + " "
        + top_actions(("/admin", "Admin"), ("/app/dashboard", "Dashboard"), ("/logout", "Esci"))
    )

    filters = f"""
    <div class="card" style="margin-top:14px">
      <div class="row">
        <a class="pill" href="/admin/payouts?status=requested">In attesa</a>
        <a class="pill" href="/admin/payouts?status=paid">Pagate</a>
        <a class="pill" href="/admin/payouts?status=rejected">Rifiutate</a>
        <a class="pill" href="/admin/payouts?status=all">Tutte</a>
      </div>
      <div class="note" style="margin-top:12px">
        Controlla il bonifico, scrivi il CRO (il suo numero di riferimento) e premi <b>Segna pagato</b>.
      </div>
    </div>
    """

    cards = []
    for r in rows:
        pid = int(r["id"])
        st = (r.get("status") or "")
        admin_note = r.get("admin_note") or ""
        facts = [
            ("Importo", f"<b>{_euro(r.get('amount_eur') or 0)}</b>"),
            ("IBAN", f"<span class='mono'>{esc(r.get('iban') or '-')}</span>"),
            ("Beneficiario", esc(r.get("beneficiary") or "-")),
            ("Richiesta il", esc(readable_time(r.get("requested_at")))),
            ("Pagata il", esc(readable_time(r.get("paid_at")))),
        ]

        actions_html = ""
        if st.lower() == "requested":
            actions_html = f"""
            <div class="payoutActions">
              <form method="post" action="/admin/payouts/{pid}/mark-paid">
                <label for="paid-note-{pid}">CRO / riferimento bonifico</label>
                <input class="input" id="paid-note-{pid}" name="note" value="{esc(admin_note)}">
                <button class="btn btn-primary" type="submit">Segna pagato</button>
              </form>
              <form method="post" action="/admin/payouts/{pid}/reject">
                <label for="reject-note-{pid}">Motivo rifiuto</label>
                <input class="input" id="reject-note-{pid}" name="note">
                <button class="btn" type="submit">Rifiuta</button>
              </form>
            </div>
            """

        cards.append(f"""
        <article class="card payoutCard">
          <div class="row" style="justify-content:space-between;align-items:center">
            <strong>Richiesta n. {pid}</strong>
            {_pill_status(st)}
          </div>
          <div class="muted">Studio n. {int(r["studio_user_id"])} · {esc(r.get("studio_email") or "-")}</div>
          <dl>{"".join(f"<div><dt>{name}</dt><dd>{value}</dd></div>" for name, value in facts)}</dl>
          {actions_html}
        </article>
        """)

    list_html = "".join(cards) or "<div class='card' style='margin-top:14px'><div class='note'>Nessuna richiesta</div></div>"
    style = """
    <style>
      .payoutCard{ margin-top:14px; overflow-wrap:anywhere; }
      .payoutCard dl{ display:grid; grid-template-columns:repeat(auto-fit,minmax(150px,1fr)); gap:12px; margin:14px 0 0; }
      .payoutCard dt{ font-size:12px; font-weight:850; color:rgba(15,23,42,.70); }
      .payoutCard dd{ margin:3px 0 0; }
      .payoutActions{ display:grid; grid-template-columns:repeat(auto-fit,minmax(min(100%,280px),1fr)); gap:18px;
        margin-top:16px; padding-top:14px; border-top:1px solid var(--line); }
      .payoutActions .input{ width:100%; margin:6px 0 10px; }
    </style>
    """

    body = f"""
    <div class="h1" style="margin-top:14px">Admin · Pagamenti agli studi</div>
    <div class="p">Richieste di pagamento degli studi: segnale come pagate o rifiutale. Le vede solo l'amministratore.</div>
    {filters}
    {list_html}
    {style}
    """

    return HTMLResponse(page(
        title="QRFACILE · Pagamenti agli studi",
        subtitle="Admin · Pagamenti agli studi",
        body_html=body,
        actions_html=actions,
        msg=msg,
        err=err,
        user_email=user.get("email", ""),
        role="admin",
        credits=balances,
    ))


@router.post("/admin/payouts/{payout_id}/mark-paid")
def admin_mark_paid(request: Request, payout_id: int, note: str = Form("")):
    require_csrf_or_same_origin(request)
    user = require_any_role(request, ("admin", "studio", "winery"))
    if not _is_admin(user):
        raise HTTPException(403, "Forbidden")

    note = (note or "").strip()[:200]

    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("SELECT * FROM payout_requests WHERE id=%s FOR UPDATE", (int(payout_id),))
            pr = cur.fetchone()
            if not pr or (pr.get("status") or "").lower() != "requested":
                return RedirectResponse("/admin/payouts?err=Stato%20non%20valido", status_code=303)

            cur.execute("""
                UPDATE payout_requests
                SET status='paid',
                    paid_at=NOW(),
                    decided_at=NOW(),
                    admin_note=%s
                WHERE id=%s
            """, (note, int(payout_id)))

            cur.execute("""
                UPDATE commission_ledger
                SET status='paid'
                WHERE payout_request_id=%s AND status='requested'
                RETURNING amount_eur
            """, (int(payout_id),))
            if not _same_total(cur.fetchall(), pr):
                conn.rollback()
                return RedirectResponse("/admin/payouts?err=" + quote(NOT_MATCHING), status_code=303)

            conn.commit()

    return RedirectResponse("/admin/payouts?msg=Richiesta%20segnata%20come%20pagata", status_code=303)


@router.post("/admin/payouts/{payout_id}/reject")
def admin_reject(request: Request, payout_id: int, note: str = Form("")):
    require_csrf_or_same_origin(request)
    user = require_any_role(request, ("admin", "studio", "winery"))
    if not _is_admin(user):
        raise HTTPException(403, "Forbidden")

    note = (note or "").strip()[:200]

    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("SELECT * FROM payout_requests WHERE id=%s FOR UPDATE", (int(payout_id),))
            pr = cur.fetchone()
            if not pr or (pr.get("status") or "").lower() != "requested":
                return RedirectResponse("/admin/payouts?err=Stato%20non%20valido", status_code=303)

            cur.execute("""
                UPDATE payout_requests
                SET status='rejected',
                    decided_at=NOW(),
                    admin_note=%s
                WHERE id=%s
            """, (note, int(payout_id)))

            cur.execute("""
                UPDATE commission_ledger
                SET status='available', payout_request_id=NULL
                WHERE payout_request_id=%s AND status='requested'
                RETURNING amount_eur
            """, (int(payout_id),))
            if not _same_total(cur.fetchall(), pr):
                conn.rollback()
                return RedirectResponse("/admin/payouts?err=" + quote(NOT_MATCHING), status_code=303)

            conn.commit()

    return RedirectResponse("/admin/payouts?msg=Richiesta%20rifiutata", status_code=303)
