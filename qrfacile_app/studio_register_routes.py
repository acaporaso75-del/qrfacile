import logging
import time
from urllib.parse import quote

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from psycopg import Error as DatabaseError
from psycopg.errors import UniqueViolation
from psycopg.rows import dict_row
from passlib.hash import pbkdf2_sha256

from qrfacile_app.annual_packages import compact_vat
from qrfacile_app.auth_routes import (
    ACCOUNT_NOT_CREATED,
    EMAIL_TAKEN,
    INVITE_RESUME,
    EmailTaken,
    SHOW_HIDE_SCRIPT,
    asked_invite,
    field_error,
    login_after_registration,
    registration_error,
    registration_success,
    registration_form,
    registration_response,
    restored_note,
)
from qrfacile_app.db import pg
from qrfacile_app.legal_core import REQUIRED_LEGAL_DOCUMENTS, record_registration_acceptances, registration_version_label
from qrfacile_app.navigation_security import safe_local_path
from qrfacile_app.password_policy import MAX_PASSWORD_LENGTH, MIN_PASSWORD_LENGTH, new_password_error
from qrfacile_app.services.email_verification import create_verification
from qrfacile_app.ui_shell import page, top_actions, esc

router = APIRouter()
logger = logging.getLogger("qrfacile.register_studio")


def now_epoch() -> int:
    return int(time.time())



def _studio_invite_get(cur, token: str) -> dict | None:
    token = (token or "").strip()
    if not token:
        return None

    cur.execute(
        """
        SELECT si.*, w.name AS winery_name
        FROM studio_invites si
        JOIN wineries w ON w.id = si.winery_id
        WHERE si.token=%s
        LIMIT 1
        """,
        (token,),
    )
    return cur.fetchone()


def _studio_invite_error(inv: dict | None, email: str) -> str:
    if not inv:
        return "Invito non trovato"
    if inv.get("used_at"):
        return "Invito già usato"
    if int(inv.get("expires_at") or 0) < now_epoch():
        return "Invito scaduto"
    if not inv.get("winery_id"):
        return "Invito non valido"

    invited_email = (inv.get("studio_email") or "").strip().lower()
    if email and invited_email and invited_email != (email or "").strip().lower():
        return "Invito riservato a un altro indirizzo email"

    return ""


def _accept_studio_invite(cur, inv: dict, studio_user_id: int, ts: int):
    winery_id = int(inv["winery_id"])

    cur.execute(
        """
        INSERT INTO studio_clients
          (studio_user_id, winery_id, can_view, can_edit, can_create, created_at)
        VALUES
          (%s,%s,%s,%s,%s,%s)
        ON CONFLICT (studio_user_id, winery_id)
        DO UPDATE SET
          can_view=EXCLUDED.can_view,
          can_edit=EXCLUDED.can_edit,
          can_create=EXCLUDED.can_create
        """,
        (
            int(studio_user_id),
            winery_id,
            bool(inv.get("can_view")),
            bool(inv.get("can_edit")),
            bool(inv.get("can_create")),
            ts,
        ),
    )

    cur.execute(
        """
        UPDATE studio_invites
        SET used_at=%s,
            used_by_user_id=%s
        WHERE token=%s
        """,
        (ts, int(studio_user_id), inv["token"]),
    )


def _invite_next_after_login(inv: dict | None) -> str:
    if not inv:
        return "/studio"
    if inv.get("source_label_id"):
        return f"/app/label/{int(inv['source_label_id'])}"
    if inv.get("source_wine_id"):
        return f"/app/wine/{int(inv['source_wine_id'])}"
    return "/studio"

# Shown again after an error. Passwords and consents must never be listed here.
REQUIRED_PROFILE_FIELDS = ("company_name", "vat", "sdi", "contact_name", "contact_phone")
FORM_FIELDS = (
    "email", *REQUIRED_PROFILE_FIELDS, "pec",
    "billing_address", "billing_city", "billing_cap", "billing_province",
)


def _input(name: str, type_: str, placeholder: str, value: str = "", required: bool = False, form=None) -> str:
    invalid, message = field_error(form, name)
    if form is not None and type_ != "password":
        value = form.values.get(name, value)
    req = "required" if required else ""
    labels = {
        "email": "Email di accesso",
        "password": "Password",  # pragma: allowlist secret
        "password_confirm": "Conferma password",  # pragma: allowlist secret
        "company_name": "Ragione sociale",
        "vat": "Partita IVA",
        "sdi": "Codice SDI",
        "pec": "PEC",
        "contact_name": "Nome del referente",
        "contact_phone": "Telefono del referente",
        "billing_address": "Indirizzo di fatturazione",
        "billing_city": "Città di fatturazione",
        "billing_cap": "CAP di fatturazione",
        "billing_province": "Provincia di fatturazione",
    }
    autocompletes = {
        "email": "email",
        "password": "new-password",  # pragma: allowlist secret
        "password_confirm": "new-password",  # pragma: allowlist secret
        "company_name": "organization",
        "pec": "section-pec email",
        "contact_name": "name",
        "contact_phone": "tel",
        "billing_address": "section-billing billing address-line1",
        "billing_city": "section-billing billing address-level2",
        "billing_cap": "section-billing billing postal-code",
        "billing_province": "section-billing billing address-level1",
    }
    autocomplete = autocompletes.get(name, "off")

    return f"""
<input class="input" id="{esc(name)}" name="{esc(name)}" type="{esc(type_)}" value="{esc(value)}"
  aria-label="{esc(labels.get(name, name.replace('_', ' ').title()))}"
  autocomplete="{esc(autocomplete)}" placeholder="{esc(placeholder)}" {req}{f' minlength="{MIN_PASSWORD_LENGTH}" maxlength="{MAX_PASSWORD_LENGTH}"' if type_ == 'password' else ''}{invalid}
  style="width:100%;font-size:15px;padding:14px 15px;border-radius:14px">{message}
""".strip()


@router.get("/register-studio", response_class=HTMLResponse)
def register_studio_get(
    request: Request = None, err: str = "", msg: str = "", invite: str = "", next: str = "", field: str = ""
):
    invited = asked_invite(request, next)
    if invited and invited.resume and invited.account == "winery":
        return RedirectResponse("/register-winery?next=/app/invite/resume", status_code=303, headers={"Cache-Control": "no-store"})
    invite = (invite or "").strip()
    next = safe_local_path(next, fallback="")
    form = registration_form(request, "/register-studio", FORM_FIELDS, err=err, field=field)
    form.private = bool(invite or invited)  # l'indirizzo può contenere il codice dell'invito
    form.login_next = next or (f"/app/invite/studio/accept/{quote(invite, safe='')}" if invite else "")
    opened = asked_invite(request, form.login_next)
    if opened and opened.resume:
        form.login_next = INVITE_RESUME  # questo browser ritrova l'invito da solo: il codice non serve nell'indirizzo
    login_url = "/login" + (f"?next={quote(form.login_next, safe='/')}" if form.login_next else "")
    # Come per la cantina: con un'email già registrata «Accedi» sta accanto al campo.
    show_login = form.err != EMAIL_TAKEN
    existing_account = f"""<a class="btn" href="{esc(login_url)}" style="
                  border-radius:16px;
                  text-align:center;
                  font-size:16px;
                  padding:15px 18px;
                ">
                  Ho già un account
                </a>""" if show_login else ""
    actions = top_actions(
        ("/", "Home"),
        *(((login_url, "Accedi"),) if show_login else ()),
        *([("/register-winery", "Registrati come Cantina")] if not invited else []),
    )
    terms_invalid, terms_error = field_error(form, "terms_accepted")
    privacy_invalid, privacy_error = field_error(form, "privacy_acknowledged")
    invite_note = ""
    if invite:
        try:
            with pg() as conn:
                with conn.cursor(row_factory=dict_row) as cur:
                    inv = _studio_invite_get(cur, invite)
                    emsg = _studio_invite_error(inv, "")
                    if inv and not emsg:
                        invite_note = f"""
                        <div class="note" style="margin-top:16px;background:rgba(255,255,255,.72)">
                          <b>Invito cantina rilevato</b><br>
                          Cantina: <b>{esc(inv.get('winery_name') or '-')}</b><br>
                          Completa la registrazione con l’email invitata: <b>{esc(inv.get('studio_email') or '-')}</b>.
                        </div>
                        """
                    elif emsg:
                        invite_note = f"<div class='note note-err' style='margin-top:16px'>{esc(emsg)}</div>"
        except Exception:
            invite_note = "<div class='note note-err' style='margin-top:16px'>Errore nel controllo invito.</div>"

    body = f"""
    <section style="max-width:1120px;margin:34px auto 0;padding:0 28px">
      <div class="card" style="
        padding:0;
        overflow:hidden;
        border:1px solid rgba(2,8,23,.08);
        box-shadow:0 24px 80px rgba(2,8,23,.10);
        background:linear-gradient(135deg,rgba(255,255,255,.96),rgba(248,252,250,.92));
      ">
        <div class="register-grid" style="
          display:grid;
          grid-template-columns:1.18fr .82fr;
          gap:0;
          align-items:stretch;
        ">

          <div style="padding:42px 42px 38px">
            <div>
              <div style="
                display:inline-flex;
                align-items:center;
                gap:8px;
                padding:7px 12px;
                border-radius:999px;
                background:rgba(59,130,246,.10);
                color:#1d4ed8;
                font-size:12px;
                font-weight:900;
                letter-spacing:.08em;
                text-transform:uppercase;
              ">
                Account Studio Grafico
              </div>

              <h1 class="h1" style="margin:14px 0 0;font-size:36px;font-weight:inherit;letter-spacing:-.8px">
                Registrazione Studio
              </h1>

              <div class="p" style="font-size:16px;margin-top:10px;line-height:1.6">
                Crea il profilo dello studio grafico per collaborare con le cantine,
                gestire clienti, inviti, permessi e QR dinamici.
              </div>
            </div>

            {invite_note}
            {restored_note(form)}

            <form method="post" action="/register-studio" data-login-next="{esc(form.login_next)}" style="margin-top:26px">
              <input type="hidden" name="invite" value="{esc(invite)}">
              <input type="hidden" name="next" value="{esc(next)}">
              <div class="grid2 register-form-grid">
                <div>
                  <label for="email" style="display:block;margin-bottom:7px;font-weight:700;color:#334155">Email di accesso</label>
                  {_input("email", "email", "nome@studio.it", "", True, form=form)}
                </div>

                <div>
                  <label for="password" style="display:block;margin-bottom:7px;font-weight:700;color:#334155">Password (almeno {MIN_PASSWORD_LENGTH} caratteri)</label>
                  {_input("password", "password", "••••••••", "", True, form=form)}
                </div>

                <div>
                  <label for="password_confirm" style="display:block;margin-bottom:7px;font-weight:700;color:#334155">Conferma password</label>
                  {_input("password_confirm", "password", "Ripeti la password", "", True, form=form)}
                </div>

                <div>
                  <label for="company_name" style="display:block;margin-bottom:7px;font-weight:700;color:#334155">Ragione sociale</label>
                  {_input("company_name", "text", "Studio XYZ Srl", "", True, form=form)}
                </div>

                <div>
                  <label for="vat" style="display:block;margin-bottom:7px;font-weight:700;color:#334155">Partita IVA</label>
                  <small>11 cifre, con o senza IT. Mantieni gli zeri iniziali.</small>
                  {_input("vat", "text", "IT01234567897", "", True, form=form)}
                </div>

                <div>
                  <label for="sdi" style="display:block;margin-bottom:7px;font-weight:700;color:#334155">SDI</label>
                  {_input("sdi", "text", "XXXXXXX", "", True, form=form)}
                </div>

                <div>
                  <label for="pec" style="display:block;margin-bottom:7px;font-weight:700;color:#334155">PEC opzionale</label>
                  {_input("pec", "text", "pec@studiopec.it", form=form)}
                </div>

                <div>
                  <label for="contact_name" style="display:block;margin-bottom:7px;font-weight:700;color:#334155">Referente</label>
                  {_input("contact_name", "text", "Nome Cognome", "", True, form=form)}
                </div>

                <div>
                  <label for="contact_phone" style="display:block;margin-bottom:7px;font-weight:700;color:#334155">Cellulare referente</label>
                  {_input("contact_phone", "text", "+39 333 1234567", "", True, form=form)}
                </div>

                <div>
                  <label for="billing_address" style="display:block;margin-bottom:7px;font-weight:700;color:#334155">Indirizzo fatturazione opzionale</label>
                  {_input("billing_address", "text", "Via..., n°", form=form)}
                </div>

                <div>
                  <label for="billing_city" style="display:block;margin-bottom:7px;font-weight:700;color:#334155">Città opzionale</label>
                  {_input("billing_city", "text", "Benevento", form=form)}
                </div>

                <div>
                  <label for="billing_cap" style="display:block;margin-bottom:7px;font-weight:700;color:#334155">CAP opzionale</label>
                  {_input("billing_cap", "text", "82100", form=form)}
                </div>

                <div>
                  <label for="billing_province" style="display:block;margin-bottom:7px;font-weight:700;color:#334155">Provincia opzionale</label>
                  {_input("billing_province", "text", "BN", form=form)}
                </div>
              </div>

              <fieldset style="margin-top:18px;padding:16px;border:1px solid rgba(15,23,42,.14);border-radius:14px">
                <legend style="font-weight:800;padding:0 6px">Condizioni e privacy</legend>
                <label style="display:flex;gap:10px;align-items:flex-start;line-height:1.45">
                  <input type="checkbox" name="terms_accepted" value="{REQUIRED_LEGAL_DOCUMENTS['terms']}" required{terms_invalid} style="margin-top:4px">
                  <span>Ho letto e accetto i <a href="/terms" target="_blank" rel="noopener" style="text-decoration:underline !important;text-underline-offset:.15em">Termini di servizio</a> (versione {registration_version_label("terms")}).</span>
                </label>
                <label style="display:flex;gap:10px;align-items:flex-start;line-height:1.45;margin-top:10px">
                  <input type="checkbox" name="privacy_acknowledged" value="{REQUIRED_LEGAL_DOCUMENTS['privacy']}" required{privacy_invalid} style="margin-top:4px">
                  <span>Dichiaro di aver letto l’<a href="/privacy" target="_blank" rel="noopener" style="text-decoration:underline !important;text-underline-offset:.15em">informativa privacy</a> (versione {registration_version_label("privacy")}). Non è un consenso marketing.</span>
                </label>
                {terms_error}{privacy_error}
              </fieldset>

              <div class="register-actions" style="
                margin-top:22px;
                display:grid;
                grid-template-columns:1fr 1fr;
                gap:12px;
              ">
                <button class="btn btn-primary" type="submit" style="
                  border-radius:16px;
                  font-size:16px;
                  padding:15px 18px;
                  font-weight:800;
                ">
                  Crea account Studio
                </button>

                {existing_account}
              </div>

              <div class="note" style="margin-top:16px;background:rgba(255,255,255,.72)">
                I dati fiscali saranno usati per fatturazione e gestione operativa.
              </div>
            </form>
            <script defer src="/static/register-inline.js?v=3"></script>
          </div>

          <aside style="
            padding:42px;
            background:
              radial-gradient(circle at 20% 20%, rgba(191,219,254,.58), transparent 34%),
              radial-gradient(circle at 80% 35%, rgba(167,243,208,.48), transparent 38%),
              linear-gradient(135deg,rgba(239,246,255,.92),rgba(236,253,245,.92));
            border-left:1px solid rgba(2,8,23,.06);
            display:flex;
            flex-direction:column;
            justify-content:center;
          ">
            <div style="
              background:rgba(255,255,255,.72);
              border:1px solid rgba(2,8,23,.08);
              border-radius:26px;
              padding:28px;
              box-shadow:0 24px 60px rgba(2,8,23,.08);
            ">
              <div style="
                font-size:13px;
                font-weight:900;
                letter-spacing:.12em;
                text-transform:uppercase;
                color:#1d4ed8;
              ">
                Per studi grafici
              </div>

              <div class="h2" style="font-size:28px;margin-top:10px;line-height:1.15">
                Collabora con le cantine in modo più ordinato.
              </div>

              <div class="p" style="margin-top:12px;line-height:1.65">
                Lo studio può gestire clienti, inviti e permessi, mantenendo separati
                ruoli e responsabilità operative.
              </div>

              <div style="display:grid;gap:12px;margin-top:22px">
                <div class="note" style="margin:0;background:rgba(255,255,255,.70)">
                  <b>Inviti cantina</b><br>
                  Collega nuovi clienti con permessi chiari e gestione multi-cliente.
                </div>

                <div class="note" style="margin:0;background:rgba(255,255,255,.70)">
                  <b>Permessi operativi</b><br>
                  Visualizzazione, modifica e creazione gestite.
                </div>

                <div class="note" style="margin:0;background:rgba(255,255,255,.70)">
                  <b>QR per la stampa</b><br>
                  File QR pronti per grafica, stampa e consegna.
                </div>
              </div>
            </div>
          </aside>
        </div>
      </div>

      <style>
        @media (max-width: 900px) {{
          section {{
            padding:0 16px !important;
          }}

          .register-grid {{
            grid-template-columns:1fr !important;
          }}

          .register-grid aside {{
            border-left:0 !important;
            border-top:1px solid rgba(2,8,23,.06) !important;
            padding:28px !important;
          }}

          .register-grid > div {{
            padding:30px 22px !important;
          }}

          .register-form-grid,
          .register-actions {{
            grid-template-columns:1fr !important;
          }}
        }}
      </style>
    </section>
    {SHOW_HIDE_SCRIPT}
    """

    return registration_response(page(
        title="QRFACILE · Registrazione Studio",
        subtitle="Registrazione Studio",
        body_html=body,
        actions_html=actions,
        msg=msg,
        err=err,
    ), form, "/register-studio")


@router.post("/register-studio")
def register_studio_post(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    password_confirm: str = Form(...),
    company_name: str = Form(...),
    vat: str = Form(...),
    sdi: str = Form(...),
    pec: str = Form(""),
    contact_name: str = Form(...),
    contact_phone: str = Form(...),
    billing_address: str = Form(""),
    billing_city: str = Form(""),
    billing_cap: str = Form(""),
    billing_province: str = Form(""),
    terms_accepted: str = Form(""),
    privacy_acknowledged: str = Form(""),
    invite: str = Form(""),
    next: str = Form(""),
):
    email = (email or "").strip().lower()
    password = password or ""

    invite = invite.strip() if isinstance(invite, str) else ""
    typed = {
        "email": email, "company_name": company_name, "vat": vat, "sdi": sdi, "pec": pec,
        "contact_name": contact_name, "contact_phone": contact_phone,
        "billing_address": billing_address, "billing_city": billing_city,
        "billing_cap": billing_cap, "billing_province": billing_province,
    }

    def back(err: str, field: str = "", *, updated=False):
        return registration_error(
            request, "/register-studio", err, field=field, values=typed, invite=invite, next=next, updated=updated
        )

    if "@" not in email:
        return back("Email non valida", "email")

    policy_error = new_password_error(password)
    if policy_error:
        return back(policy_error, "password")

    if password != (password_confirm or ""):
        return back("Le password non coincidono", "password_confirm")

    if not terms_accepted or not privacy_acknowledged:
        return back(
            "Devi accettare i Termini e confermare la Privacy",
            "privacy_acknowledged" if terms_accepted else "terms_accepted",
        )
    if (terms_accepted, privacy_acknowledged) != (REQUIRED_LEGAL_DOCUMENTS["terms"], REQUIRED_LEGAL_DOCUMENTS["privacy"]):
        return back(
            "I documenti sono stati aggiornati. Rileggi le versioni indicate e conferma di nuovo.",
            "privacy_acknowledged" if terms_accepted == REQUIRED_LEGAL_DOCUMENTS["terms"] else "terms_accepted",
            updated=True,
        )

    company_name = (company_name or "").strip()
    vat = compact_vat(vat)
    sdi = (sdi or "").strip()
    pec = (pec or "").strip() or None
    contact_name = (contact_name or "").strip()
    contact_phone = (contact_phone or "").strip()

    billing_address = (billing_address or "").strip() or None
    billing_city = (billing_city or "").strip() or None
    billing_cap = (billing_cap or "").strip() or None
    billing_province = (billing_province or "").strip() or None

    if not company_name or not vat or not sdi or not contact_name or not contact_phone:
        missing = [key for key in REQUIRED_PROFILE_FIELDS if not (vat if key == "vat" else typed[key].strip())]
        return back("Compila tutti i campi obbligatori", missing[0])

    ts = now_epoch()
    pass_hash = pbkdf2_sha256.hash(password)

    try:
        with pg() as conn:
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute(
                    "SELECT id FROM users WHERE lower(email)=lower(%s) LIMIT 1",
                    (email,),
                )

                if cur.fetchone():
                    return back(EMAIL_TAKEN, "email")

                inv = None
                if invite:
                    inv = _studio_invite_get(cur, invite)
                    emsg = _studio_invite_error(inv, email)
                    if emsg:
                        return back(emsg, "email" if "indirizzo email" in emsg else "")

                try:
                    cur.execute(
                        """
                        INSERT INTO users(
                          email, pass_hash, role, created_at, email_verified,
                          email_verification_required, last_qr_type, pref_lock_qr_type
                        )
                        VALUES (%s,%s,'studio',%s,0,TRUE,'modulare',0)
                        RETURNING id
                        """,
                        (email, pass_hash, ts),
                    )
                    user_id = int(cur.fetchone()["id"])
                except UniqueViolation as exc:
                    raise EmailTaken from exc

                cur.execute(
                    """
                    INSERT INTO studios(
                        user_id, company_name, vat, sdi, pec, contact_name, contact_phone,
                        billing_address, billing_city, billing_cap, billing_province, billing_country, created_at
                    )
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'IT',%s)
                    """,
                    (
                        user_id,
                        company_name,
                        vat,
                        sdi,
                        pec,
                        contact_name,
                        contact_phone,
                        billing_address,
                        billing_city,
                        billing_cap,
                        billing_province,
                        ts,
                    ),
                )

                if inv:
                    _accept_studio_invite(cur, inv, user_id, ts)

                record_registration_acceptances(cur, user_id=user_id, request=request)

            conn.commit()
    except EmailTaken:
        return back(EMAIL_TAKEN, "email")
    except DatabaseError as exc:
        logger.error("Studio account not created: %s", type(exc).__name__)
        return back(ACCOUNT_NOT_CREATED)

    try:
        base_url = str(getattr(request.app.state, "app_base_url", "") or "").rstrip("/")
        if not base_url:
            base_url = f"{request.url.scheme}://{request.headers.get('host', '')}".rstrip("/")
        create_verification(user_id=user_id, base_url=base_url)
    except Exception:
        # Account remains restricted and can retry from /verify-email-required.
        pass

    if invite:
        return registration_success(request, f"/login?created=1&next={_invite_next_after_login(inv)}")

    return login_after_registration(request, next)
