from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse
from psycopg.rows import dict_row

from qrfacile_app.auth_core import require_any_role
from qrfacile_app.csrf_core import csrf_input
from qrfacile_app.db import pg
from qrfacile_app.guided_flow import (
    completed_steps,
    data_names,
    data_rows,
    only_name_missing,
    problems_sentence,
    publication_problems,
    publication_warnings,
    render_guided_stepper,
    step_links,
    without_problems,
)
from qrfacile_app.publish_routes import _can_publish, _load_wine, _publication_missing_fields
from qrfacile_app.services.collaboration_access import (
    EXPORT_NOTE, require_studio_wine_assignment, studio_exportable_wines,
)
from qrfacile_app.services.recycling_catalog import canonical_recycling_code
from qrfacile_app.services.storage import verify_saved_asset, versioned_upload_url
from qrfacile_app.services.wine_compliance_explainability import run_explainable_wine_compliance
from qrfacile_app.ui_shell import esc, page
from qrfacile_app.wine_compliance_engine_ui import _load_payload

router = APIRouter(tags=["wine-guided-flow"])

_COMPONENT_LABELS = {
    "bottle": "Bottiglia",
    "closure": "Tappo",
    "capsule": "Capsula",
    "label": "Etichetta",
    "box": "Cartone",
    "other": "Altro",
}


def _context(wine_id: int, user: dict) -> dict:
    payload = _load_payload(wine_id, user)
    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """SELECT qi.slug, qi.status FROM qr_wines qw JOIN qr_items qi ON qi.id=qw.qr_item_id
                   WHERE qw.id=%s LIMIT 1""", (int(wine_id),),
            )
            qr = cur.fetchone() or {}
            cur.execute(
                """SELECT kind, img_original, img_optimized, img_thumb, updated_at
                   FROM wine_assets WHERE wine_id=%s""", (int(wine_id),),
            )
            assets = {row["kind"]: dict(row) for row in cur.fetchall()}
            # The very same checks of the publish route, read-only.
            missing = _publication_missing_fields(cur, int(wine_id))
            can_publish = _can_publish(user, _load_wine(cur, int(wine_id)), cur)
    return {
        "payload": payload, "report": run_explainable_wine_compliance(payload), "qr": dict(qr),
        "assets": assets, "missing": missing, "can_publish": can_publish,
        "can_edit": _can_edit(wine_id, user),
    }


def _can_edit(wine_id: int, user: dict) -> bool:
    """The same check made when data and photos are saved; who may open the page is decided before."""
    try:
        require_studio_wine_assignment(user, int(wine_id), "edit")
    except HTTPException as exc:
        if exc.status_code != 403:
            raise
        return False
    return True


def _can_export(wine_id: int, user: dict) -> bool:
    if str(user.get("role") or "").lower() != "studio":
        return True
    with pg() as conn, conn.cursor(row_factory=dict_row) as cur:
        return int(wine_id) in studio_exportable_wines(cur, int(user["id"]))


def _image_preview(asset: dict, label: str, can_edit: bool = True) -> str:
    thumb = asset.get("img_thumb") or ""
    try:
        verify_saved_asset({"thumb": thumb})
        return f'<figure><img src="{esc(versioned_upload_url(thumb, asset.get("updated_at")))}" alt="{esc(label)}" style="width:100%;max-height:280px;object-fit:contain"><figcaption>{esc(label)} disponibile</figcaption></figure>'
    except (OSError, ValueError):
        missing = "Immagine fronte non caricata" if "fronte" in label.lower() else "Immagine retro non caricata"
        help_text = " Carica o sostituisci il file nel passo Immagini." if can_edit else ""
        return f'<div class="note"><b>{esc(missing)}.</b>{help_text}</div>'


def _list(items: list[str], empty: str, bold: bool = False) -> str:
    before, after = ("<b>", "</b>") if bold else ("", "")
    return "<ul>" + "".join(f"<li>{before}{esc(item)}{after}</li>" for item in items) + "</ul>" if items else f"<p>{esc(empty)}</p>"


# Only these codes are accepted from the URL: a link can never write its own text.
_ERRORS = {"verifica_non_registrata": "Pubblicazione non riuscita: non siamo riusciti a registrare la verifica. Riprova tra poco."}


def _error_text(code: str, problems: list[dict], can_edit: bool = True) -> str:
    if code == "dati_mancanti":
        # Rebuilt from the saved data, so it always matches the list below it.
        if not problems:
            return ""
        sentence = problems_sentence(problems) if can_edit else f"Mancano: {data_names(problems)}."
        return "Pubblicazione non riuscita. " + sentence
    return _ERRORS.get(code, "Operazione non riuscita. Riprova.") if code else ""


def _check_rows(wine_id: int, items: list[dict], can_edit: bool = True) -> str:
    if not can_edit:
        # The links lead to the correction and the details say how to make it: neither is for who can only view.
        return "<ul>" + "".join(
            f'<li><b>{esc(item["label"][:1].upper() + item["label"][1:])}</b>{esc(" (" + item["what"] + ")") if item.get("what") else ""}</li>'
            for item in items
        ) + "</ul>"
    # The page of the lot cannot change the name: that row opens the support page.
    links = {**step_links(wine_id), "wine": "/support"}
    return "<ul>" + "".join(
        f'<li><a href="{links[item["step"]]}"><b>{esc(item["label"][:1].upper() + item["label"][1:])}</b>'
        f'{" — " + esc(item["detail"]) if item["detail"] else ""}</a></li>'
        for item in items
    ) + "</ul>"


def _view_only_text(problems: list[dict]) -> str:
    if only_name_missing(problems):
        return "Manca il nome del vino. Avvisa la cantina: può chiedere all’assistenza di aggiungerlo."
    return f"Mancano: {data_names(problems)}. Per completare serve il permesso di modifica: chiedilo alla cantina."


@router.get("/app/wine/{wine_id}/review", response_class=HTMLResponse)
def review(request: Request, wine_id: int, err: str = ""):
    user = require_any_role(request, ("admin", "studio", "winery"))
    ctx = _context(wine_id, user)
    payload, report, qr, assets = ctx["payload"], ctx["report"], ctx["qr"], ctx["assets"]
    problems = publication_problems(report, ctx.get("missing") or [])
    warnings = publication_warnings(report, problems)
    published = str(qr.get("status") or "").lower() == "attiva"
    role = str(user.get("role") or "").lower()
    can_publish = ctx.get("can_publish", role in ("winery", "admin"))
    can_edit = ctx.get("can_edit", role in ("winery", "admin"))
    status_label = "Pubblicato" if published else ("Dati da completare" if problems else "Pronto per la pubblicazione")
    if not published and not payload.get("wine", {}).get("wine_name"):
        status_label = "Bozza"
    if problems and not can_edit:
        summary = _view_only_text(problems)
        primary = ""
    elif only_name_missing(problems):
        summary = "Il vino è pubblicato, ma manca il suo nome. " if published else "Manca il nome del vino. "
        summary += f"Da queste pagine non si può scrivere: chiedi all’assistenza di aggiungerlo e indica il codice pagina {qr.get('slug') or '-'}."
        primary = '<a class="btn btn-primary" href="/support">Scrivi all’assistenza</a>'
    elif problems:
        summary = problems_sentence(problems)
        if published:
            summary = f"Il vino è pubblicato, ma mancano dati obbligatori. Completa: {data_names(problems)}."
        primary = f'<a class="btn btn-primary" href="{step_links(wine_id)[problems[0]["step"]]}">Completa i dati</a>'
    elif published:
        summary = "Tutti i dati obbligatori sono presenti e il vino è pubblicato."
        primary = f'<a class="btn btn-primary" href="/app/wine/{wine_id}/complete">Continua</a>'
    elif can_publish:
        summary = "Tutti i dati obbligatori sono presenti: puoi pubblicare."
        primary = f'<form method="post" action="/app/wine/{wine_id}/publish">{csrf_input(request)}<button class="btn btn-primary" type="submit">Pubblica etichetta</button></form>'
    else:
        summary = "Tutti i dati obbligatori sono presenti."
        primary = '<div class="note">Solo la cantina proprietaria può pubblicare.</div>'
    result_rows = _check_rows(wine_id, data_rows(problems), can_edit) if problems else ""
    if warnings:
        result_rows += "<p><b>Da verificare (non blocca la pubblicazione):</b></p>" + _check_rows(wine_id, warnings, can_edit)
    recycle = payload.get("recycle") or {}
    recycle_rows = "".join(f'<li><b>{esc(_COMPONENT_LABELS.get(key, key.capitalize()))}</b>: {esc(row.get("product") or "—")} · {esc(canonical_recycling_code(row.get("code")) or "—")}</li>' for key, row in recycle.items()) or "<li>Nessun componente</li>"
    nut = payload.get("nutrition") or {}
    body = f"""
    <section style="max-width:1180px;margin:auto"><h1 class="h1">Controllo finale dell’etichetta</h1>
      <p>Controlla tutti i dati in un’unica pagina. L’anteprima è disponibile anche prima della pubblicazione.</p>
      {render_guided_stepper(wine_id, "review", without_problems(completed_steps(int(wine_id)), problems))}
      <div class="card"><h2 class="h2">Stato: {esc(status_label)}</h2><p>{esc(summary)}</p>{result_rows}<div style="margin-top:12px">{primary}</div></div>
      <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,260px),1fr));gap:16px;margin-top:16px">{_image_preview(assets.get('front') or {}, 'Immagine fronte', can_edit)}{_image_preview(assets.get('back') or {}, 'Immagine retro', can_edit)}</div>
      <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,260px),1fr));gap:16px;margin-top:16px">
        <div class="card"><div class="h2">Ingredienti</div>{_list(payload.get('ingredients') or [], 'Nessun ingrediente')}</div>
        <div class="card"><div class="h2">Allergeni</div>{_list(payload.get('allergens') or [], 'Nessun allergene dichiarato')}</div>
        <div class="card"><div class="h2">Nutrizione per 100 ml</div>{f"<p>{esc(str(nut.get('energy_kj')))} kJ · {esc(str(nut.get('energy_kcal')))} kcal</p>" if nut.get('energy_kj') is not None and nut.get('energy_kcal') is not None else '<p>Valori nutrizionali non completati</p>'}</div>
        <div class="card"><div class="h2">Riciclabilità</div>{f'<ul>{recycle_rows}</ul>' if recycle else '<p>Informazioni di riciclabilità mancanti</p>'}</div>
      </div>
      <div class="card" style="margin-top:16px"><div class="h2">Anteprima della pagina consumatore</div>
        <div style="display:flex;gap:8px;margin:10px 0"><button class="btn" type="button" data-preview-width="100%">Desktop</button><button class="btn" type="button" data-preview-width="390px">Mobile</button></div>
        <div data-preview-frame-wrap style="width:100%;max-width:100%;margin:auto;transition:max-width .2s ease"><iframe title="Anteprima pagina pubblica del vino" src="/app/wine/{int(wine_id)}/preview" style="width:100%;height:620px;border:1px solid #ddd;border-radius:14px;background:#fff"></iframe></div>
        <p><a target="_blank" rel="noopener" href="/app/wine/{int(wine_id)}/preview">Apri anteprima in nuova scheda</a></p>
      </div>
      <div style="display:flex;gap:10px;flex-wrap:wrap;margin-top:18px"><a class="btn" href="/app/wine/{wine_id}/compliance">{"Torna a correggere" if can_edit else "Guarda i dati"}</a><a class="btn" target="_blank" rel="noopener" href="/app/wine/{int(wine_id)}/preview">Anteprima</a>{primary}</div>
      <script>document.querySelectorAll('[data-preview-width]').forEach(button => button.addEventListener('click', () => {{ document.querySelector('[data-preview-frame-wrap]').style.maxWidth = button.dataset.previewWidth; }}));</script>
    </section>"""
    return HTMLResponse(page(title="QRFACILE · Controllo finale", subtitle="Passo 6 di 7", body_html=body, actions_html="", err=_error_text(err, problems, can_edit), user_email=user.get("email", ""), role=role, credits={}))


@router.get("/app/wine/{wine_id}/complete", response_class=HTMLResponse)
def complete(request: Request, wine_id: int, msg: str = ""):
    user = require_any_role(request, ("admin", "studio", "winery"))
    ctx = _context(wine_id, user)
    qr = ctx["qr"]
    slug = str(qr.get("slug") or "")
    published = str(qr.get("status") or "").lower() == "attiva"
    problems = publication_problems(ctx["report"], ctx.get("missing") or [])
    can_edit = ctx.get("can_edit", True)
    names = esc(data_names(problems))
    if not published and not can_edit:
        content = f'<div class="note"><b>Etichetta non ancora pubblicata.</b> Nel controllo finale vedi i dati e l’anteprima; la pubblica la cantina.</div><a class="btn btn-primary" href="/app/wine/{wine_id}/review">Vai al controllo finale</a>'
    elif not published:
        content = f'<div class="note"><b>Etichetta non ancora pubblicata.</b> Completa il controllo finale; l’anteprima rimane disponibile.</div><a class="btn btn-primary" href="/app/wine/{wine_id}/review">Vai al controllo finale</a>'
    elif problems:
        todo = f"Completa: {names}." if can_edit else f"Mancano: {names}. Per aggiungerli serve il permesso di modifica: chiedilo alla cantina."
        if only_name_missing(problems):
            todo = "Manca il nome del vino: nel controllo finale leggi come farlo aggiungere."
        content = f'<div class="note"><b>Il vino è pubblicato, ma mancano dati obbligatori.</b> {todo}</div><a class="btn btn-primary" href="/app/wine/{wine_id}/review">Vai al controllo finale</a>'
    else:
        send = f'<a class="btn" href="/app/wine/{wine_id}/export">Invialo per email</a>' if ctx.get("can_publish") else ""
        download = more = ""
        note = f'<div class="note" style="margin-top:12px">{EXPORT_NOTE}</div>'
        if _can_export(wine_id, user):
            note = ""
            download = f'<a class="btn btn-primary" href="/app/wine/{wine_id}/export/file?preset=a4_pdf&name=qrfacile">Scarica PDF per la tipografia</a>{send}'
            more = f'''<a class="btn" target="_blank" rel="noopener" href="/app/wine/{wine_id}/export/preview.png">Visualizza QR</a><a class="btn" href="/app/wine/{wine_id}/export/file?preset=label_pro&name=qrfacile">Scarica QR</a>'''
        content = f'''<div class="note note-ok" role="status"><b>Etichetta pubblicata correttamente</b></div>{note}<div style="display:flex;gap:10px;flex-wrap:wrap;margin-top:18px">
        {download}
        <a class="btn" target="_blank" rel="noopener" href="/e/{esc(slug)}">Apri pagina pubblica</a><a class="btn" target="_blank" rel="noopener" href="/preview/{esc(slug)}">Apri anteprima</a>
        {more}
        <a class="btn" href="/app/wine/{wine_id}">Torna alla scheda del vino</a></div>'''
    body = f'<section style="max-width:1000px;margin:auto"><h1 class="h1">Pubblicazione etichetta</h1>{content}</section>'
    return HTMLResponse(page(title="QRFACILE · Pubblicazione", subtitle="Passo 7 di 7", body_html=body, actions_html="", user_email=user.get("email", ""), role=str(user.get("role") or ""), credits={}))
