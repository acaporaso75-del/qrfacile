"""Opt-in trial for private exports. Never gate existing public contacts or Wine."""

import os
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from . import smartcard_sales as sales


def enabled():
    return os.getenv("QRFACILE_SMARTCARD_TRIAL") == "1"


def status(uid, activate=False):
    from .business_card_ui import db

    with db() as conn, conn.cursor() as cur:
        if activate:
            cur.execute(
                "INSERT INTO smartcard_trials (owner_id) VALUES (%s) ON CONFLICT (owner_id) DO NOTHING",
                (uid,),
            )
        cur.execute(
            """SELECT expires_at, expires_at > CURRENT_TIMESTAMP AS active
                       FROM smartcard_trials WHERE owner_id=%s""",
            (uid,),
        )
        return cur.fetchone()


def require(uid):
    if enabled() and not (status(uid) or {}).get("active"):
        if sales.enabled(os.getenv("PAYPAL_MODE")):
            row, count = sales.access(uid)
            if row and count <= row["seats"]:
                return
        raise HTTPException(
            403, "Apri Biglietti da visita per controllare la prova SmartCard Social."
        )


PRICES = """<strong>Prezzi dopo la prova · IVA inclusa</strong>
<p>Individuale 9,90 € all’anno · Team 5 persone 39,90 € all’anno · Team 10 persone 69,90 € all’anno.
Grafica AI facoltativa 4,90 € una tantum. La grafica AI non è inclusa.</p>"""


def panel(request, uid):
    from .business_card_ui import form_token

    row = status(uid)
    if row:
        end = (
            row["expires_at"]
            .astimezone(ZoneInfo("Europe/Rome"))
            .strftime("%d/%m/%Y alle %H:%M")
        )
        action = (
            ("Prova attiva fino al " if row["active"] else "Prova terminata il ")
            + end
            + " (ora italiana)."
        )
        if not row["active"]:
            if sales.enabled(os.getenv("PAYPAL_MODE")):
                action += sales.panel(request, uid)
            else:
                action += "<p>Acquisti non ancora disponibili.</p>"
    else:
        action = f"""<form method="post" action="/app/business-cards/social/trial/start">{form_token(request)}
        <button type="submit">Attiva 90 giorni gratis</button></form>"""
    return f"""<section class="card" id="smartcard"><h2>SmartCard Social</h2>
    <p>Pubblica il biglietto con la tua foto, poi apri SmartCard Social e scarica il kit.</p>
    {action}<p>Una prova per account. Nessun rinnovo automatico, addebito o consumo di crediti.
    Alla scadenza si fermano i download social. Il QR e il biglietto pubblicato restano attivi.</p>
    <details><summary>Consulta i prezzi</summary>{PRICES}</details></section>"""


def hero():
    from .modules import switches

    link = 'style="color:inherit;font-weight:700;text-decoration:underline !important;text-underline-offset:.15em"'
    # The company registration exists only while QRFacile Link is on.
    signup = (
        f"""Per aziende, professionisti, cantine e studi. Non hai un account?
    <a href="/register-business" {link}>Registrati gratis</a>."""
        if switches.is_enabled("link")
        else f"""Hai una cantina o uno studio grafico e non hai un account? Registrati come
    <a href="/register-winery" {link}>cantina</a> o <a href="/register-studio" {link}>studio</a>."""
    )
    return (
        """<section class="sc-launch" aria-labelledby="sc-title">
    <div><small>QRFacile · SmartCard Social</small>
    <h1 id="sc-title">La tua foto profilo diventa il tuo biglietto da visita.</h1>
    <p>Un QR discreto nella tua foto per LinkedIn, WhatsApp, Instagram e Facebook.
    Chi lo scansiona apre il tuo biglietto e può salvarti in rubrica.</p>
    <a class="sc-action" href="/app/business-cards#smartcard">Prova gratis per 90 giorni →</a>
    <p>"""
        + signup
        + """</p>
    <p><b>Nessun rinnovo automatico.</b> La prova parte quando la attivi nel tuo account.</p>
    <details><summary>Prezzi e funzionamento</summary>"""
        + PRICES
        + """<p>La miniatura può essere illeggibile. Apri la foto ingrandita e verifica il QR dopo il caricamento. Condividi anche il link.</p></details>
    </div><figure><img alt="Esempio di ritratto con QR discreto in basso a sinistra" src="/static/smartcard-demo.png" width="320" height="320"><figcaption>Esempio · Scansiona per scoprire SmartCard</figcaption></figure>
    </section><style>
    .sc-launch{display:grid;grid-template-columns:1.55fr 1fr;gap:24px;padding:clamp(22px,4vw,54px);align-items:center;color:#fffdf6;background:linear-gradient(124deg,#12312f,#10594d);border-radius:24px;margin:12px auto 24px}
    .sc-launch h1{color:inherit;font:500 clamp(32px,4.2vw,58px)/1.06 Georgia,serif;letter-spacing:-.03em;margin:16px 0}
    .sc-launch p,.sc-launch strong,.sc-launch b{color:inherit;line-height:1.5}
    .sc-launch small,.sc-launch summary{color:#fae0aa;font-weight:700;cursor:pointer}
    .sc-launch figure{margin:0;text-align:center}.sc-launch img{width:min(100%,320px);height:auto;border-radius:50%;border:3px solid #fae0aa}
    .sc-launch figcaption{font-size:13px;margin-top:12px}
    .sc-launch .sc-action{display:inline-block;color:#12312f;background:#fae0aa;text-decoration:none;padding:14px 18px;font-weight:bold;border-radius:12px}
    @media(max-width:720px){.sc-launch{grid-template-columns:minmax(0,1fr)}.sc-launch img{max-width:244px}}
    </style>"""
    )
