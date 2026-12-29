from fastapi import APIRouter, Request, Form, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from psycopg.rows import dict_row

from qrfacile_app.auth import require_any_role
from qrfacile_app.csrf_core import require_csrf_or_same_origin
from qrfacile_app.db import pg
from qrfacile_app.ui_shell import page, esc, logout_form, pill

router = APIRouter()


MIN_PAYOUT = 200.0


def _euro(amount) -> str:
    """L'importo come si scrive in Italia: 1234.5 diventa 1.234,50€."""
    return f"{amount:,.2f}€".translate(str.maketrans(",.", ".,"))


def _balances(cur, user_id: int) -> dict:
    cur.execute("""
        SELECT
          SUM(CASE WHEN status='maturing' THEN amount_eur ELSE 0 END) AS maturing,
          SUM(CASE WHEN status='available' THEN amount_eur ELSE 0 END) AS available,
          SUM(CASE WHEN status='requested' THEN amount_eur ELSE 0 END) AS requested,
          SUM(CASE WHEN status='paid' THEN amount_eur ELSE 0 END) AS paid
        FROM commission_ledger
        WHERE studio_user_id=%s
    """, (int(user_id),))
    r = cur.fetchone() or {}
    return {
        "maturing": float(r.get("maturing") or 0),
        "available": float(r.get("available") or 0),
        "requested": float(r.get("requested") or 0),
        "paid": float(r.get("paid") or 0),
    }


def _credits(cur, user_id: int) -> dict:
    cur.execute("""
        SELECT credit_type, COALESCE(SUM(delta),0) AS bal
        FROM available_credit_ledger
        WHERE user_id=%s
        GROUP BY credit_type
    """, (int(user_id),))
    out = {"wine": 0, "generic": 0}
    for r in (cur.fetchall() or []):
        out[r["credit_type"]] = int(r["bal"])
    return out


@router.get("/studio/commissions", response_class=HTMLResponse)
def studio_commissions(request: Request, msg: str = "", err: str = ""):
    u = require_any_role(request, ("studio",))
    uid = int(u["id"])
    email = u.get("email") or ""

    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            balances = _balances(cur, uid)
            credits = _credits(cur, uid)

    actions = f"""
        <a class="btn" href="/app/start">Menu</a>
        {logout_form("Esci")}
    """

    summary = f"""
    <div class="card" style="margin-top:14px">
        <div class="h2">Riepilogo Commissioni</div>

        <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,160px),1fr));gap:14px;margin-top:14px">

            <div class="card">
                {pill("In maturazione")}
                <div style="font-size:22px;font-weight:900;margin-top:10px">
                    {_euro(balances["maturing"])}
                </div>
            </div>

            <div class="card">
                {pill("Disponibile","green")}
                <div style="font-size:22px;font-weight:900;margin-top:10px">
                    {_euro(balances["available"])}
                </div>
            </div>

            <div class="card">
                {pill("Richiesto")}
                <div style="font-size:22px;font-weight:900;margin-top:10px">
                    {_euro(balances["requested"])}
                </div>
            </div>

            <div class="card">
                {pill("Pagato")}
                <div style="font-size:22px;font-weight:900;margin-top:10px">
                    {_euro(balances["paid"])}
                </div>
            </div>

        </div>
    </div>
    """

    payout_section = ""

    if balances["available"] >= MIN_PAYOUT:
        payout_section = f"""
        <div class="card" style="margin-top:14px">
            <div class="h2">Richiedi pagamento</div>
            <div class="p">Importo disponibile: <b>{_euro(balances["available"])}</b></div>

            <form method="post" action="/studio/request-payout" style="margin-top:14px">
                <label>IBAN</label>
                <input aria-label="IBAN" class="input" name="iban" required>

                <label>Beneficiario</label>
                <input aria-label="Beneficiario" class="input" name="beneficiary" required>

                <div style="margin-top:14px">
                    <button class="btn btn-primary" type="submit">
                        Richiedi pagamento
                    </button>
                </div>
            </form>
        </div>
        """
    else:
        payout_section = f"""
        <div class="card" style="margin-top:14px">
            <div class="h2">Richiedi pagamento</div>
            <div class="p">Importo minimo: {MIN_PAYOUT:.0f}€</div>
            <div class="note" style="margin-top:12px">
                Soglia non raggiunta
            </div>
        </div>
        """

    body = summary + payout_section

    return HTMLResponse(page(
        title="QRFACILE",
        subtitle="Commissioni Studio",
        body_html=body,
        actions_html=actions,
        msg=msg,
        err=err,
        user_email=email,
        role="studio",
        credits=credits,
    ))


@router.post("/studio/request-payout")
def request_payout(
    request: Request,
    iban: str = Form(...),
    beneficiary: str = Form(...),
):
    require_csrf_or_same_origin(request)
    u = require_any_role(request, ("studio",))
    uid = int(u["id"])

    iban = (iban or "").strip()
    beneficiary = (beneficiary or "").strip()

    if not iban or not beneficiary:
        return RedirectResponse(
            "/studio/commissions?err=Dati%20non%20validi",
            status_code=303
        )

    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            # La richiesta nasce per prima, cosi' le commissioni ne portano il numero; il suo importo
            # e' la somma delle righe spostate, scritta subito dopo nella stessa transazione.
            cur.execute("""
                INSERT INTO payout_requests
                  (studio_user_id, amount_eur, iban, beneficiary, status)
                VALUES (%s,%s,%s,%s,'requested')
                RETURNING id
            """, (uid, MIN_PAYOUT, iban, beneficiary))
            payout_id = cur.fetchone()["id"]

            cur.execute("""
                UPDATE commission_ledger
                SET status='requested', payout_request_id=%s
                WHERE studio_user_id=%s AND status='available'
                RETURNING amount_eur
            """, (payout_id, uid))
            available = sum(r["amount_eur"] or 0 for r in cur.fetchall())

            if available < MIN_PAYOUT:
                conn.rollback()
                return RedirectResponse(
                    "/studio/commissions?err=Soglia%20non%20raggiunta",
                    status_code=303
                )

            cur.execute("UPDATE payout_requests SET amount_eur=%s WHERE id=%s", (available, payout_id))

            conn.commit()

    return RedirectResponse(
        "/studio/commissions?msg=Richiesta%20inviata",
        status_code=303
    )
