import os
import io
import time
import tempfile
import shutil
import logging
from urllib.parse import quote

from PIL import Image, ImageFile
from fastapi import APIRouter, Request, UploadFile, File, Form, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from psycopg.rows import dict_row

from qrfacile_app.db import pg
from qrfacile_app.auth_core import require_any_role
from qrfacile_app.csrf_core import require_csrf_or_same_origin
from qrfacile_app.ui_shell import banner, page, top_actions, pill, esc, winery_word
from qrfacile_app.media import in_image_thread
from qrfacile_app.guided_flow import completed_steps, render_guided_stepper, saved_problems, without_problems
from qrfacile_app.services.collaboration_access import EXPORT_NOTE, require_studio_wine_assignment, studio_exportable_wines
from qrfacile_app.services.storage import get_uploads_dir, verify_saved_asset, versioned_upload_url

router = APIRouter()
logger = logging.getLogger("qrfacile.images")

# Hardening upload
MAX_UPLOAD_BYTES = 5 * 1024 * 1024        # 5MB
MAX_IMAGE_PIXELS = 40_000_000             # 40 MP anti-decompression-bomb
ALLOWED_CONTENT_TYPES = {"image/jpeg", "image/png", "image/webp"}
ALLOWED_EXT = {".jpg", ".jpeg", ".png", ".webp"}

# Non accettare immagini tronche
ImageFile.LOAD_TRUNCATED_IMAGES = False


def now() -> int:
    return int(time.time())


_DONE = {"Caricato": "Foto caricata.", "Eliminato": "Foto eliminata."}
_NOT_SAVED = "Non siamo riusciti a salvare la foto. Riprova."


def _error(wine_id: int, message: str) -> RedirectResponse:
    return RedirectResponse(f"/app/wine/{int(wine_id)}/images?err={quote(message)}", status_code=303)


def _ensure_dir(path: str):
    os.makedirs(path, exist_ok=True)


def _safe_ext(filename: str) -> str:
    fn = (filename or "").lower().strip()

    for ext in (".jpg", ".jpeg", ".png", ".webp"):
        if fn.endswith(ext):
            return ext

    return ".jpg"


def _ext_from_format(fmt: str) -> str:
    fmt = (fmt or "").upper().strip()

    if fmt == "PNG":
        return ".png"

    if fmt == "WEBP":
        return ".webp"

    return ".jpg"


def _read_limited(upload: UploadFile, max_bytes: int) -> bytes | None:
    """
    Legge al massimo max_bytes+1 bytes.
    Se supera max_bytes => ritorna None.
    """
    try:
        data = upload.file.read(max_bytes + 1)
    except Exception:
        return b""

    if not data:
        return b""

    if len(data) > max_bytes:
        return None

    return data


def _validate_image_bytes(data: bytes) -> str | None:
    """
    Verifica reale che sia un'immagine valida e ritorna formato: JPEG/PNG/WEBP.
    """
    if not data or len(data) < 64:
        return None

    Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS

    try:
        im = Image.open(io.BytesIO(data), formats=("JPEG", "PNG", "WEBP"))
        # Pillow da solo si ferma soltanto oltre il doppio del limite.
        if im.width * im.height > MAX_IMAGE_PIXELS:
            return None
        fmt = (im.format or "").upper()
        im.verify()

        im2 = Image.open(io.BytesIO(data), formats=("JPEG", "PNG", "WEBP"))
        im2.load()

        return fmt

    except Image.DecompressionBombError:
        return None
    except Exception:
        return None


def _save_images(wine_id: int, kind: str, data: bytes, ext: str) -> dict:
    upload_root = get_uploads_dir()
    wine_dir = upload_root / "wine_assets" / str(wine_id) / kind
    _ensure_dir(str(wine_dir.parent))
    temp_dir = tempfile.mkdtemp(prefix=f".{kind}-", dir=str(wine_dir.parent))

    orig_name = f"original{ext}"
    previous_dir = f"{temp_dir}-prima"

    try:
        orig_path = os.path.join(temp_dir, orig_name)

        from PIL import ImageOps
        img = ImageOps.exif_transpose(Image.open(io.BytesIO(data), formats=("JPEG", "PNG", "WEBP")))
        img.load()
        if img.mode not in ("RGB", "RGBA"):
            img = img.convert("RGBA" if "transparency" in img.info else "RGB")
        img.info.clear()
        if ext.lower() in (".jpeg", ".jpg"):
            img = img.convert("RGB")
        img.save(orig_path, quality=96)

        if img.mode not in ("RGB", "RGBA"):
            img = img.convert("RGB")

        if img.mode == "RGBA":
            bg = Image.new("RGB", img.size, (255, 255, 255))
            bg.paste(img, mask=img.split()[-1])
            img = bg

        w, h = img.size
        max_side = max(w, h)

        if max_side > 2000:
            scale = 2000 / max_side
            img = img.resize((max(1, int(w * scale)), max(1, int(h * scale))))

        opt_path = os.path.join(temp_dir, "optimized.jpg")
        img.save(opt_path, format="JPEG", quality=88, optimize=True, progressive=True)

        thumb = img.copy()
        thumb.thumbnail((640, 640))
        thumb_path = os.path.join(temp_dir, "thumb.webp")
        thumb.save(thumb_path, format="WEBP", quality=82, method=6)

        # La foto in uso si mette da parte e torna al suo posto se quella nuova non riesce a prenderlo.
        replaced = wine_dir.exists()
        if replaced:
            os.replace(wine_dir, previous_dir)
        try:
            os.replace(temp_dir, wine_dir)
        except BaseException:
            if replaced:
                try:
                    os.replace(previous_dir, wine_dir)
                except OSError:
                    # Se intanto un altro caricamento ha messo la sua foto, quella vecchia non serve più.
                    # Altrimenti è l'unica copia e resta dov'è.
                    if wine_dir.exists():
                        shutil.rmtree(previous_dir, ignore_errors=True)
            raise
    except BaseException:
        # Solo la cartella creata da questa richiesta.
        shutil.rmtree(temp_dir, ignore_errors=True)
        raise

    if replaced:
        shutil.rmtree(previous_dir, ignore_errors=True)

    return {
        "img_original": f"wine_assets/{wine_id}/{kind}/{orig_name}",
        "img_optimized": f"wine_assets/{wine_id}/{kind}/optimized.jpg",
        "img_thumb": f"wine_assets/{wine_id}/{kind}/thumb.webp",
    }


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


def _wine(cur, wine_id: int) -> dict:
    cur.execute(
        """
        SELECT
          qw.id AS wine_id,
          qw.winery_id,
          qw.wine_name,
          qw.lot,
          qw.vintage,
          w.name AS winery_name
        FROM qr_wines qw
        JOIN wineries w ON w.id = qw.winery_id
        WHERE qw.id=%s
        LIMIT 1
        """,
        (int(wine_id),),
    )
    r = cur.fetchone()

    if not r:
        raise HTTPException(404, "Vino non trovato")

    return r


def _asset(cur, wine_id: int, kind: str) -> dict:
    cur.execute(
        """
        SELECT id, img_original, img_optimized, img_thumb, updated_at
        FROM wine_assets
        WHERE wine_id=%s AND kind=%s
        LIMIT 1
        """,
        (int(wine_id), kind),
    )
    return cur.fetchone() or {}


def _image_card(wine_id: int, kind: str, asset: dict, wine_name: str = "", can_edit: bool = True) -> str:
    title = "Fronte" if kind == "front" else "Retro"
    alt = f"{title} – {wine_name}" if wine_name else title
    thumb = (asset.get("img_thumb") or "").strip()
    original = (asset.get("img_original") or "").strip()
    optimized = (asset.get("img_optimized") or "").strip()

    version = asset.get("updated_at") or ""
    try:
        thumb_readable = bool(thumb and verify_saved_asset({"thumb": thumb}))
    except (OSError, ValueError):
        thumb_readable = False
    if thumb_readable:
        preview = f"""
        <div class="imagesPreviewBox">
          <img src="{esc(versioned_upload_url(thumb, version))}" alt="{esc(alt)}">
        </div>
        """
        status = """
        <span class="pill pill-green">Immagine caricata</span>
        """
    else:
        preview = f"""
        <div class="imagesPlaceholder">
          <div class="imagesPlaceholderIcon">🖼️</div>
          <b>{esc(title)}</b>
          <span>Nessuna immagine caricata</span>
        </div>
        """
        status = """
        <span class="pill pill-muted">Da caricare</span>
        """

    tech_rows = ""
    if original or optimized or thumb:
        tech_rows = f"""
        <details class="imagesTechDetails"><summary>Dettagli tecnici (per l’assistenza)</summary>
        <div class="imagesTech">
          <div><span>Originale</span><b>{esc(original or "-")}</b></div>
          <div><span>Ottimizzata</span><b>{esc(optimized or "-")}</b></div>
          <div><span>Anteprima</span><b>{esc(thumb or "-")}</b></div>
        </div>
        </details>
        """

    delete_form = ""
    if thumb_readable and can_edit:
        delete_form = f"""
        <form method="post" action="/app/wine/{int(wine_id)}/images/delete"
              onsubmit="return confirm('Eliminare immagine {esc(title)}?');">
          <input type="hidden" name="kind" value="{esc(kind)}">
          <button class="btn btn-danger-soft" type="submit">Elimina</button>
        </form>
        """

    upload_form = ""
    if can_edit:
        upload_form = f"""
      <form method="post"
            action="/app/wine/{int(wine_id)}/images/upload"
            enctype="multipart/form-data"
            class="imagesUploadForm">
        <input type="hidden" name="kind" value="{esc(kind)}">

        <div>
          <label for="image-upload-{esc(kind)}">Scegli la foto ({esc(title)})</label>
          <input class="input" id="image-upload-{esc(kind)}" type="file" name="image" accept="image/png,image/jpeg,image/webp" required>
        </div>

        <button class="btn" type="submit">Carica la foto del {esc(title.lower())}</button>
      </form>"""

    return f"""
    <article class="card imagesCard">
      <div class="imagesCardHead">
        <div>
          <div class="imagesSmallLabel">Immagine etichetta</div>
          <div class="h2">{esc(title)}</div>
        </div>
        {status}
      </div>

      {preview}

      {upload_form}

      <div class="imagesCardActions">
        {delete_form}
      </div>

      {tech_rows}
    </article>
    """


def _can_edit(request: Request, winery_id: int, wine_id: int) -> bool:
    """The same checks made before every change, asked in advance to show only the commands that work."""
    try:
        user = require_any_role(request, ("winery", "studio", "admin"), winery_id=winery_id, need="edit")
        require_studio_wine_assignment(user, wine_id, "edit")
    except HTTPException as exc:
        if exc.status_code != 403:
            raise
        return False
    return True


@router.get("/app/wine/{wine_id}/images", response_class=HTMLResponse)
def images_page(request: Request, wine_id: int, msg: str = "", err: str = ""):
    user = require_any_role(request, ("winery", "studio", "admin"))
    role = (user.get("role") or "").lower().strip()
    uid = int(user["id"])

    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            balances = _balances(cur, uid)
            w = _wine(cur, int(wine_id))

    user = require_any_role(
        request,
        ("winery", "studio", "admin"),
        winery_id=int(w["winery_id"]),
        need="view",
    )
    require_studio_wine_assignment(user, int(wine_id), "view")
    can_edit = _can_edit(request, int(w["winery_id"]), int(wine_id))

    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            front = _asset(cur, int(wine_id), "front")
            back = _asset(cur, int(wine_id), "back")
            can_export = role != "studio" or int(wine_id) in studio_exportable_wines(cur, uid)

    actions = (
        pill(f"QR vino disponibili: {balances.get('wine', 0)}", "green") + " " +
        top_actions(
            (f"/app/wine/{int(wine_id)}", "Scheda vino"),
            ("/app/dashboard", "Dashboard"),
            ("/logout", "Esci"),
        )
    )

    wine_name = esc(w.get("wine_name") or "")
    winery_name = esc(w.get("winery_name") or "")
    lot = esc(w.get("lot") or "")
    vintage = esc(str(w.get("vintage") or "").strip())

    vintage_html = f"<span>Annata <b>{vintage}</b></span>" if vintage else ""
    lot_html = f"<span>Lotto <b>{lot}</b></span>" if lot else ""

    export_tab = export_step = ""
    export_note = f'<div class="note" style="margin-top:14px">{EXPORT_NOTE}</div>'
    if can_export:
        export_href, export_note = f"/app/wine/{int(wine_id)}/export", ""
        export_tab = f'<a class="imagesTab" href="{export_href}">Scarica il QR</a>'
        export_step = f"""<a href="{export_href}">
          <b>Scarica il QR</b>
          <small>File pronti per la stampa</small>
        </a>"""

    if can_edit:
        view_note, continue_mark = "", " data-images-continue"
        intro, photos_hint, data_hint = "Carica le immagini", "Carica fronte e retro", "Compila dati obbligatori"
        photo_help = """<div class="note" style="margin-top:18px">
        Il retro è facoltativo. Le foto non valide, troppo grandi o in un altro formato vengono rifiutate.
      </div>"""
        continue_help = """<div class="note" data-images-plain>«Continua» non salva le foto: caricale prima con il pulsante accanto a ogni foto.</div>"""
    else:
        view_note = f'<div class="note" style="margin-top:14px">Qui puoi solo guardare: se vuoi modificare, chiedi alla {winery_word(winery_name)}{winery_name} il permesso di modifica.</div>'
        continue_mark = photo_help = continue_help = ""
        intro, photos_hint, data_hint = "Qui trovi le immagini", "Guarda fronte e retro", "Guarda i dati del vino"

    body = f"""
    <section class="imagesWrap">
      <div class="imagesHero">
        <div>
          <div class="imagesEyebrow">Immagini etichetta</div>

          <h1 class="h1">Fronte e retro</h1>

          <div class="p">
            {intro} dell’etichetta per il lotto <b>{wine_name}</b>
            della {winery_word(winery_name)}<b>{winery_name}</b>.
          </div>

          <div class="imagesMeta">
            {vintage_html}
            {lot_html}
          </div>

          <div id="page-message">{banner(_DONE.get(msg, msg), err)}</div>
          {view_note}
        </div>

        <div class="imagesHeroCard">
          <div class="imagesHeroCardTitle">Foto accettate</div>

          <div class="imagesRules">
            <div><b>JPG / PNG / WebP</b><span>Formati accettati</span></div>
            <div><b>Max 5MB</b><span>Limite per file</span></div>
            <div><b>Controllo automatico</b><span>Verifichiamo che il file sia una vera immagine</span></div>
          </div>
        </div>
      </div>

      {render_guided_stepper(int(wine_id), "images", without_problems(completed_steps(int(wine_id)), saved_problems(int(wine_id)) or []))}

      <div class="imagesTabs">
        <a class="imagesTab" href="/app/wine/{int(wine_id)}">Riepilogo</a>
        <a class="imagesTab active" href="/app/wine/{int(wine_id)}/images">Immagini</a>
        <a class="imagesTab" href="/app/wine/{int(wine_id)}/compliance">Dati obbligatori</a>
        {export_tab}
      </div>

      <div class="imagesFlow">
        <a class="active" href="/app/wine/{int(wine_id)}/images">
          <b>Immagini</b>
          <small>{photos_hint}</small>
        </a>

        <a href="/app/wine/{int(wine_id)}/compliance">
          <b>Dati obbligatori</b>
          <small>{data_hint}</small>
        </a>

        {export_step}
      </div>
      {export_note}

      <div class="imagesGrid">
        {_image_card(int(wine_id), "front", front, str(w.get("wine_name") or ""), can_edit)}
        {_image_card(int(wine_id), "back", back, str(w.get("wine_name") or ""), can_edit)}
      </div>

      {photo_help}

      <div class="complianceActions" style="display:flex;gap:10px;justify-content:flex-end;margin-top:18px">
        <a class="btn" href="/app/wine/{int(wine_id)}">Indietro</a>
        <a class="btn btn-primary" href="/app/wine/{int(wine_id)}/review"{continue_mark}>Continua</a>
      </div>
      {continue_help}
      <script>
      (() => {{
        // Every photo chosen on the page is saved, whichever button is pressed.
        const forms=Array.from(document.querySelectorAll('.imagesUploadForm'));
        const next=document.querySelector('[data-images-continue]');
        if(!next) return;  // only viewing: "Continua" is a plain link
        const box=document.getElementById('page-message');
        // Without this script the page keeps the plain link and the note that explains it.
        next.textContent='Salva e continua';
        document.querySelector('[data-images-plain]').remove();
        const chosen=()=>forms.filter(form=>form.elements.image.files.length);
        let busy=false;
        const fail=text=>{{
          busy=false; next.removeAttribute('aria-disabled');
          const note=document.createElement('div');
          note.className='note note-err'; note.setAttribute('role','alert'); note.textContent=text;
          box.replaceChildren(note); note.scrollIntoView({{block:'center'}});
        }};
        const saveAll=async after=>{{
          if(busy) return;
          busy=true; next.setAttribute('aria-disabled','true');
          let last='';
          for(const form of chosen()) {{
            let response;
            try {{response=await fetch(form.action,{{method:'POST',body:new FormData(form),credentials:'same-origin'}})}}
            catch (_) {{return fail('Non siamo riusciti a caricare la foto. Controlla la connessione e riprova.')}}
            const type=response.headers.get('content-type')||'';
            if(response.status===403) return fail((await response.text()).includes('Pagina scaduta')
              ?'Foto non caricata: la pagina è rimasta aperta troppo a lungo. Ricaricala e riprova.'
              :'Foto non caricata: non hai il permesso di modificare questo vino. Chiedilo alla cantina.');
            if(!response.ok) return fail(type.includes('text/plain')?await response.text():'Non siamo riusciti a caricare la foto. Riprova.');
            last=response.url;
            if(new URL(last).pathname!==location.pathname) return fail('Foto non caricata: la sessione è scaduta. Accedi di nuovo in un’altra scheda, poi riprova qui.');
            if(new URL(last).searchParams.has('err')) {{location.href=last; return}}
            form.reset();
          }}
          location.href=after||last;
        }};
        forms.forEach(form=>form.addEventListener('submit',event=>{{
          event.preventDefault(); saveAll('');
        }}));
        next.addEventListener('click',event=>{{
          if(busy||chosen().length) {{event.preventDefault(); saveAll(next.href)}}
        }});
        window.addEventListener('pageshow',()=>{{busy=false; next.removeAttribute('aria-disabled')}});
        window.addEventListener('beforeunload',event=>{{
          if(!busy&&chosen().length) {{event.preventDefault(); event.returnValue=''}}
        }});
        if(box.querySelector('.note')) box.scrollIntoView({{block:'center'}});
      }})();
      </script>

      <style>
        .imagesWrap {{
          max-width:1180px;
          margin:0 auto;
        }}

        .imagesHero {{
          border:1px solid rgba(2,8,23,.08);
          border-radius:28px;
          overflow:hidden;
          box-shadow:0 24px 80px rgba(2,8,23,.08);
          background:
            radial-gradient(circle at 8% 12%, rgba(191,245,230,.58), transparent 34%),
            radial-gradient(circle at 92% 8%, rgba(207,232,255,.58), transparent 34%),
            linear-gradient(135deg,rgba(255,255,255,.96),rgba(248,252,250,.92));
          padding:30px;
          display:grid;
          grid-template-columns:minmax(0,1.35fr) 320px;
          gap:24px;
          align-items:end;
        }}

        .imagesEyebrow {{
          display:inline-flex;
          padding:7px 12px;
          border-radius:999px;
          background:rgba(20,184,166,.10);
          color:#0f766e;
          font-size:12px;
          font-weight:950;
          letter-spacing:.08em;
          text-transform:uppercase;
        }}

        .imagesMeta {{
          display:flex;
          gap:10px;
          flex-wrap:wrap;
          margin-top:16px;
        }}

        .imagesMeta span {{
          display:inline-flex;
          padding:8px 11px;
          border-radius:999px;
          background:rgba(255,255,255,.72);
          border:1px solid rgba(2,8,23,.07);
          color:#475569;
          font-size:12px;
          font-weight:850;
        }}

        .imagesMeta b {{
          color:#0f172a;
          margin-left:4px;
        }}

        .imagesHeroCard {{
          border:1px solid rgba(2,8,23,.08);
          background:rgba(255,255,255,.72);
          border-radius:24px;
          padding:18px;
          box-shadow:0 18px 45px rgba(2,8,23,.06);
        }}

        .imagesHeroCardTitle {{
          color:#64748b;
          font-size:12px;
          font-weight:950;
          text-transform:uppercase;
          letter-spacing:.08em;
        }}

        .imagesRules {{
          display:grid;
          gap:10px;
          margin-top:14px;
        }}

        .imagesRules div {{
          border:1px solid rgba(2,8,23,.07);
          border-radius:17px;
          padding:12px;
          background:rgba(255,255,255,.68);
        }}

        .imagesRules b {{
          display:block;
          font-size:14px;
          font-weight:950;
        }}

        .imagesRules span {{
          display:block;
          margin-top:3px;
          color:#64748b;
          font-size:12px;
          font-weight:750;
        }}

        .imagesTabs {{
          display:flex;
          gap:10px;
          flex-wrap:wrap;
          margin-top:18px;
        }}

        .imagesTab {{
          display:inline-flex;
          align-items:center;
          justify-content:center;
          padding:12px 16px;
          border-radius:18px;
          border:1px solid rgba(2,8,23,.08);
          background:rgba(255,255,255,.76);
          font-weight:950;
          box-shadow:0 12px 30px rgba(2,8,23,.04);
        }}

        .imagesTab.active {{
          background:linear-gradient(135deg,rgba(191,245,230,.95),rgba(207,232,255,.88));
          border-color:rgba(20,184,166,.18);
        }}

        .imagesFlow {{
          display:grid;
          grid-template-columns:repeat(3,minmax(0,1fr));
          gap:14px;
          margin-top:18px;
        }}

        .imagesFlow a {{
          display:flex;
          gap:12px;
          align-items:flex-start;
          border:1px solid rgba(2,8,23,.08);
          border-radius:22px;
          padding:16px;
          background:rgba(255,255,255,.78);
          box-shadow:0 12px 30px rgba(2,8,23,.04);
        }}

        .imagesFlow a.active {{
          background:linear-gradient(135deg,rgba(191,245,230,.78),rgba(207,232,255,.62));
          border-color:rgba(20,184,166,.18);
        }}

        .imagesUploadForm > div {{
          width:100%;
        }}

        .imagesFlow b {{
          display:block;
          font-size:15px;
          font-weight:950;
        }}

        .imagesFlow small {{
          display:block;
          margin-top:3px;
          color:#64748b;
          font-size:12px;
          font-weight:750;
          line-height:1.35;
        }}

        .imagesGrid {{
          display:grid;
          grid-template-columns:1fr 1fr;
          gap:18px;
          margin-top:18px;
        }}

        .imagesCard {{
          padding:22px;
        }}

        .imagesCardHead {{
          display:flex;
          justify-content:space-between;
          gap:14px;
          align-items:flex-start;
          margin-bottom:16px;
        }}

        .imagesSmallLabel {{
          color:#64748b;
          font-size:12px;
          font-weight:950;
          text-transform:uppercase;
          letter-spacing:.08em;
        }}

        .imagesPreviewBox {{
          border:1px solid rgba(2,8,23,.08);
          border-radius:22px;
          overflow:hidden;
          background:#fff;
        }}

        .imagesPreviewBox img {{
          width:100%;
          height:340px;
          object-fit:cover;
          display:block;
        }}

        .imagesPlaceholder {{
          min-height:300px;
          border:1px dashed rgba(2,8,23,.16);
          border-radius:22px;
          background:
            radial-gradient(circle at 20% 10%, rgba(191,245,230,.45), transparent 50%),
            rgba(255,255,255,.70);
          display:flex;
          align-items:center;
          justify-content:center;
          flex-direction:column;
          text-align:center;
          padding:24px;
        }}

        .imagesPlaceholderIcon {{
          width:58px;
          height:58px;
          border-radius:20px;
          display:flex;
          align-items:center;
          justify-content:center;
          background:linear-gradient(135deg,rgba(191,245,230,.85),rgba(207,232,255,.85));
          font-size:26px;
          margin-bottom:12px;
        }}

        .imagesPlaceholder b {{
          font-size:17px;
          font-weight:950;
        }}

        .imagesPlaceholder span {{
          color:#64748b;
          font-size:13px;
          font-weight:750;
          margin-top:4px;
        }}

        .imagesUploadForm {{
          margin-top:16px;
          display:grid;
          grid-template-columns:minmax(0,1fr);
          gap:12px;
          justify-items:start;
        }}

        .imagesCardActions {{
          margin-top:12px;
          display:flex;
          gap:10px;
          flex-wrap:wrap;
        }}

        .imagesTech {{
          margin-top:16px;
          display:grid;
          gap:8px;
          padding:12px;
          border:1px solid rgba(2,8,23,.07);
          border-radius:18px;
          background:rgba(255,255,255,.65);
        }}

        .imagesTech div {{
          min-width:0;
        }}

        .imagesTech span {{
          display:block;
          color:#64748b;
          font-size:11px;
          font-weight:950;
          text-transform:uppercase;
          letter-spacing:.06em;
        }}

        .imagesTech b {{
          display:block;
          margin-top:3px;
          font-size:12px;
          font-weight:800;
          word-break:break-word;
        }}

        @media(max-width:980px) {{
          .imagesHero,
          .imagesGrid {{
            grid-template-columns:1fr;
          }}

          .imagesFlow {{
            grid-template-columns:1fr;
          }}
        }}

        @media(max-width:640px) {{
          .imagesHero,
          .imagesCard {{
            padding:22px;
          }}

          .imagesUploadForm .btn,
          .imagesCardActions .btn,
          .imagesCardActions form,
          .imagesCardActions button,
          .imagesCardHead .btn {{
            width:100%;
          }}

          .imagesCardHead {{
            flex-direction:column;
            align-items:flex-start;
          }}
        }}
      </style>
    </section>
    """

    return HTMLResponse(page(
        title="QRFACILE · Immagini",
        subtitle="Immagini lotto",
        body_html=body,
        actions_html=actions,
        user_email=user.get("email", ""),
        role=role,
        credits=balances,
    ))


@router.post("/app/wine/{wine_id}/images/upload")
async def images_upload(request: Request, wine_id: int, kind: str = Form(...), image: UploadFile = File(...)):
    require_csrf_or_same_origin(request)
    kind = (kind or "").strip().lower()

    if kind not in ("front", "back"):
        raise HTTPException(400, "kind non valido")

    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            w = _wine(cur, int(wine_id))

    user = require_any_role(
        request,
        ("winery", "studio", "admin"),
        winery_id=int(w["winery_id"]),
        need="edit",
    )
    require_studio_wine_assignment(user, int(wine_id), "edit")

    ctype = (image.content_type or "").lower().strip()

    if ctype and ctype not in ALLOWED_CONTENT_TYPES:
        return _error(wine_id, "Formato non accettato. Usa JPG, PNG o WebP. Le foto HEIC degli iPhone vanno prima convertite in JPG.")

    try:
        data = await image.read(MAX_UPLOAD_BYTES + 1)
    except Exception:
        data = b""
    if len(data) > MAX_UPLOAD_BYTES:
        data = None

    if data is None:
        return _error(wine_id, "La foto supera 5 MB. Scegline una più leggera.")

    if not data:
        return _error(wine_id, "Il file è vuoto. Scegli un’altra foto.")

    return await in_image_thread(_store_photo, int(wine_id), kind, image.filename or "", data)


def _store_photo(wine_id: int, kind: str, filename: str, data: bytes) -> RedirectResponse:
    fmt = _validate_image_bytes(data)

    if not fmt:
        return _error(wine_id, "Immagine non valida: il file è rovinato, troppo grande o non è una foto. Usa JPG, PNG o WebP.")

    ext = _safe_ext(filename)

    if ext not in ALLOWED_EXT:
        ext = _ext_from_format(fmt)
    else:
        ext = _ext_from_format(fmt)

    try:
        paths = _save_images(int(wine_id), kind, data, ext)
    except Exception:
        logger.exception("Elaborazione immagine fallita wine_id=%s kind=%s", wine_id, kind)
        return _error(wine_id, _NOT_SAVED)

    try:
        verify_saved_asset(paths)
    except (OSError, ValueError):
        logger.exception("Verifica file immagine fallita wine_id=%s kind=%s paths=%s", wine_id, kind, paths)
        return _error(wine_id, _NOT_SAVED)

    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                INSERT INTO wine_assets (wine_id, kind, img_original, img_optimized, img_thumb, updated_at)
                VALUES (%s,%s,%s,%s,%s,%s)
                ON CONFLICT (wine_id, kind) DO UPDATE SET
                  img_original=EXCLUDED.img_original,
                  img_optimized=EXCLUDED.img_optimized,
                  img_thumb=EXCLUDED.img_thumb,
                  updated_at=GREATEST(EXCLUDED.updated_at, wine_assets.updated_at + 1)
                """,
                (
                    int(wine_id),
                    kind,
                    paths["img_original"],
                    paths["img_optimized"],
                    paths["img_thumb"],
                    now(),
                ),
            )
            if cur.rowcount != 1:
                conn.rollback()
                return _error(wine_id, _NOT_SAVED)
            cur.execute(
                """SELECT img_original, img_optimized, img_thumb, updated_at FROM wine_assets
                   WHERE wine_id=%s AND kind=%s LIMIT 1""",
                (int(wine_id), kind),
            )
            persisted = cur.fetchone() or {}
            if any(persisted.get(key) != value for key, value in paths.items()):
                conn.rollback()
                return _error(wine_id, _NOT_SAVED)
            conn.commit()

    return RedirectResponse(f"/app/wine/{wine_id}/images?msg=Caricato", status_code=303)


@router.post("/app/wine/{wine_id}/images/delete")
def images_delete(request: Request, wine_id: int, kind: str = Form(...)):
    require_csrf_or_same_origin(request)
    kind = (kind or "").strip().lower()

    if kind not in ("front", "back"):
        raise HTTPException(400, "kind non valido")

    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            w = _wine(cur, int(wine_id))

    user = require_any_role(
        request,
        ("winery", "studio", "admin"),
        winery_id=int(w["winery_id"]),
        need="edit",
    )
    require_studio_wine_assignment(user, int(wine_id), "edit")

    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                "DELETE FROM wine_assets WHERE wine_id=%s AND kind=%s",
                (int(wine_id), kind),
            )
            conn.commit()

    try:
        folder = str(get_uploads_dir() / "wine_assets" / str(wine_id) / kind)

        for fn in ("optimized.jpg", "thumb.webp"):
            p = os.path.join(folder, fn)
            if os.path.exists(p):
                os.remove(p)

        if os.path.isdir(folder):
            for fn in os.listdir(folder):
                if fn.startswith("original."):
                    p = os.path.join(folder, fn)
                    try:
                        os.remove(p)
                    except Exception:
                        pass

    except Exception:
        pass

    return RedirectResponse(f"/app/wine/{wine_id}/images?msg=Eliminato", status_code=303)
