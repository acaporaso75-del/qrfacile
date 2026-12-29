# /opt/qrfacile/qrfacile_app/ui_shell.py
import html
import json
import re
from contextlib import contextmanager


def esc(s: str) -> str:
    return html.escape(s or "")


def banner(msg: str = "", err: str = "") -> str:
    out = []

    if msg:
        out.append(f"<div class='note note-ok' role='status' aria-live='polite'><b>OK:</b> {esc(msg)}</div>")

    if err:
        out.append(f"<div class='note note-err' role='alert'><b>Errore:</b> {esc(err)}</div>")

    return "\n".join(out)


def pill(text: str, kind: str = "") -> str:
    cls = "pill"

    if kind == "green":
        cls += " pill-green"
    elif kind == "warn":
        cls += " pill-warn"
    elif kind == "muted":
        cls += " pill-muted"
    elif kind == "blue":
        cls += " pill-blue"

    return f"<span class='{cls}'>{esc(text)}</span>"


def logout_form(label: str, css_class: str = "btn") -> str:
    """Pulsante di uscita: un invio POST, con l'aspetto dei link che gli stanno accanto.

    Niente token: una pagina aperta prima che la sessione scadesse ne avrebbe uno
    vecchio e non farebbe uscire. Il server controlla da dove arriva l'invio.
    """
    # display resta nel tag: vale anche con un app.css gia' in cache nel browser.
    return (
        '<form class="logoutForm" method="post" action="/logout" style="display:contents">'
        f'<button class="{esc(css_class)}" type="submit">{esc(label)}</button></form>'
    )


def top_actions(*links: tuple[str, str]) -> str:
    """
    Compatibilità: alcuni moduli importano top_actions.
    Uso: top_actions(('/login','Accedi'),('/','Home'))
    La voce '/logout' diventa il pulsante di uscita.
    """
    out = []

    for href, label in links:
        if href == "/logout":
            out.append(logout_form(label))
        else:
            out.append(f"<a class='btn' href='{esc(href)}'>{esc(label)}</a>")

    return " ".join(out)


def winery_word(name) -> str:
    """«cantina » davanti al nome, o niente se il nome comincia già così: «alla Cantina Rossi», «alla cantina Podere Rossi»."""
    return "" if re.match(r"\s*cantina\b", str(name or ""), re.IGNORECASE) else "cantina "


def quote_request_link() -> str:
    # Keep the inline link identifiable even with a previously cached app.css.
    return '<a href="/support" style="text-decoration:underline !important;text-underline-offset:.15em">richiedi un preventivo</a>'


def _brand_logo_html(size: int = 44) -> str:
    return f"""
      <img src="/static/qrfacile.svg" alt="QRFACILE" style="
        width:{size}px;
        height:{size}px;
        border-radius:16px;
        background:#ffffff;
        padding:6px;
        border:1px solid rgba(2,8,23,.10);
        box-shadow:0 18px 45px rgba(2,8,23,.08);
        display:block;
        object-fit:contain;
      ">
    """.strip()


def _public_topbar(actions_html: str = "") -> str:
    return f"""
    <div class="topbar public-topbar">
      <div class="brand">
        <a href="/" style="display:inline-flex;align-items:center;text-decoration:none">
          <img src="/static/qrfacile-wordmark.svg" alt="QRFACILE" style="
            width:230px;
            max-width:52vw;
            height:auto;
            display:block;
          ">
        </a>
      </div>

      <div class="row topbar-actions">
        {actions_html}
      </div>
    </div>
    """

def _public_hero() -> str:
    return f"""
    <section class="hero">
      <div class="heroGrid">
        <div>
          <div class="h1">Etichetta digitale vino, pronta per la normativa.</div>

          <div class="p" style="margin-top:10px">
            Lotti, ingredienti, allergeni, nutrizione, riciclo. <b>QR pro</b> pronto per tipografia.
            Cantina e studio lavorano insieme con permessi chiari.
          </div>

          <div class="heroPoints">
            <div class="heroPoint">
              <b>Chi siamo</b>
              <span>Piattaforma tecnica per etichetta digitale vino.</span>
            </div>

            <div class="heroPoint">
              <b>Cosa facciamo</b>
              <span>Pagina conforme + export QR professionale PNG/SVG/PDF/ZIP.</span>
            </div>

            <div class="heroPoint">
              <b>Dove andiamo</b>
              <span>Standard europeo, multilingua, analytics e servizi evoluti.</span>
            </div>
          </div>

          <div class="row" style="margin-top:18px">
            <a class="btn btn-primary" href="/register-winery">Registrati come Cantina</a>
            <a class="btn" href="/register-studio">Registrati come Studio Grafico</a>
            <a class="btn" href="/login">Accedi</a>
          </div>
        </div>

        <div class="heroArt">
          <div class="heroArtBox">
            <img src="/static/qr3d.png" alt="QR 3D" style="width:100%;height:auto;display:block">
          </div>

          <div class="note" style="margin-top:12px">
            QR pro · preset stampa · collaborazione cantina/studio.
          </div>
        </div>
      </div>
    </section>
    """


def _public_footer() -> str:
    return """
    <footer class="footer">
      <div style="display:grid;gap:8px;text-align:center">
        <div>
          <b>QRFACILE</b> — piattaforma tecnica per etichetta digitale vino
        </div>

        <div style="font-size:12px;line-height:1.55;color:var(--muted)">
          Servizio gestito da <b>Enolab S.r.l.</b> · P.IVA / C.F. 01413300623 · REA BN118353 · Capitale sociale €90.000,00
          <br>
          Sede legale: Via Campoli-Friuni snc, Campoli del Monte Taburno (BN)
          <br>
          Sede operativa: Via Giovanni Agnelli, 16, Benevento (BN) · PEC: enolab@pcert.it · Email: info@enolab.it
        </div>

        <div style="display:flex;gap:10px;justify-content:center;flex-wrap:wrap;font-size:12px">
          <a href="/legal">Note legali</a>
          <span>·</span>
          <a href="/privacy">Privacy Policy</a>
          <span>·</span>
          <a href="/cookies">Cookie Policy</a>
          <span>·</span>
          <a href="/terms">Termini di servizio</a>
        </div>
      </div>
    </footer>
    """


def _role_label(role: str) -> str:
    role = (role or "").lower().strip()

    if role == "winery":
        return "Cantina"

    if role == "studio":
        return "Studio grafico"

    if role == "admin":
        return "Admin"

    if role == "business":
        return "Azienda"

    return role or "-"


@contextmanager
def _menu_reading(conn=None):
    """Una connessione propria, oppure quella già aperta: lì una lettura fallita non deve guastare la successiva."""
    if conn is None:
        from qrfacile_app.db import pg

        with pg() as own:
            yield own
        return
    try:
        yield conn
    except Exception:
        conn.rollback()
        raise


def _credits_for_email(user_email: str, conn=None) -> dict | None:
    """Real balances for pages that did not load them; None when unavailable."""
    if not (user_email or "").strip():
        return None
    try:
        from psycopg.rows import dict_row

        with _menu_reading(conn) as db:
            with db.cursor(row_factory=dict_row) as cur:
                cur.execute(
                    """
                    SELECT l.credit_type, COALESCE(SUM(l.delta),0) AS bal
                    FROM available_credit_ledger l
                    JOIN users u ON u.id = l.user_id
                    WHERE lower(u.email) = lower(%s)
                    GROUP BY l.credit_type
                    """,
                    (user_email.strip(),),
                )
                out = {"wine": 0, "generic": 0}
                for row in cur.fetchall() or []:
                    out[str(row.get("credit_type") or "").strip().lower()] = int(row.get("bal") or 0)
                return out
    except Exception:
        return None


def _studio_can_create(user_email: str, conn=None) -> bool:
    """Se lo studio può creare in almeno una cantina. In dubbio dice di sì: le pagine controllano comunque il permesso."""
    if not (user_email or "").strip():
        return True
    try:
        with _menu_reading(conn) as db:
            with db.cursor() as cur:
                cur.execute(
                    """
                    SELECT EXISTS (
                      SELECT 1 FROM studio_clients sc /* security-review: selection-only */
                      WHERE sc.studio_user_id=u.id AND sc.can_view=TRUE AND sc.can_create=TRUE
                    ) AS allowed
                    FROM users u
                    WHERE lower(u.email) = lower(%s)
                    LIMIT 1
                    """,
                    (user_email.strip(),),
                )
                row = cur.fetchone()
        return bool(row["allowed"]) if row else True
    except Exception:
        return True


def _is_collaborator_account(user_email: str, conn) -> bool:
    """Le pagine ricevono «studio» anche per un collaboratore: qui si legge il ruolo vero, solo per scriverlo nel menu."""
    try:
        with _menu_reading(conn) as db:
            with db.cursor() as cur:
                cur.execute(
                    "SELECT to_jsonb(u)->>'role' AS role FROM users u WHERE lower(u.email) = lower(%s) LIMIT 1",
                    (user_email.strip(),),
                )
                row = cur.fetchone()
        return bool(row) and str(row["role"] or "").strip().lower() == "collaborator"
    except Exception:
        return False


def _studio_menu(user_email: str, credits: dict | None) -> tuple[dict | None, bool, bool]:
    """Saldi (se la pagina non li ha già), permesso di creare e se è un collaboratore, con una sola connessione."""
    can_create, collaborator = True, False
    if not (user_email or "").strip():
        return credits, can_create, collaborator
    try:
        with _menu_reading() as conn:
            if not credits:
                credits = _credits_for_email(user_email, conn)
            can_create = _studio_can_create(user_email, conn)
            collaborator = _is_collaborator_account(user_email, conn)
    except Exception:
        pass
    return credits, can_create, collaborator


def _credit_value(credits: dict | None, key: str) -> str:
    if not credits:
        return "—"
    return str(int(credits.get(key, 0) or 0))


def _link_home() -> str:
    """QR Link entry: the module area when switched on, the beta page otherwise."""
    from qrfacile_app.modules import switches

    return "/app/link" if switches.is_enabled("link") else "/app/new-external"


def _cards_nav(role: str) -> tuple:
    from qrfacile_app.business_card_ui import available

    return (("/app/business-cards", "👤", "Biglietti", "Biglietti da visita"),) if available(role) else ()


LINK_OFF = "QRFacile Link non è attivo in questo momento"


def business_home() -> str:
    """Pagina di partenza di un'azienda: con QRFacile Link spento la sua area non esiste."""
    from qrfacile_app.modules import switches

    return "/app/link" if switches.is_enabled("link") else "/app/start"


def _sidebar(role: str, user_email: str, credits: dict | None, link_page: str = "/app/link") -> str:
    role = (role or "").lower().strip()
    # Several pages pass None or {} instead of the balance: showing 0 made
    # customers think their QR credits were gone. Load the real value instead.
    can_create, collaborator = True, False
    if role == "studio":
        credits, can_create, collaborator = _studio_menu(user_email, credits)
    elif not credits:
        credits = _credits_for_email(user_email)

    nav = [
        ("/app/start", "🏠", "Menu", "Area operativa"),
        ("/app/dashboard", "📋", "Dashboard", "Etichette e lotti"),
        ("/app/new-wine-master", "🍷", "Nuovo vino", "Prodotto"),
        ("/app/new-wine", "🍾", "Nuovo lotto", "Usa 1 QR vino"),
        (_link_home(), "🔗", "QR Link", "3 gratuiti"),
        ("/app/billing", "💳", "Crediti", "Pacchetti"),
    ]

    if not can_create:
        nav = [item for item in nav if item[0] not in ("/app/new-wine-master", "/app/new-wine")]

    if role == "business":
        link_on = link_page != "/app/start"
        # QRFacile Link customers: no wine entries at all.
        nav = [
            ("/app/start", "🧭", "I miei moduli", "Scegli o attiva un modulo"),
            # Con Link spento link_page è il Centro moduli, che è già la voce qui sopra.
            *(((link_page, "🔗", "I miei QR", "Link, PDF, mini-pagine"),) if link_on else ()),
            *_cards_nav(role),
            ("/app/billing", "💳", "Crediti", "Pacchetti QR Link" if link_on else "Saldo, ordini e movimenti"),
            ("/app/billing-profile", "🧾", "Dati di fatturazione", "Per la fattura"),
        ]

    if role == "winery":
        nav.append(("/app/winery/settings", "⚙️", "Impostazioni cantina", "Dati e fatturazione"))
        nav.append(("/app/winery/logo", "🏷️", "Logo cantina", "Pagina pubblica"))

    if role == "studio":
        nav.append(("/studio", "🎨", "Area Studio", "Inviti e cantine"))
        nav.append(("/studio/settings", "⚙️", "Profilo Studio", "Dati e impostazioni"))
        nav.append(("/studio/commissions", "💶", "Commissioni", "Maturazione e pagamenti"))

    if role == "admin":
        nav.append(("/admin", "📊", "Statistiche", "Console admin"))
        nav.append(("/admin/legacy", "🧾", "QR storici", "Vecchie pagine"))
        nav.append(("/admin/override-requests", "🔓", "Sblocchi", "Richieste pubblicazione"))
        nav.append(("/admin/payouts", "🛠️", "Pagamenti studi", "Approva o rifiuta"))

    nav_html = "\n".join([
        f"""
        <a href="{esc(h)}" class="navItem">
          <span class="navIcon">{esc(i)}</span>
          <span class="navText">
            <span class="navTitle">{esc(t)}</span>
            <small>{esc(s)}</small>
          </span>
        </a>
        """
        for (h, i, t, s) in nav
    ])

    home = link_page if role == "business" else "/app/start"
    wine_credit = "" if role == "business" else f"""
          <div class="sidebarCreditItem sidebarCreditWine">
            <span>QR vino</span>
            <b>{_credit_value(credits, 'wine')}</b>
          </div>"""

    footer = f"""
    <div class="sidebarFooter">
      <div class="sidebarCreditBox">
        <div class="sidebarCreditTitle">QR disponibili</div>

        <div class="sidebarCredits">
          {wine_credit}

          <div class="sidebarCreditItem sidebarCreditGeneric">
            <span>QR link</span>
            <b>{_credit_value(credits, 'generic')}</b>
          </div>
        </div>
      </div>

      <div class="sidebarUser">
        <div class="sidebarUserEmail">{esc(user_email or "-")}</div>
        <div class="sidebarUserRole">{esc("Collaboratore" if collaborator else _role_label(role))}</div>
      </div>

      <div class="sidebarButtons">
        <a class="btn" href="{home}">Menu</a>
        {logout_form("Esci", "btn btn-danger-soft")}
      </div>
    </div>
    """

    return f"""
    <aside class="sidebar" id="menu" tabindex="-1" aria-label="Menu e crediti">
      <div class="sidebarBrand">
        <a href="{home}" style="display:block;text-decoration:none">
          <img src="/static/qrfacile-wordmark.svg" alt="QRFACILE" style="
            width:100%;
            max-width:220px;
            height:auto;
            display:block;
            border-radius:18px;
            background:#ffffff;
            border:1px solid rgba(2,8,23,.08);
            box-shadow:0 18px 45px rgba(2,8,23,.06);
          ">
        </a>
      </div>

      <nav class="nav">
        {nav_html}
      </nav>

      {footer}
    </aside>
    """


# Sotto i 900px il CSS mostra il menu dopo la pagina: qui anche Tab segue quell'ordine.
# Si sposta il menu e non la pagina, così moduli e riquadri aperti non si ricaricano.
_MENU_ORDER_SCRIPT = """<script>
(function(){
  var menu = document.getElementById("menu"), content = document.getElementById("main-content");
  var phone = window.matchMedia("(max-width:900px)");
  function place(){
    var focused = document.activeElement;
    if (phone.matches) content.after(menu); else content.before(menu);
    if (menu.contains(focused)) focused.focus({preventScroll:true});
  }
  if (phone.matches) place();
  phone.addEventListener("change", place);
})();
</script>"""


def page(
    title: str,
    subtitle: str,
    body_html: str,
    actions_html: str = "",
    msg: str = "",
    err: str = "",
    user_email: str = "",
    role: str = "",
    credits: dict | None = None,
) -> str:
    if not role:
        return page_public(
            title=title,
            subtitle=subtitle,
            body_html=body_html,
            actions_html=actions_html,
            msg=msg,
            err=err,
        )

    return page_app(
        title=title,
        subtitle=subtitle,
        body_html=body_html,
        actions_html=actions_html,
        msg=msg,
        err=err,
        user_email=user_email,
        role=role,
        credits=credits,
    )


def page_app(
    title: str,
    subtitle: str,
    body_html: str,
    actions_html: str = "",
    msg: str = "",
    err: str = "",
    user_email: str = "",
    role: str = "",
    credits: dict | None = None,
) -> str:
    header = f"""
    <div class="topbar app-topbar">
      <div class="topbar-titleblock">
        <div class="brand-title">{esc(title)}</div>
        <div class="brand-sub">{esc(subtitle)}</div>
      </div>
      <a class="menuJump" href="#menu">Menu</a>

      <div class="row topbar-actions">
        {actions_html}
      </div>
    </div>
    """

    return f"""<!doctype html>
<html lang="it">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)}</title>
<link rel="stylesheet" href="/static/app.css">
</head>
<body>
<a class="skipLink" href="#main-content">Vai al contenuto principale</a>
<div class="shell">
  {_sidebar(role=role, user_email=user_email, credits=credits, link_page=business_home())}

  <main class="content" id="main-content" tabindex="-1">
    {header}
    {banner(msg, err)}
    {body_html}
  </main>
</div>
{_MENU_ORDER_SCRIPT}
</body>
</html>"""


def _public_actions(area: str) -> str:
    """Pulsanti predefiniti in testata: chi è già collegato trova solo la sua area, non «Accedi» e «Registrati».

    La sessione la legge la pagina, che risponde con «Vary: Cookie» e, a chi è collegato, con «no-store».
    """
    if area:
        return f'<a class="btn" href="{esc(area)}">La tua area</a>'
    return (
        '<a class="btn" href="/login">Accedi</a> '
        "<a class='btn btn-primary' href='/register-winery'>Registrati come Cantina</a> "
        "<a class='btn' href='/register-studio'>Registrati come Studio Grafico</a>"
    )


def page_public(
    title: str,
    subtitle: str,
    body_html: str,
    actions_html: str = "",
    msg: str = "",
    err: str = "",
    description: str = "",
    canonical_path: str = "",
    robots: str = "index,follow",
    structured_data: dict | list[dict] | None = None,
    *,
    wide_layout: bool = False,
    area: str = "",
) -> str:
    if not actions_html:
        actions_html = _public_actions(area)

    header = _public_topbar(actions_html=actions_html)
    wrap_class = "publicWrap publicWrapWide" if wide_layout else "publicWrap"

    description = (
        description.strip()
        or "QRFACILE aiuta cantine e studi grafici a creare etichette digitali vino, QR dinamici e file pronti per la stampa."
    )
    canonical_url = ""
    if canonical_path:
        safe_path = canonical_path if canonical_path.startswith("/") else f"/{canonical_path}"
        canonical_url = f"https://www.qrfacile.it{safe_path}"

    canonical_html = (
        f'<link rel="canonical" href="{esc(canonical_url)}">'
        if canonical_url
        else ""
    )
    social_url_html = (
        f'<meta property="og:url" content="{esc(canonical_url)}">'
        if canonical_url
        else ""
    )
    structured_html = ""
    if structured_data is None and canonical_url:
        structured_data = {
            "@context": "https://schema.org",
            "@type": "WebPage",
            "url": canonical_url,
            "name": title,
            "description": description,
        }
    if structured_data:
        payloads = structured_data if isinstance(structured_data, list) else [structured_data]
        structured_html = "\n".join(
            '<script type="application/ld+json">'
            + json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
            .replace("</", "<\\/")
            + "</script>"
            for payload in payloads
        )

    return f"""<!doctype html>
<html lang="it">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)}</title>
<meta name="description" content="{esc(description)}">
<meta name="robots" content="{esc(robots)}">
{canonical_html}
<meta property="og:locale" content="it_IT">
<meta property="og:type" content="website">
<meta property="og:site_name" content="QRFACILE">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(description)}">
{social_url_html}
<meta name="twitter:card" content="summary">
<meta name="twitter:title" content="{esc(title)}">
<meta name="twitter:description" content="{esc(description)}">
{structured_html}
<link rel="stylesheet" href="/static/app.css">
</head>
<body>
<a class="skipLink" href="#main-content">Vai al contenuto principale</a>
<div class="{wrap_class}">
  {header}

  <main class="publicMain" id="main-content" tabindex="-1">
    {banner(msg, err)}
    {body_html}
  </main>

  {_public_footer()}
</div>
</body>
</html>"""


def public_hero() -> str:
    return _public_hero()
