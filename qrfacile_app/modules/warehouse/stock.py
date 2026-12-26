"""Private, append-only stock ledger. Quantities are whole units."""
import re
import secrets
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse
from psycopg.rows import dict_row
from starlette.concurrency import run_in_threadpool

from qrfacile_app.csrf_core import csrf_input
from qrfacile_app.db import pg
from qrfacile_app.modules.private_editor import checked_fields
from qrfacile_app.modules.warehouse.app_ui import EDITOR, ROOT
from qrfacile_app.ui_shell import esc

router = APIRouter(prefix=ROOT)
ROME = ZoneInfo("Europe/Rome")


def item(cur, uid, item_id, *, lock=False):
    sql = """SELECT id, title FROM qr_items WHERE id=%s AND owner_user_id=%s
             AND module='warehouse' AND qr_type='warehouse' AND status='attiva'"""
    cur.execute(sql + (" FOR UPDATE" if lock else ""), (item_id, uid))
    row = cur.fetchone()
    if not row:
        raise HTTPException(404, "Articolo non disponibile.")
    return row


def balance(cur, item_id):
    cur.execute("SELECT coalesce(sum(delta),0) AS qty FROM warehouse_movements WHERE item_id=%s", (item_id,))
    return int(cur.fetchone()["qty"])


@router.get("/{draft_id}/stock")
def ledger(request: Request, draft_id: int):
    user = EDITOR.owner(request)
    with pg() as conn, conn.cursor(row_factory=dict_row) as cur:
        record = item(cur, user["id"], draft_id)
        qty = balance(cur, draft_id)
        cur.execute("""SELECT delta, note, entered_at FROM warehouse_movements
                       WHERE item_id=%s ORDER BY id DESC LIMIT 50""", (draft_id,))
        rows = "".join(
            f'<li><b>{r["delta"]:+d}</b> · {r["entered_at"].astimezone(ROME):%d/%m/%Y %H:%M} '
            f'{esc(r["note"])}</li>' for r in cur.fetchall()
        )
    path = f"{ROOT}/{draft_id}"
    return EDITOR.render(user, "Giacenza", f"""
        <section class="card"><a href="{path}">← Scheda articolo</a>
        <h2>{esc(record["title"])}</h2><p>Giacenza attuale <strong>{qty}</strong> unità</p>
        <form action="{path}/stock" method="post" class="vertical-form">
          {csrf_input(request)}<input type="hidden" name="operation" value="{secrets.token_hex(16)}">
          <label>Movimento<select name="direction" required>
          <option value="in">Carico</option><option value="out">Scarico</option></select></label>
          <label>Unità<input type="number" min="1" max="9999999" name="qty" required></label>
          <label>Causale<input name="note" maxlength="160" required></label>
          <button type="submit" class="btn btn-primary">Registra movimento</button>
        </form></section><section class="card"><h2>Ultimi 50 movimenti</h2>
        <ul>{rows or "<li>Nessun movimento.</li>"}</ul></section>""")


def record_movement(uid, item_id, fields):
    op = fields.get("operation", "")
    qty = fields.get("qty", "")
    direction = fields.get("direction")
    note = " ".join(fields.get("note", "").split())
    if (not re.fullmatch("[a-f0-9]{32}", op) or direction not in ("in", "out")
            or not re.fullmatch("[1-9][0-9]{0,6}", qty) or not 1 <= len(note) <= 160 or "\x00" in note):
        raise HTTPException(422, "Controlla quantità e causale.")
    delta = int(qty) * (1 if direction == "in" else -1)
    with pg() as conn, conn.cursor(row_factory=dict_row) as cur:
        item(cur, uid, item_id, lock=True)
        cur.execute("SELECT delta, note FROM warehouse_movements WHERE item_id=%s AND operation=%s", (item_id, op))
        prior = cur.fetchone()
        if prior:
            if prior["delta"] != delta or prior["note"] != note:
                raise HTTPException(409, "Movimento già registrato. Riapri la scheda.")
            return
        if delta < 0 and balance(cur, item_id) + delta < 0:
            raise HTTPException(409, "Quantità superiore alla giacenza disponibile.")
        cur.execute("""INSERT INTO warehouse_movements(item_id, operation, delta, note, actor_id)
                       VALUES (%s,%s,%s,%s,%s)""", (item_id, op, delta, note, uid))


@router.post("/{draft_id}/stock")
async def movement(request: Request, draft_id: int):
    user = await run_in_threadpool(EDITOR.owner, request)
    fields = await checked_fields(request)
    await run_in_threadpool(record_movement, user["id"], draft_id, fields)
    return RedirectResponse(f"{ROOT}/{draft_id}/stock", status_code=303)
