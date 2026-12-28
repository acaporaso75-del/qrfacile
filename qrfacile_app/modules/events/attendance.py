"""Invitations without visitor profiles. One confirmation per issued code."""
import base64
import hashlib
import re
import secrets

from fastapi import APIRouter, HTTPException, Request
from psycopg.rows import dict_row
from starlette.concurrency import run_in_threadpool

from qrfacile_app.csrf_core import csrf_input
from qrfacile_app.db import pg
from qrfacile_app.modules.content_types.page import public_page
from qrfacile_app.modules.drafts import valid_module_slug
from qrfacile_app.modules.events.app_ui import DRAFTS, EDITOR, PROGRAM, ROOT
from qrfacile_app.modules.private_editor import checked_fields
from qrfacile_app.ui_shell import esc

router = APIRouter()


def fingerprint(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def invitation_codes(draft_id, operation, count):
    """Codes tied to one opened form: sending it twice issues, and shows, the same codes."""
    if not re.fullmatch("[a-f0-9]{32}", operation):
        return [secrets.token_urlsafe(16) for _ in range(count)]
    return [base64.urlsafe_b64encode(hashlib.sha256(f"invite:{draft_id}:{operation}:{n}".encode()).digest()[:16])
            .decode().rstrip("=") for n in range(count)]


def organizer(request, user, draft_id, count=0, operation=""):
    with pg() as conn, conn.cursor(row_factory=dict_row) as cur:
        event = DRAFTS.get_for_publication(cur, user["id"], draft_id)
        if not event or event["status"] != "attiva":
            raise HTTPException(404)
        if not DRAFTS.content(event).get("invites"):
            raise HTTPException(409, "Abilita le conferme sulla scheda del programma e salva.")
        codes = invitation_codes(draft_id, operation, count)
        if codes:
            cur.execute("""SELECT 1 FROM event_passes WHERE event_id=%s AND digest=ANY(%s)
                           AND issued_at < now() - interval '1 minute' LIMIT 1""",
                        (draft_id, [fingerprint(code) for code in codes]))
            if cur.fetchone():  # An old page sent again later asks for new invitations.
                codes = invitation_codes(draft_id, "", count)
            cur.execute("SELECT count(*) AS n FROM event_passes WHERE event_id=%s AND digest <> ALL(%s)",
                        (draft_id, [fingerprint(code) for code in codes]))
            if cur.fetchone()["n"] + count > 10000:
                raise HTTPException(409, "Limite di inviti raggiunto.")
            cur.executemany("INSERT INTO event_passes (event_id,digest) VALUES (%s,%s) ON CONFLICT DO NOTHING",
                            [(draft_id, fingerprint(code)) for code in codes])
        cur.execute("""SELECT count(*) AS issued, count(confirmed_at) AS present
                       FROM event_passes WHERE event_id=%s""", (draft_id,))
        summary = cur.fetchone()
        cur.execute("""SELECT preference,count(*) AS votes FROM event_passes
                       WHERE event_id=%s AND preference IS NOT NULL GROUP BY preference
                       ORDER BY votes DESC, preference""", (draft_id,))
        votes = "".join(f'<li>{esc(row["preference"])} · {row["votes"]}</li>' for row in cur.fetchall())
    path = f"{ROOT}/{draft_id}"
    issued = ""
    if codes:
        issued = '<h3>Salva questi codici ora. Sono mostrati solo una volta.</h3><ul>' + "".join(
            f'<li><code>{code}</code></li>' for code in codes) + "</ul>"
    return EDITOR.render(user, "Inviti e preferenze", f"""
        <section class="card"><a href="{path}">← Programma</a>
        <h2>Partecipazione su invito</h2>
        <p>Consegna un codice per partecipante. Ogni codice consente una conferma e una preferenza facoltativa.
        Il conteggio riguarda i codici usati. Non certifica l’identità dei votanti.</p>
        <p>Inviti emessi <b>{summary["issued"]}</b> · Conferme <b>{summary["present"]}</b></p>
        <form method="post" action="{path}/invites" class="vertical-form">{csrf_input(request)}
        <input type="hidden" name="operation" value="{secrets.token_hex(16)}">
        <label>Numero di inviti<input type="number" name="count" value="1" min="1" max="100" required></label>
        <button class="btn btn-primary" type="submit">Genera codici</button></form>
        {issued}<h3>Preferenze per appuntamento</h3><ul>{votes or "<li>Nessuna preferenza.</li>"}</ul></section>""")


@router.get(ROOT + "/{draft_id}/invites")
def invites(request: Request, draft_id: int):
    return organizer(request, EDITOR.owner(request), draft_id)


@router.post(ROOT + "/{draft_id}/invites")
async def issue(request: Request, draft_id: int):
    user = await run_in_threadpool(EDITOR.owner, request)
    fields = await checked_fields(request)
    count = fields.get("count", "")
    if not count.isdecimal() or len(count) > 3 or not 1 <= int(count) <= 100:
        raise HTTPException(422, "Indica da 1 a 100 inviti.")
    return await run_in_threadpool(organizer, request, user, draft_id, int(count),
                                   fields.get("operation", ""))


def confirm(slug, code, preference):
    if not valid_module_slug(slug) or len(code) != 22:
        raise HTTPException(404, "Invito non disponibile.")
    with pg() as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute("""SELECT id,payload FROM qr_items WHERE slug=%s AND module='events'
                       AND qr_type='events' AND status='attiva' FOR SHARE""", (slug,))
        row = cur.fetchone()
        if not row:
            raise HTTPException(404)
        program = DRAFTS.content(row)
        if not program.get("invites") or not PROGRAM.is_complete(program):
            raise HTTPException(404)
        options = {fingerprint(s["start"] + "|" + s["title"]): s["start"] + " · " + s["title"]
                   for s in program["sessions"]}
        if preference and preference not in options:
            raise HTTPException(409, "Il programma è cambiato. Riapri il QR.")
        cur.execute("""UPDATE event_passes SET confirmed_at=now(),preference=%s
                       WHERE event_id=%s AND digest=%s AND confirmed_at IS NULL""",
                    (options.get(preference), row["id"], fingerprint(code)))
        if cur.rowcount != 1:
            raise HTTPException(409, "Codice non valido o già utilizzato.")
    return public_page("Partecipazione confermata",
                       f'<h1>Partecipazione confermata</h1><a href="/a/{slug}">Torna al programma</a>')


@router.post("/a/{slug}/confirm")
async def attend(request: Request, slug: str):
    # The single-use invitation is the only authority. No session or identity is used.
    async with request.form(max_fields=2, max_files=0) as data:
        code = str(data.get("invite", "")).strip()
        choice = str(data.get("preference", ""))
    return await run_in_threadpool(confirm, slug, code, choice)
