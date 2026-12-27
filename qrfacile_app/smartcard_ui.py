"""SmartCard Social. All private routes share the card's print permissions."""

from html import escape

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from . import business_card_social as art
from . import smartcard_trial as trial
from .business_card import document

router = APIRouter()
ROOT = "/app/business-cards/{slug}/social"


def published(request, slug):
    from . import business_card_ui as cards

    uid = cards.owner(request)
    row = cards.card_row(slug, uid)
    if row["owner_user_id"] != uid or not row["published"] or row["suspended_at"]:
        raise HTTPException(404)
    trial.require(uid)
    return row["published"], cards.public_url(request, slug)


@router.get("/c/{slug}/social/{stamp}.png")
def og_image(request: Request, slug: str, stamp: str):
    from . import business_card_ui as cards

    cards.guard()
    data = cards.card_row(slug)["published"]
    url = cards.public_url(request, slug)
    if stamp != art.version(data, url):
        raise HTTPException(404)
    return Response(
        art.asset(data, url, art.theme(data), "link"),
        media_type="image/png",
        headers=cards.PRIVATE,
    )


@router.get(ROOT + "/{style}/{file}")
def download(
    request: Request,
    slug: str,
    style: str,
    file: str,
    v: str = "",
    save: bool = False,
    side: str = "left",
):
    from . import business_card_ui as cards

    data, url = published(request, slug)
    if (
        side not in ("left", "right")
        or style not in art.THEMES
        or v != art.version(data, url)
    ):
        raise HTTPException(404)
    if file == "kit.zip":
        payload, mime = art.archive(data, url, style, side), "application/zip"
    elif file == "profilo-discreto.png":
        payload, mime = art.portrait(data, url, side).png, "image/png"
        if not payload:
            raise HTTPException(404)
    elif file == "firma.html":
        payload, mime = art.signature(data, url, style), "text/html"
    elif file.endswith(".png") and file[:-4] in art.FORMATS:
        payload, mime = art.asset(data, url, style, file[:-4]), "image/png"
    else:
        raise HTTPException(404)
    disposition = "attachment" if save or mime != "image/png" else "inline"
    return Response(
        payload,
        media_type=mime,
        headers={
            **cards.PRIVATE,
            "Content-Disposition": f'{disposition}; filename="smartcard-{style}-{file}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


CSS = """
main{max-width:1120px;padding:24px}body{background:#f5f5ef;color:#143633}
.sc-head{color:inherit;background:transparent;padding:16px 0}
.sc-head h1{font-size:clamp(34px,5vw,58px);letter-spacing:-.055em;line-height:1.04;margin:16px 0}
.sc-tag{font-size:12px;letter-spacing:2px;font-weight:750;color:#286759}
.sc-wrap{display:grid;grid-template-columns: minmax(0,1.35fr) minmax(285px,1fr);gap:24px;align-items:start}
.sc-panel{background:white;border:1px solid #dfe4de;border-radius:22px;padding:22px;min-width:0}
.sc-panel h2{margin:0 0 12px;font-size:21px}
.sc-preview{border-radius:16px;background:#e4e9e3;display:grid;place-items:center;min-height:290px;padding:16px}
.sc-preview img{max-height:520px;display:block;box-shadow:0 10px 24px #12292018}
.sc-row{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:12px 0}
.sc-row a,.sc-row button{font:600 14px/1.35 system-ui;color:#164b41;padding:12px;border-radius:12px;border:1px solid #c7d7d1;min-height:44px;background:white;margin:0;text-decoration:none}
.sc-row .chosen,.sc-row .download{color:white;background:#075948;border-color:#075948}
.sc-name{font-weight:700;overflow-wrap:anywhere}#copy{white-space:pre-line;overflow-wrap:anywhere;background:#f3f5f2;padding:16px;border-radius:12px;font-size:15px}
.sc-list{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;margin-top:12px}
.sc-list button{border:1px solid #d9e2dd;margin:0;font:600 13px system-ui;min-width:0;padding:9px 3px;border-radius:12px;color:#143633}
.sc-list img{height:65px;display:block;margin:0 auto 6px;object-fit:contain}
.sc-list button[aria-pressed=true]{outline:2px solid #09775b;background:#f0faf4}
.sc-panel small{display:block;font-size:13px;font-weight:400}
.sc-panel hr{margin:24px 0;border:none;border-top:1px solid #dce5df}
.sc-panel summary{cursor:pointer;font-weight:700;padding:10px 0}
.sc-portrait{display:flex;gap:14px;align-items:end;margin:16px 0}
.sc-portrait img{border-radius:50%;height:auto}
.sc-portrait img:first-child{width:min(284px,calc(100% - 62px))}
#scan-file{max-width:100%;padding:8px 0}
#ritratto strong{display:block;color:#175951;margin:12px 0}
#feedback{color:#175951;font-weight:bold}
@media(max-width:740px){main{padding:14px}.sc-wrap{grid-template-columns:100%;gap:14px}.sc-panel{padding:15px}.sc-preview img{max-height:380px}.sc-list button{font-size:12px;overflow-wrap:anywhere}.sc-list small{font-size:11px}}
"""


@router.get(ROOT)
def dashboard(request: Request, slug: str, style: str = "", side: str = "left"):
    from . import business_card_ui as cards

    try:
        data, url = published(request, slug)
    except HTTPException as error:
        if error.status_code != 403 or not trial.enabled():
            raise
        from .business_card_ui import owner

        owner(request)
        return RedirectResponse("/app/business-cards#smartcard", status_code=303)
    style = style or art.theme(data)
    if side not in ("left", "right") or style not in art.THEMES:
        raise HTTPException(404)
    back = "/app/business-cards/" + slug
    base = f"{back}/social/{style}/"
    stamp = art.version(data, url)

    def src(k):
        return base + k + ".png?v=" + stamp

    side_param = "&amp;side=right" if side == "right" else ""
    options = "".join(
        f'<a href="?style={k}{side_param}" class="{"chosen" if k == style else ""}" aria-current="{"true" if k == style else "false"}">{v}</a>'
        for k, v in art.THEMES.items()
    )
    buttons = "".join(
        f'<button type="button" data-kind="{k}" aria-pressed="{"true" if k == "post" else "false"}"><img src="{src(k)}" alt="">{label}<small>{w} × {height}</small></button>'
        for k, (label, w, height) in art.FORMATS.items()
    )
    avatar = art.portrait(data, url, side)
    photo = f"{base}profilo-discreto.png?v={stamp}&amp;side={side}"
    controls = ""
    if data.get("photo"):
        controls = (
            '<div class="sc-row">'
            + "".join(
                f'<a class="{"chosen" if side == key else ""}" href="?style={style}&amp;side={key}#ritratto">{label}</a>'
                for key, label in (("left", "QR a sinistra"), ("right", "QR a destra"))
            )
            + "</div>"
        )
    preview = ""
    if avatar.png:
        preview = f"""<div class="sc-portrait"><img src="{photo}" alt="Foto profilo ingrandita con QR"><img width="48" src="{photo}" alt="Miniatura"></div>
        <div class="sc-row"><a class="download" href="{photo}&amp;save=1" download>Scarica foto · 1080 × 1080</a></div>"""
    name = escape(art.identity(data))
    html = f"""<style>{CSS}</style><header class="sc-head"><a href="{back}">← Gestisci biglietto</a>
    <h1>SmartCard Social</h1><div class="sc-tag">SCHEDA PUBBLICATA</div><div class="sc-name">{name}</div></header>
    <div class="sc-wrap"><section class="sc-panel"><h2>Scegli lo stile</h2>
    <nav class="sc-row" aria-label="Stile del kit">{options}</nav>
    <div class="sc-preview"><img id="hero" src="{src("post")}" alt="Post quadrato"></div>
    <div class="sc-list">{buttons}</div>
    <div class="sc-row"><a class="download" id="single" download href="{src("post")}&amp;save=1">Scarica PNG</a>
    <a download href="{base}firma.html?v={stamp}">Firma HTML</a></div>
    <small>Il profilo mostra il ritaglio circolare. Il file scaricato è quadrato. I colori e il modello predefinito si modificano nel biglietto.</small></section>
    <section class="sc-panel" id="ritratto"><h2>Foto profilo con QR discreto</h2>
    <p>Un’unica foto per LinkedIn, WhatsApp, Instagram e Facebook.</p>
    {preview}{controls}<strong>{avatar.message}</strong>
    <small>Simulazione locale. Controlla che il volto sia libero. Dopo il caricamento apri la foto ingrandita e scansiona uno screenshot dalla galleria. La compressione può cambiare e le miniature possono essere illeggibili.</small>
    <details id="scan-photo" hidden><summary>Verifica la foto dopo il caricamento</summary>
    <label>Seleziona uno screenshot del profilo ingrandito. Rimane sul dispositivo.
    <input type="file" accept="image/png,image/jpeg,image/webp" id="scan-file"></label>
    <p role="status" id="scan-result"></p></details>
    <hr><h2>Condividi il tuo contatto</h2>
    <div id="copy">{escape(art.caption(data, url))}</div>
    <div class="sc-row"><button type="button" class="chosen" id="share">Condividi</button>
    <button type="button" id="copyLink">Copia link</button><button type="button" id="copyText">Copia testo</button></div>
    <div id="feedback" role="status"></div>
    <a id="contact" href="{escape(url)}">Apri il biglietto</a><hr>
    <h2>Scarica immagini</h2><p>Il kit contiene cinque formati, firma email, testo e link permanente.</p>
    <div class="sc-row"><a class="download" download href="{base}kit.zip?v={stamp}&amp;side={side}">Scarica tutto · ZIP</a></div>
    <small>Alla pubblicazione aggiorniamo il kit. Le immagini già condivise restano statiche. I social possono conservare una vecchia anteprima del link.</small><hr>
    <details open><summary>Come usarlo sui social</summary>
    <p>Accompagna sempre l’immagine con il link. Lo zoom non lo rende cliccabile.</p>
    <p><b>Instagram</b> · Aggiungi il link in bio o incollalo nello sticker Link della storia.</p>
    <p><b>WhatsApp</b> · Invia il testo insieme alla foto. Per lo stato usa Storia.</p>
    <p><b>Facebook e LinkedIn</b> · Incolla il link nel post e controlla l’anteprima.</p>
    <p><b>Galleria</b> · Apri lo screenshot e usa il riconoscimento QR del telefono, se disponibile. Per le miniature usa il link.</p>
    <p><b>Email</b> · Importa la firma HTML oppure inserisci il PNG e collega l’immagine al biglietto. Lascia anche il link in chiaro.</p></details>
    </section></div><script src="/static/smartcard-social.js" defer></script>"""
    return HTMLResponse(document("SmartCard Social", html), headers=cards.PRIVATE)


@router.post("/app/business-cards/social/trial/start")
async def start_trial(request: Request):
    from . import business_card_ui as cards

    if not trial.enabled():
        raise HTTPException(404)
    uid = cards.owner(request)
    cards.require_csrf(request, (await request.form()).get("csrf_token") or "")
    trial.status(uid, activate=True)
    return RedirectResponse(
        "/app/business-cards#smartcard", status_code=303, headers=cards.PRIVATE
    )
