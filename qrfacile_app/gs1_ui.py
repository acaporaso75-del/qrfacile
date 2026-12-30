import base64
import hashlib
import hmac
import json
import time
from html import escape
from urllib.parse import urlencode

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from psycopg.errors import UniqueViolation
from psycopg.rows import dict_row

from qrfacile_app.auth_core import require_any_role, winery_id_for_owner
from qrfacile_app.csrf_core import csrf_input, csrf_token_for_request, require_csrf
from qrfacile_app.db import pg
from qrfacile_app.export_qr_ui import _admin_active_winery_id, _require_export_access, _wine
from qrfacile_app.gs1 import MAX_WORKBOOK_BYTES, digital_link, enabled, format_workbook, gtin14, match_workbook, workbook_rows
from qrfacile_app.gs1_print import MAX_PDF_BYTES, codes_by_page, drawing_for, proof_status, render_asset
from qrfacile_app.public import _render_label_page
from qrfacile_app.ui_shell import esc, page, top_actions

router = APIRouter()
ROLES = ("winery", "studio", "admin")
FORMATS = "/app/wine-formats"
NO_EAN = ("Questo lotto non ha un codice a barre (EAN) e non si può aggiungere dopo. Chiedi alla cantina di creare "
          "un nuovo lotto con un formato che ha l’EAN, oppure di darti il permesso di creare lotti.")
FORM_STYLE = """
      <style>
        .printActions { display:flex; flex-wrap:wrap; gap:10px; margin-top:16px; }
        .printHint { margin:7px 0 0; font-size:13px; color:var(--muted); }
        main form.card, main section.card, main section.card form { margin-top:16px; }
        main form.card h2, main section.card h2 { margin-top:0; }
      </style>"""


def _enabled(request):
    if not enabled(request):
        raise HTTPException(404, "Non disponibile")


def _access(request, winery_id):
    _enabled(request)
    return require_any_role(request, ROLES, winery_id=winery_id, need="create")


def _page(title, body, user, status=200):
    return HTMLResponse(page(
        title=f"QRFacile · {title}", subtitle=title, body_html=body,
        actions_html=top_actions(("/app/start", "Menu"), ("/app/dashboard", "Dashboard")),
        user_email=user.get("email", ""), role=user["role"], credits=None,
    ), status_code=status, headers={"Cache-Control": "no-store"})


def _records(cur, winery_id):
    cur.execute("SELECT id, name FROM wines_master WHERE winery_id=%s ORDER BY name", (winery_id,))
    masters = cur.fetchall()
    cur.execute("""
        SELECT f.wine_master_id, f.volume_ml, f.gtin, m.name
        FROM wine_trade_formats f JOIN wines_master m ON m.id=f.wine_master_id
        WHERE m.winery_id=%s ORDER BY m.name, f.volume_ml
    """, (winery_id,))
    return masters, cur.fetchall()


def _save_format(cur, winery_id, master_id, volume, code):
    if not 1 <= volume <= 5000:
        raise ValueError("Capacità non valida.")
    cur.execute("""
        INSERT INTO wine_trade_formats(wine_master_id, volume_ml, gtin)
        SELECT id, %s, %s FROM wines_master WHERE id=%s AND winery_id=%s
        ON CONFLICT (wine_master_id, volume_ml) DO UPDATE SET gtin=COALESCE(wine_trade_formats.gtin, EXCLUDED.gtin)
        WHERE wine_trade_formats.gtin IS NULL OR EXCLUDED.gtin IS NULL OR wine_trade_formats.gtin=EXCLUDED.gtin
        RETURNING id
    """, (volume, code, master_id, winery_id))
    if not cur.fetchone():
        raise ValueError("Vino non disponibile o GTIN in conflitto con un abbinamento confermato.")


def _format_redirect(winery_id, **params):
    return RedirectResponse("/app/wine-formats?" + urlencode({"winery_id": winery_id, **params}), status_code=303)


def _choose_winery(user):
    """Explain how to reach the formats when the request names no winery. Access is checked again on the chosen one."""
    if user["role"] == "admin":
        text = "Cerca la cantina nella pagina Admin e premi «Imposta contesto». Poi riapri Formati ed EAN."
        choice = '<a class="btn btn-primary" href="/admin">Scegli la cantina attiva</a>'
    elif user["role"] == "studio":
        with pg() as conn, conn.cursor(row_factory=dict_row) as cur:
            # Stessa regola di studio_allowed_wineries(need="create"), senza aprire una seconda connessione.
            cur.execute("""
                SELECT id, name FROM wineries WHERE id IN (
                  SELECT winery_id FROM studio_clients /* security-review: selection-only */
                  WHERE studio_user_id=%s AND can_create=TRUE
                ) ORDER BY lower(name)
            """, (int(user["id"]),))
            wineries = cur.fetchall()
        text = ("Ogni cantina ha i suoi formati. Apri quelli della cantina su cui vuoi lavorare." if wineries else
                "Nessuna cantina ti permette ancora di gestire i formati. Chiedi alla cantina il permesso di creare lotti.")
        choice = "".join(f'<a class="btn" href="/app/wine-formats?winery_id={w["id"]}">{esc(w["name"])}</a>' for w in wineries)
    else:
        text = "Il tuo account non ha ancora una cantina collegata. Scrivi all’assistenza per completarlo."
        choice = '<a class="btn" href="/support">Assistenza</a>'
    return _page("Formati ed EAN", f"""
      <section class="card">
        <h1>Scegli la cantina</h1>
        <p>{text}</p>
        <div class="row" style="gap:10px;flex-wrap:wrap">{choice}</div>
      </section>
    """, user)


@router.get("/app/wine-formats")
def formats(request: Request, winery_id: int = 0, wine_master_id: int = 0, msg: str = "", err: str = ""):
    _enabled(request)
    if winery_id == 0:
        user = require_any_role(request, ROLES)
        if user["role"] == "winery":
            winery_id = winery_id_for_owner(int(user["id"])) or 0
        elif user["role"] == "admin":
            with pg() as conn, conn.cursor(row_factory=dict_row) as cur:
                winery_id = _admin_active_winery_id(cur, int(user["id"])) or 0
        if not winery_id:
            return _choose_winery(user)
    user = _access(request, winery_id)
    with pg() as conn, conn.cursor(row_factory=dict_row) as cur:
        masters, formats = _records(cur, winery_id)
    options = "".join(
        f'<option value="{m["id"]}" {"selected" if m["id"] == wine_master_id else ""}>{esc(m["name"])}</option>'
        for m in masters
    )
    one_wine = f"""
        <form method="get" action="/app/wine-formats/template">
          <input type="hidden" name="winery_id" value="{winery_id}">
          <label for="template-wine">Oppure scarica il modello per un solo vino</label>
          <select id="template-wine" name="wine_master_id" required>{options}</select>
          <div class="printActions"><button class="btn">Scarica per questo vino</button></div>
        </form>""" if masters else ""
    items = "".join(
        f'<li>{esc(row["name"])} · {row["volume_ml"]} ml · '
        + (f'{esc(row["gtin"])} · cifra di controllo valida' if row["gtin"] else 'EAN da inserire')
        + '</li>' for row in formats
    )
    return _page("Formati ed EAN", f"""{FORM_STYLE}
      <h1>Formati ed EAN</h1>
      <p>Salva il GTIN per vino e capacità. Lo ritroverai quando crei un lotto
      e potrai riusarlo nella futura retroetichetta.</p>
      <p><a href="/guide#ean-cantina">Guida per ottenere e importare gli EAN</a></p>
      <p role="status">{esc(msg)}</p><p role="alert">{esc(err)}</p>
      {f'<ul>{items}</ul>' if items else '<p>La cantina non ha ancora salvato formati.</p>'}
      <form class="card" method="post" action="/app/wine-formats">
        {csrf_input(request)}
        <input type="hidden" name="winery_id" value="{winery_id}">
        <label for="format-wine">Vino</label><select required id="format-wine" name="wine_master_id">{options}</select>
        <label for="format-volume">Capacità (ml)</label>
        <input class="input" type="number" id="format-volume" name="volume_ml" min="1" max="5000" value="750" required>
        <label for="format-ean">GTIN/EAN già assegnato (opzionale)</label>
        <input class="input" id="format-ean" name="gtin" inputmode="numeric" maxlength="14">
        <p>Hai un solo codice? Copia qui le cifre sotto il codice a barre della referenza.</p>
        <p>La verifica formale controlla le cifre. La verifica del prodotto e dell’assegnatario è separata.</p>
        <div class="printActions"><button class="btn btn-primary">Salva formato</button></div>
      </form>
      <section class="card">
        <h2>Importa più EAN</h2>
        <ol>
          <li><a href="https://codifico.gs1it.org/">Accedi a Codifico</a> e scarica il file
          da <strong>Strumenti → Esporta → Excel</strong>.</li>
          <li>Carica il file qui. Se le descrizioni sono diverse dai nomi dei vini in QRFacile,
          usa il modello con i vini già compilati.</li>
          <li>Controlla l’anteprima e conferma gli abbinamenti corretti.</li>
        </ol>
        <p><a class="btn" href="/app/wine-formats/template?winery_id={winery_id}">Scarica il modello Excel</a></p>{one_wine}
        <form method="post" enctype="multipart/form-data" action="/app/wine-formats/import">
          {csrf_input(request)}
          <input type="hidden" name="winery_id" value="{winery_id}">
          <label for="codifico">File Excel .xlsx con GTIN, vino, capacità e unità di misura</label>
          <input class="input" id="codifico" name="file" type="file" accept=".xlsx" required>
          <div class="printActions"><button class="btn">Vedi anteprima</button></div>
        </form>
      </section>
      <div class="printActions"><a class="btn" href="/app/new-wine?winery_id={winery_id}&amp;wine_master_id={wine_master_id}">Crea lotto</a></div>
    """, user)


@router.get("/app/wine-formats/template")
def download_template(request: Request, winery_id: int, wine_master_id: int = 0):
    _access(request, winery_id)
    with pg() as conn, conn.cursor(row_factory=dict_row) as cur:
        masters, formats = _records(cur, winery_id)
    if wine_master_id:
        masters = [master for master in masters if master["id"] == wine_master_id]
        if not masters:
            raise HTTPException(404, "Vino non disponibile.")
    try:
        workbook = format_workbook(masters, formats)
    except ValueError as exc:
        return _format_redirect(winery_id, err=str(exc))
    return Response(
        workbook, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Cache-Control": "no-store", "Content-Disposition": 'attachment; filename="qrfacile-formati-ean.xlsx"'},
    )


@router.post("/app/wine-formats")
def save(request: Request, winery_id: int = Form(...), wine_master_id: int = Form(...),
         volume_ml: int = Form(...), gtin: str = Form(""), csrf_token: str = Form("")):
    _access(request, winery_id)
    require_csrf(request, csrf_token)
    try:
        code = gtin14(gtin) if gtin.strip() else None
        with pg() as conn, conn.cursor() as cur:
            _save_format(cur, winery_id, wine_master_id, volume_ml, code)
    except ValueError as exc:
        return _format_redirect(winery_id, err=str(exc))
    except UniqueViolation:
        return _format_redirect(winery_id, err="GTIN già associato a un altro formato.")
    return _format_redirect(winery_id, wine_master_id=wine_master_id, msg="Formato salvato.")


def _signature(request, text):
    return hmac.new(csrf_token_for_request(request).encode(), text.encode(), hashlib.sha256).hexdigest()


@router.post("/app/wine-formats/import")
def import_preview(request: Request, winery_id: int = Form(...), file: UploadFile = File(...),
                   csrf_token: str = Form("")):
    user = _access(request, winery_id)
    require_csrf(request, csrf_token)
    try:
        rows = workbook_rows(file.file.read(MAX_WORKBOOK_BYTES + 1))
    except ValueError as exc:
        return _format_redirect(winery_id, err=str(exc))
    with pg() as conn, conn.cursor(row_factory=dict_row) as cur:
        masters, formats = _records(cur, winery_id)
        codes = sorted({row["gtin"] for row in rows if row.get("gtin")})
        cur.execute("""
            SELECT gtin FROM wine_trade_formats f JOIN wines_master m ON m.id=f.wine_master_id
            WHERE m.winery_id<>%s AND gtin=ANY(%s)
        """, (winery_id, codes))
        occupied = {row["gtin"] for row in cur.fetchall()}
    for row in rows:
        if row.get("gtin") in occupied:
            row["error"] = "GTIN già associato a un altro formato."
    match_workbook(rows, masters, formats)
    accepted = sorted({(r["wine_master_id"], r["volume_ml"], r["gtin"])
                       for r in rows if not r.get("error") and not r.get("unchanged")})
    entries = "".join(
        f'<li>Riga {r["line"]} · {esc(r["name"])} · {esc(str(r.get("volume_ml", "")))} ml · '
        f'{esc(r.get("gtin", ""))} · {esc(r.get("error") or ("Già presente" if r.get("unchanged") else "Da importare"))}</li>'
        for r in rows
    )
    payload = json.dumps([winery_id, int(time.time()) + 900, accepted], separators=(",", ":"))
    confirm = f"""
      <form method="post" action="/app/wine-formats/import/confirm">
        {csrf_input(request)}
        <input type="hidden" name="winery_id" value="{winery_id}">
        <input type="hidden" name="payload" value="{escape(payload, quote=True)}">
        <input type="hidden" name="signature" value="{_signature(request, payload)}">
        <button class="btn btn-primary">Conferma {len(accepted)} formati</button>
      </form>""" if accepted else "<p>Nessun nuovo formato da importare.</p>"
    return _page("Anteprima importazione", f'<h1>Anteprima importazione</h1><ol>{entries}</ol>{confirm}'
                 f'<p><a href="/app/wine-formats?winery_id={winery_id}">Torna ai formati</a></p>', user)


@router.post("/app/wine-formats/import/confirm")
def import_confirm(request: Request, winery_id: int = Form(...), payload: str = Form(...),
                   signature: str = Form(...), csrf_token: str = Form("")):
    _access(request, winery_id)
    require_csrf(request, csrf_token)
    if len(payload) > 40_000 or not hmac.compare_digest(_signature(request, payload), signature):
        raise HTTPException(400, "Anteprima non valida.")
    owner, expires, rows = json.loads(payload)
    if owner != winery_id or expires < time.time():
        raise HTTPException(400, "Anteprima scaduta o non valida.")
    try:
        with pg() as conn, conn.cursor() as cur:
            for master, volume, code in rows:
                _save_format(cur, winery_id, master, volume, gtin14(code))
    except (ValueError, UniqueViolation):
        return _format_redirect(winery_id, err="Abbinamento cambiato. Controlla una nuova anteprima.")
    return _format_redirect(winery_id, msg="Formati importati.")


@router.get("/01/{gtin}/10/{lot:path}", response_class=HTMLResponse)
def resolve(request: Request, gtin: str, lot: str):
    try:
        if len(gtin) != 14:
            raise ValueError
        path = digital_link("https://qrfacile.it", gtin, lot).removeprefix("https://qrfacile.it")
    except ValueError:
        raise HTTPException(404, "Lotto non trovato") from None
    with pg() as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute("""
            SELECT l.wine_id FROM wine_gs1_lots l JOIN qr_wines w ON w.id=l.wine_id
            JOIN qr_items i ON i.id=w.qr_item_id
            WHERE l.gtin=%s AND l.lot=%s AND i.status='attiva'
        """, (gtin, lot))
        found = cur.fetchone()
    if not found:
        raise HTTPException(404, "Lotto non trovato")
    response = _render_label_page(request, preview=False, wine_id=found["wine_id"], public_path=path)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


class _LotNotReady(HTTPException):
    """Al lotto manca qualcosa per la stampa: la pagina mostra anche il pulsante per rimediare."""

    def __init__(self, user, detail, href, label):
        super().__init__(409, detail)
        self.user, self.href, self.label = user, href, label


def _formats_button(request, winery_id, style="btn btn-primary"):
    """Il pulsante per i formati della cantina, oppure niente: decide la stessa regola della pagina dei formati."""
    try:
        _access(request, winery_id)
    except HTTPException as refused:
        if refused.status_code != 403:
            raise
        return ""
    return f'<a class="{style}" href="{FORMATS}?winery_id={int(winery_id)}">Apri Formati ed EAN</a>'


def _not_ready(request, wine_id, missing, title):
    """Al lotto manca l'EAN o la pubblicazione, o il codice è sbagliato: che cosa fare, oppure a chi chiederlo."""
    text = missing.detail
    button = f'<a class="btn btn-primary" href="{missing.href}">{missing.label}</a>'
    if missing.href == FORMATS:
        with pg() as conn, conn.cursor(row_factory=dict_row) as cur:
            winery_id = _wine(cur, wine_id)["winery_id"]
        button = _formats_button(request, winery_id)
        if not button:
            text = NO_EAN
    return _page(title, f"""
      <section class="card">
        <h1>{title}</h1>
        <p>{esc(text)}</p>
        <div class="row">
          {button}
          <a class="btn" href="/app/wine/{wine_id}">Torna al lotto</a>
        </div>
      </section>
    """, missing.user, status=409)


def _print_lot(request, wine_id):
    _enabled(request)
    user = _require_export_access(request, wine_id)
    with pg() as conn, conn.cursor(row_factory=dict_row) as cur:
        wine = _wine(cur, wine_id)
        cur.execute("""
            SELECT l.gtin, l.lot, i.status FROM wine_gs1_lots l
            JOIN qr_wines w ON w.id=l.wine_id JOIN qr_items i ON i.id=w.qr_item_id
            WHERE l.wine_id=%s
        """, (wine_id,))
        code = cur.fetchone()
    if not code:
        # Il codice si abbina solo alla creazione del lotto (premium_ui): non si promette di aggiungerlo dopo.
        raise _LotNotReady(user, "Questo lotto non ha un codice a barre (EAN). Il codice si sceglie quando crei il lotto: "
                           "salvalo in Formati ed EAN, poi scegli quel formato nel prossimo lotto.",
                           FORMATS, "Apri Formati ed EAN")
    if code["status"] != "attiva":
        # Studios and collaborators never publish: they are told who does it.
        helper = str(user.get("role") or "").lower() == "studio"
        raise _LotNotReady(user, "Questo lotto non è ancora pubblicato: lo pubblica la cantina. Dopo potrai stampare il codice."
                           if helper else "Prima pubblica questo lotto, poi potrai stampare il codice.",
                           f"/app/wine/{wine_id}/review", "Vai al controllo finale")
    try:
        gtin14(code["gtin"])
    except ValueError as wrong:
        # Solo la cifra di controllo: un errore di configurazione qui sotto resta un errore.
        detail = (f"Il codice a barre salvato per questo lotto ({code['gtin']}) non è valido: c’è almeno una cifra sbagliata. "
                  "Confrontalo con quello ricevuto da GS1. Un codice già salvato non si cambia da qui: "
                  "scrivi all’Assistenza indicando il lotto e il codice giusto.")
        if str(user.get("role") or "").lower() == "studio":
            detail += " Avvisa anche la cantina."
        raise _LotNotReady(user, detail, "/support", "Scrivi all’assistenza") from wrong
    url = digital_link(getattr(request.app.state, "gs1_base_url", request.app.state.app_base_url),
                       code["gtin"], code["lot"])
    ean = code["gtin"][1:] if code["gtin"].startswith("0") and not code["gtin"].startswith("000000") else None
    return user, wine, url, ean


@router.get("/app/wine/{wine_id}/stampa")
def print_setup(request: Request, wine_id: int, profile: int = 0):
    try:
        user, wine, url, ean = _print_lot(request, wine_id)
    except _LotNotReady as missing:
        return _not_ready(request, wine_id, missing, "Stampa in cantina")
    with pg() as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute("SELECT * FROM winery_print_profiles WHERE winery_id=%s ORDER BY name", (wine["winery_id"],))
        profiles = cur.fetchall()
    selected = next((p for p in profiles if p["id"] == profile), {})
    options = "".join(
        f'<option value="{p["id"]}" {"selected" if profile == p["id"] else ""}>{esc(p["name"])}</option>'
        for p in profiles
    )
    root = f"/app/wine/{wine_id}/stampa"
    fields = f"""
        <label for="roll-width">Larghezza (mm)</label>
        <input class="input" type="number" id="roll-width" name="width" value="{selected.get("width_mm", 75)}" min="20" max="220" required>
        <label for="roll-height">Altezza (mm)</label>
        <input class="input" type="number" id="roll-height" name="height" value="{selected.get("height_mm", 35)}" min="20" max="300" required>
        <label for="roll-dpi">Risoluzione ZPL</label>
        <select id="roll-dpi" name="dpi" aria-describedby="roll-dpi-aiuto">
          <option value="203">203 dpi</option>
          <option value="300" {"selected" if selected.get("dpi") == 300 else ""}>300 dpi</option>
        </select>
        <p class="printHint" id="roll-dpi-aiuto">Serve solo per il file ZPL, usato dalle stampanti di etichette. Trovi il valore nel manuale della stampante.</p>
    """
    profile_save = "" if user["role"] != "winery" else f"""
      <form class="card" method="post" action="{root}/profilo">
        {csrf_input(request)}
        <h2>Salva queste misure</h2>
        {fields.replace('="roll-', '="profile-')}
        <label for="print-profile-name">Nome del profilo da salvare</label>
        <input class="input" id="print-profile-name" name="name" maxlength="80">
        <div class="printActions"><button class="btn">Salva profilo</button></div>
      </form>
    """
    return _page("Stampa in cantina", f"""{FORM_STYLE}
      <h1>Stampa in cantina</h1><p>{esc(wine["wine_name"])} · lotto {esc(wine["lot"])}</p>
      <p><a class="btn" href="/app/wine/{wine_id}/retro">Prepara la retroetichetta</a></p>
      <form action="{root}" method="get">
        <label for="print-profile">Profilo rotolo</label>
        <select id="print-profile" name="profile"><option value="0">75 × 35 mm</option>{options}</select>
        <div class="printActions"><button class="btn">Usa profilo</button></div>
      </form>
      <form class="card" action="{root}/file" method="get">
        <h2>Stampa</h2>
        {fields}
        <label for="print-symbols">Simboli</label>
        <select id="print-symbols" name="symbols">
          {('<option value="both">QR GS1 e EAN-13</option>') if ean else ''}
          <option value="qr">QR GS1</option>
          {('<option value="ean">EAN-13</option>') if ean else ''}
        </select>
        <label for="print-copies">Copie</label>
        <input class="input" type="number" id="print-copies" name="copies" min="1" max="100" value="1" required>
        <div class="printActions">
          <button class="btn btn-primary" name="fmt" value="print">Anteprima e stampa</button>
          <button class="btn" name="fmt" value="pdf">PDF</button>
          <button class="btn" name="fmt" value="svg">SVG</button>
          <button class="btn" name="fmt" value="zpl">ZPL</button>
        </div>
      </form>
      {profile_save}
      <form class="card" action="{root}/controlla" method="post" enctype="multipart/form-data">
        {csrf_input(request)}
        <h2>Controlla prima di stampare</h2>
        <label for="proof-pdf">Bozza PDF</label>
        <input class="input" id="proof-pdf" name="file" type="file" accept=".pdf" required>
        <div class="printActions"><button class="btn">Controlla QR ed EAN</button></div>
      </form>
      <p><a href="{esc(url)}">Apri l’etichetta pubblicata</a></p>
    """, user)


@router.post("/app/wine/{wine_id}/stampa/profilo")
def save_profile(request: Request, wine_id: int, name: str = Form(...), width: int = Form(...),
                 height: int = Form(...), dpi: int = Form(...), csrf_token: str = Form("")):
    user, wine, _, _ = _print_lot(request, wine_id)
    require_csrf(request, csrf_token)
    if user["role"] != "winery":
        raise HTTPException(403, "Il profilo è gestito dalla cantina.")
    if not 1 <= len(name.strip()) <= 80 or not (20 <= width <= 220 and 20 <= height <= 300 and dpi in (203, 300)):
        raise HTTPException(422, "Profilo non valido.")
    with pg() as conn, conn.cursor() as cur:
        cur.execute("""
            INSERT INTO winery_print_profiles(winery_id, name, width_mm, height_mm, dpi)
            VALUES (%s,%s,%s,%s,%s) ON CONFLICT (winery_id,name) DO UPDATE
            SET width_mm=EXCLUDED.width_mm, height_mm=EXCLUDED.height_mm, dpi=EXCLUDED.dpi RETURNING id
        """, (wine["winery_id"], name.strip(), width, height, dpi))
        profile = cur.fetchone()["id"]
    return RedirectResponse(f"/app/wine/{wine_id}/stampa?profile={profile}", status_code=303)


@router.get("/app/wine/{wine_id}/stampa/file")
def print_file(request: Request, wine_id: int, width: int = 75, height: int = 35, dpi: int = 203,
               copies: int = 1, symbols: str = "qr", fmt: str = "pdf"):
    _, _, url, ean = _print_lot(request, wine_id)
    if dpi not in (203, 300) or not 1 <= copies <= 100:
        raise HTTPException(422, "Risoluzione o numero di copie non valido.")
    try:
        drawing = drawing_for(url, ean, symbols, width, height)
        if fmt == "print":
            svg, _ = render_asset(drawing, "svg", 1, dpi)
            img = base64.b64encode(svg).decode()
            labels = f'<img alt="Etichetta" src="data:image/svg+xml;base64,{img}">' * copies
            return HTMLResponse(f"""<!doctype html><html lang="it"><meta charset="utf-8">
              <title>QRFacile · Anteprima di stampa</title><style>
              @page {{size:{width}mm {height}mm;margin:0}}
              body {{margin:12px;font-family:system-ui}} img {{display:block;width:{width}mm;height:{height}mm}}
              @media print {{body {{margin:0}} header {{display:none}} img:not(:last-child) {{break-after:page}}}}
              </style><header><h1>Anteprima di stampa</h1><p>{width} × {height} mm · {copies} copie.
              Seleziona il formato del rotolo e scala 100% nel driver.</p>
              <button onclick="window.print()">Stampa</button></header>{labels}</html>""",
              headers={"Cache-Control": "no-store"})
        content, kind = render_asset(drawing, fmt, copies, dpi)
    except ValueError as exc:
        return HTMLResponse(f"""<!doctype html><html lang="it"><meta charset="utf-8">
          <title>QRFacile · Impostazioni di stampa</title><h1>Impostazioni di stampa</h1>
          <p>{escape(str(exc))}</p><a href="/app/wine/{wine_id}/stampa">Torna alla stampa</a></html>""",
          status_code=422, headers={"Cache-Control": "no-store"})
    return Response(content, media_type=kind, headers={
        "Cache-Control": "no-store", "Content-Disposition": f'attachment; filename="qrfacile-{wine_id}.{fmt}"',
    })


@router.post("/app/wine/{wine_id}/stampa/controlla")
def check_proof(request: Request, wine_id: int, file: UploadFile = File(...), csrf_token: str = Form("")):
    user, _, url, ean = _print_lot(request, wine_id)
    require_csrf(request, csrf_token)
    try:
        pages = codes_by_page(file.file.read(MAX_PDF_BYTES + 1))
    except ValueError as exc:
        return _page("Controllo bozza PDF", f'<h1>Controllo bozza PDF</h1><p role="alert">{esc(str(exc))}</p>'
                     f'<a href="/app/wine/{wine_id}/stampa">Torna alla stampa</a>', user)
    results = ""
    for number, found in enumerate(pages, 1):
        result = proof_status(found, {"qr": url, "ean": ean})
        heading = f"<h2>Pagina {number}</h2>" if len(pages) > 1 else ""
        results += f'{heading}<ul><li>QR GS1 · {result["qr"]}</li><li>EAN-13 · {result["ean"]}</li></ul>'
    return _page("Controllo bozza PDF", f"""
       <h1>Controllo bozza PDF</h1>{results}
       <p>Esito della decodifica del file. Verifica la resa anche sul rotolo stampato.</p>
       <a href="/app/wine/{wine_id}/stampa">Torna alla stampa</a>
    """, user)
