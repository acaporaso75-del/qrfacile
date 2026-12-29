# /opt/qrfacile/qrfacile_app/start_ui.py
from urllib.parse import quote

from fastapi import APIRouter, Request, Form
from fastapi.responses import HTMLResponse, RedirectResponse
from psycopg.rows import dict_row

from qrfacile_app.auth_core import require_any_role
from qrfacile_app.business_card_ui import available as cards_available
from qrfacile_app.marketing_ui import enabled as marketing_enabled
from qrfacile_app.csrf_core import require_csrf_or_same_origin
from qrfacile_app.db import pg
from qrfacile_app.ui_shell import LINK_OFF, page, top_actions, esc
from qrfacile_app.ui_layout import pill
from qrfacile_app.modules import switches
from qrfacile_app.modules.account import modules_for, remember_module

from qrfacile_app.start_examples import CSS as EXAMPLE_CSS, example

from qrfacile_app.ai_design import SAMPLES, enabled as ai_enabled
from qrfacile_app.g5_persona import is_collaborator

router = APIRouter()
from qrfacile_app.module_plans import enabled as plans_enabled
if plans_enabled():
    from qrfacile_app.module_plan_ui import router as plans_router
    router.include_router(plans_router)

if ai_enabled():
    from qrfacile_app.ai_studio import router as ai_router

    from qrfacile_app.ai_trial import router as trial_router

    router.include_router(ai_router)
    router.include_router(trial_router)


VERTICALS = (
    ("menu", "Menù", "Aggiorna la carta e i prezzi senza ristampare il QR.", "🍽️"),
    ("quiz", "Quiz e formazione", "Crea un quiz e permetti ai partecipanti di verificare le risposte.", "🎓"),
    ("warehouse", "Magazzino", "Ritrova gli articoli e le ubicazioni con QR privati.", "📦"),
    ("events", "Eventi", "Pubblica il programma e aggiorna orari e sale.", "📅"),
)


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


def _tile(
    mode: str,
    title: str,
    desc: str,
    icon: str,
    tag: str = "",
    cta: str = "",
    credit_label: str = "",
    credit_value: int | None = None,
    disabled: bool = False,
) -> str:
    tag_html = ""
    if tag:
        tag_color = "#0f766e"
        tag_bg = "rgba(20,184,166,.10)"
        if "prova" in tag.lower():
            tag_color = "#1d4ed8"
            tag_bg = "rgba(59,130,246,.10)"
        if "arrivo" in tag.lower():
            tag_color = "#64748b"
            tag_bg = "rgba(100,116,139,.10)"

        tag_html = f"""
        <div style="
          display:inline-flex;
          align-items:center;
          width:max-content;
          padding:5px 9px;
          border-radius:999px;
          background:{tag_bg};
          color:{tag_color};
          font-size:11px;
          font-weight:900;
          letter-spacing:.06em;
          text-transform:uppercase;
          margin-bottom:10px;
        ">
          {esc(tag)}
        </div>
        """

    credit_html = ""
    if credit_label and credit_value is not None:
        credit_html = f"""
          <div style="
            margin-top:14px;
            display:inline-flex;
            align-items:center;
            gap:8px;
            padding:8px 10px;
            border-radius:12px;
            background:rgba(248,250,252,.92);
            border:1px solid rgba(2,8,23,.07);
            color:#334155;
            font-size:13px;
            font-weight:850;
          ">
            <span>{esc(credit_label)}</span>
            <b style="font-size:16px;color:#0f172a">{int(credit_value)}</b>
          </div>
        """

    cta_html = ""
    if cta:
        cta_html = f"""
          <div style="
            margin-top:16px;
            display:inline-flex;
            align-items:center;
            justify-content:center;
            width:max-content;
            max-width:100%;
            padding:10px 13px;
            border-radius:14px;
            background:{'rgba(148,163,184,.12)' if disabled else 'rgba(15,118,110,.10)'};
            color:{'#64748b' if disabled else '#0f766e'};
            font-size:13px;
            font-weight:900;
          ">
            {esc(cta)}
          </div>
        """

    button_attrs = 'disabled aria-disabled="true"' if disabled else f'name="mode" value="{esc(mode)}"'
    button_type = "button" if disabled else "submit"
    cursor = "not-allowed" if disabled else "pointer"
    # Spenta ma leggibile: sfondo grigio e niente ombra, senza sbiadire il testo.
    background = "#f1f5f9" if disabled else "linear-gradient(135deg,rgba(255,255,255,.96),rgba(248,252,250,.92))"
    shadow = "none" if disabled else "0 18px 45px rgba(2,8,23,.06)"

    tile = f"""
    <button class="card start-tile" {button_attrs} type="{button_type}" style="
      text-align:left;
      cursor:{cursor};
      padding:22px;
      border:1px solid rgba(2,8,23,.08);
      background:{background};
      box-shadow:{shadow};
      transition:transform .16s ease, box-shadow .16s ease, border-color .16s ease;
    ">
      <div style="display:flex;gap:15px;align-items:flex-start">
        <div style="
          width:52px;
          height:52px;
          border-radius:18px;
          display:flex;
          align-items:center;
          justify-content:center;
          background:
            radial-gradient(circle at 20% 20%, rgba(167,243,208,.70), transparent 45%),
            linear-gradient(135deg,rgba(236,253,245,.95),rgba(239,246,255,.95));
          font-size:24px;
          border:1px solid rgba(2,8,23,.07);
          flex:0 0 auto;
        ">
          {esc(icon)}
        </div>

        <div style="flex:1;min-width:0">
          {tag_html}
          <div class="h2" style="font-size:21px;line-height:1.18;margin:0">
            {esc(title)}
          </div>
          <div class="p" style="margin-top:9px;line-height:1.55">
            {esc(desc)}
          </div>
          {credit_html}
          {cta_html}
        </div>
      </div>
    </button>
    """
    demo = "" if disabled else example(mode, title)
    ai_key = {"dashboard": "wine", "wine_activate": "wine", "qr_link": "link"}.get(mode, mode)
    if ai_key != "wine" and ai_enabled() and not disabled and ai_key in SAMPLES:
        demo += f'<a style="display:block;padding:12px;color:#075b54;font-weight:700" href="/app/ai/{ai_key}">Personalizza con AI →</a>'
    return f'<div class="qr-choice">{tile}{demo}</div>' if demo else tile


@router.get("/app/start", response_class=HTMLResponse)
def start(request: Request, msg: str = "", err: str = ""):
    u = require_any_role(request, ("winery", "studio", "admin", "business"))
    role = (u.get("role") or "").strip().lower()
    uid = int(u["id"])

    balances = {"wine": 0, "generic": 0}
    balances_known = False

    try:
        with pg() as conn:
            with conn.cursor(row_factory=dict_row) as cur:
                balances = _balances(cur, uid)
        balances_known = True
    except Exception:
        pass

    owned = modules_for(u)
    link_on = switches.is_enabled("link")

    actions = ""
    if owned["wine"]:
        actions += pill(f"QR vino disponibili: {balances.get('wine', 0)}", "green")
        actions += " "
    actions += top_actions(
        ("/app/billing", "Crediti"),
        *((("/app/dashboard", "Dashboard"),) if owned["wine"] else ()),
        ("/logout", "Logout"),
    )

    tiles = []

    if owned["wine"]:
        tiles.append(_tile(
            "dashboard",
            "QRFacile Wine",
            "Etichette del vino: crea l'etichetta digitale, pubblicala e scarica il QR per la stampa. 10 anni = 1 credito · 25 anni = 2 crediti.",
            "📋",
            "Attivo",
            "Apri i miei vini",
            "QR vino",
            int(balances.get("wine", 0)),
        ))
    else:
        tiles.append(_tile(
            "wine_activate",
            "Etichette del vino",
            "Valori nutrizionali, ingredienti, allergeni e riciclo in un QR che stampi una volta. 3 QR vino gratuiti per iniziare.",
            "🍷",
            "Da attivare",
            "Attiva Wine",
        ))

    if link_on:
        tiles.append(_tile(
            "link",
            "QRFacile Link",
            "Un QR verso sito, PDF, mini-pagina, biglietto da visita, Wi-Fi, recensioni, WhatsApp, galleria o evento. Primi 3 QR gratuiti.",
            "🔗",
            "Attivo" if owned["link"] else "Da attivare",
            "Apri QRFacile Link" if owned["link"] else "Attiva Link",
            "QR Link",
            int(balances.get("generic", 0)),
        ))
    elif role == "business":
        # Senza cantina la creazione semplice dei QR è negata: si dice lo stato vero e a chi chiedere.
        off = _tile(
            "link",
            "QRFacile Link",
            f"{LINK_OFF}: per ora non puoi creare o modificare i QR Link.",
            "🔗",
            "Non attivo",
            disabled=True,
        )
        tiles.append(f'''<div class="qr-choice" id="link-spento">{off}<a href="/support" style="display:block;padding:12px;color:#075b54;font-weight:700">Chiedi informazioni all'assistenza →</a></div>''')
    else:
        tiles.append(_tile(
            "qr_link",
            "QR verso un tuo link",
            "Un QR che apre il tuo sito o un'altra pagina: puoi cambiare l'indirizzo senza ristampare. Primi 3 QR Link gratuiti · dal 4° = 1 credito QR Link.",
            "🔗",
            "In prova",
            "Crea o modifica un QR Link",
            "QR Link",
            int(balances.get("generic", 0)),
        ))

    if marketing_enabled():
        tiles.append(_tile(
            "marketing",
            "QRFacile Marketing",
            "Crea pagine promozionali con buoni digitali, WhatsApp e social. Programma le campagne e consulta le aperture.",
            "📣",
            "Gratis, in prova",
            "Gestisci campagne",
        ))

    if cards_available(role):
        tiles.append(_tile(
            "vcard", "Biglietti da visita digitali",
            "Gestisci i collaboratori, personalizza i biglietti e scarica il PDF per la stampa.",
            "👤", "Gratis, in prova", "Gestisci biglietti",
        ))

    coming_tiles = []
    for key, title, subtitle, icon in VERTICALS:
        if switches.is_enabled(key):
            tiles.append(_tile(key, title, subtitle, icon, "Attivo", "Apri " + title))
        else:
            coming_tiles.append(_tile(key, title, subtitle, icon, disabled=True))

    coming_html = ""
    if coming_tiles:
        coming_html = f"""
          <h2 class="h2" id="in-arrivo" style="font-size:22px;margin:30px 0 16px">In arrivo</h2>
          <div class="start-grid" style="
            display:grid;
            grid-template-columns:repeat(2,minmax(0,1fr));
            gap:16px;
          ">
            {''.join(coming_tiles)}
          </div>
        """

    hint_html = ""
    if role == "winery" and owned["wine"] and balances_known and int(balances.get("wine", 0)) <= 0:
        hint_html = """
          <div class="note" style="
            margin-top:18px;
            background:rgba(255,255,255,.72);
            border:1px solid rgba(2,8,23,.07);
          ">
            Non hai QR vino disponibili: puoi acquistarne in <a href="/app/billing">Crediti e acquisti</a>.
          </div>
        """

    profile_tiles = []

    if role == "studio":
        profile_tiles.append(_tile(
            "studio_area",
            "Area Studio",
            "Invita cantine, gestisci clienti collegati e apri le etichette che ti hanno affidato.",
            "🎨",
            "studio",
        ))

        profile_tiles.append(_tile(
            "studio_comm",
            "Bonus e commissioni",
            "Bonus che stai maturando, cantine collegate e richieste di pagamento.",
            "💶",
            "studio",
        ))

    if role == "admin":
        profile_tiles.append(_tile(
            "admin_stats",
            "Statistiche admin",
            "Console admin con KPI, ricerca cantine e contesto operativo attivo.",
            "📊",
            "admin",
        ))

        profile_tiles.append(_tile(
            "admin_payouts",
            "Admin · Pagamenti agli studi",
            "Approva o rifiuta i pagamenti richiesti da studi e collaboratori.",
            "🛠️",
            "admin",
        ))

    profile_tools_html = ""
    if profile_tiles:
        profile_tools_html = f"""
          <div class="profile-tools" style="
            margin-top:30px;
            padding-top:24px;
            border-top:1px solid rgba(2,8,23,.08);
          ">
            <div class="h2" style="font-size:22px;margin:0">
              Strumenti del tuo profilo
            </div>

            <div class="p" style="margin-top:7px;max-width:760px;line-height:1.55">
              Accessi operativi dedicati al tuo ruolo.
            </div>

            <div class="profile-tools-grid" style="
              display:grid;
              grid-template-columns:repeat(2,minmax(0,1fr));
              gap:16px;
              margin-top:16px;
            ">
              {''.join(profile_tiles)}
            </div>
          </div>
        """

    role_label = {
        "winery": "Cantina",
        "studio": "Collaboratore" if role == "studio" and is_collaborator(request) else "Studio grafico",
        "admin": "Amministratore",
        "business": "Azienda",
    }.get(role, role or "-")

    body = f"""
    <section style="max-width:1180px;margin:0 auto">
      <div class="card" style="
        padding:0;
        overflow:hidden;
        border:1px solid rgba(2,8,23,.08);
        box-shadow:0 24px 80px rgba(2,8,23,.08);
        background:linear-gradient(135deg,rgba(255,255,255,.97),rgba(248,252,250,.94));
      ">
        <h1 class="h1" style="margin:16px 22px">Centro Moduli</h1>
        <div class="start-summary">
          <strong>{esc(role_label)}</strong>
          <div class="start-balances" aria-label="Crediti disponibili">
            <span>QR vino <b>{int(balances.get('wine', 0))}</b></span>
            <span>QR Link <b>{int(balances.get('generic', 0))}</b></span>
          </div>
        </div>

        {'<a style="display:block;padding:16px 22px;background:#113c39;color:white" href="/ai-demo/link"><b>QRFacile AI</b> · Guarda tre stili per ogni modulo →</a>' if ai_enabled() else ''}
        {'<a style="display:block;padding:18px 22px;background:#ffdc76;color:#103c3b;font-weight:700" href="/app/piani">Piani e prezzi · Prova 90 giorni gratis →</a>' if plans_enabled() else ''}
        <form method="post" action="/app/start/select" style="padding:30px 36px 34px">
          <div class="start-grid" style="
            display:grid;
            grid-template-columns:repeat(2,minmax(0,1fr));
            gap:16px;
          ">
            {''.join(tiles)}
          </div>

          {profile_tools_html}

          {coming_html}
          {hint_html}
        </form>
      </div>

      <style>
        {EXAMPLE_CSS}
        .start-summary, .start-balances {{
          display:flex;
          flex-wrap:wrap;
          align-items:center;
          gap:10px;
        }}
        .start-summary {{
          justify-content:space-between;
          padding:16px clamp(12px,4vw,36px);
          background:linear-gradient(115deg,#ecfdf5,#eff6ff);
          color:#134e4a;
        }}
        .start-balances span {{
          padding:6px 10px;
          border-radius:12px;
          background:#ffffff;
          font-size:14px;
        }}
        .start-balances b {{ margin-left:6px; }}
        .start-tile:focus-visible {{ outline:3px solid #0f766e;outline-offset:3px; }}
        .start-tile:not(:disabled):hover {{
          transform:translateY(-2px);
          box-shadow:0 26px 65px rgba(2,8,23,.10) !important;
          border-color:rgba(20,184,166,.22) !important;
        }}

        .start-tile:disabled {{
          color:inherit;
        }}

        @media (max-width: 980px) {{
          .start-grid {{
            grid-template-columns:1fr !important;
          }}

          .profile-tools-grid {{
            grid-template-columns:1fr !important;
          }}
        }}

        @media (max-width: 640px) {{
          form[action="/app/start/select"] {{ padding:12px !important; }}
          .start-tile {{ padding:14px !important; }}
          section {{
            padding:0 4px !important;
          }}
        }}
      </style>
    </section>
    """

    return HTMLResponse(page(
        title="QRFACILE · Centro Moduli",
        subtitle="Scegli il modulo da utilizzare",
        body_html=body,
        actions_html=actions,
        msg=msg,
        err=err,
        user_email=u.get("email", ""),
        role=role,
        credits=balances,
    ))


@router.post("/app/start/select")
def select_mode(request: Request, mode: str = Form(...)):
    require_csrf_or_same_origin(request)
    u = require_any_role(request, ("winery", "studio", "admin", "business"))
    role = (u.get("role") or "").strip().lower()
    mode = (mode or "").strip().lower()

    if mode == "link" and role != "admin" and not switches.is_enabled("link"):
        # Pagina aperta prima dello spegnimento: vale come il QR Link semplice e non si ricorda il modulo.
        mode = "qr_link"

    if mode == "link":
        remember_module(int(u["id"]), "link")
        return RedirectResponse("/app/link", status_code=303)

    if mode == "vcard":
        if cards_available(role):
            return RedirectResponse("/app/business-cards", status_code=303)
        return RedirectResponse("/app/start?err=Modulo%20non%20disponibile%3A%20scegline%20un%20altro%20da%20questa%20pagina", status_code=303)

    if mode == "marketing" and marketing_enabled():
        return RedirectResponse("/app/marketing", status_code=303)

    if mode in {key for key, *_ in VERTICALS} and switches.is_enabled(mode):
        return RedirectResponse(f"/app/{mode}", status_code=303)

    if mode == "wine_activate":
        return RedirectResponse("/app/modules/wine/activate", status_code=303)

    if role == "business":
        if mode == "qr_link":
            return RedirectResponse(f"/app/start?err={quote(LINK_OFF)}", status_code=303)
        # No winery yet: Wine pages need one, so offer the activation instead.
        return RedirectResponse("/app/start", status_code=303)

    if mode in ("admin_stats", "admin_payouts") and role != "admin":
        return RedirectResponse("/app/start?err=Questa%20parte%20%C3%A8%20riservata%20all%27amministratore", status_code=303)

    if mode == "dashboard":
        remember_module(int(u["id"]), "wine")
        return RedirectResponse("/app/dashboard", status_code=303)

    if mode == "new_wine":
        return RedirectResponse("/app/new-wine", status_code=303)

    if mode == "qr_link":
        return RedirectResponse("/app/new-external", status_code=303)

    if mode == "studio_area":
        return RedirectResponse("/studio", status_code=303)

    if mode == "studio_comm":
        return RedirectResponse("/studio/commissions", status_code=303)

    if mode == "admin_stats":
        return RedirectResponse("/admin", status_code=303)

    if mode == "admin_payouts":
        return RedirectResponse("/admin/payouts", status_code=303)

    return RedirectResponse("/app/dashboard", status_code=303)
