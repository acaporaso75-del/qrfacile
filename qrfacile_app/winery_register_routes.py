import logging
import time
from urllib.parse import quote

from qrfacile_app.annual_packages import compact_vat
from qrfacile_app.pricing_config import FREE_WINE_CREDITS_ON_REGISTER, wine_pack_label
from fastapi import APIRouter, Request, Form, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from psycopg import Error as DatabaseError
from psycopg.errors import UniqueViolation
from psycopg.rows import dict_row
from passlib.hash import pbkdf2_sha256

from qrfacile_app.auth_routes import (
    ACCOUNT_NOT_CREATED,
    EMAIL_TAKEN,
    EmailTaken,
    SHOW_HIDE_SCRIPT,
    asked_invite,
    field_error,
    login_after_registration,
    registration_error,
    registration_form,
    registration_response,
    restored_note,
)
from qrfacile_app.db import pg
from qrfacile_app.legal_core import REQUIRED_LEGAL_DOCUMENTS, record_registration_acceptances, registration_version_label
from qrfacile_app.fiscal_profile import normalized_italian_fiscal_profile
from qrfacile_app.navigation_security import safe_local_path
from qrfacile_app.password_policy import MAX_PASSWORD_LENGTH, MIN_PASSWORD_LENGTH, new_password_error
from qrfacile_app.services.email_verification import create_verification
from qrfacile_app.ui_shell import page, top_actions, esc

router = APIRouter()
logger = logging.getLogger("qrfacile.register_winery")


def now() -> int:
    return int(time.time())


def _hash_pw(pw: str) -> str:
    return pbkdf2_sha256.hash(pw or "")


def _invite_get(cur, token: str) -> dict | None:
    token = (token or "").strip()
    if not token:
        return None

    cur.execute(
        """
        SELECT
               si.token,
               si.winery_id,
               si.inviter_user_id,
               si.studio_email,
               si.can_view,
               si.can_edit,
               si.can_create,
               si.created_at,
               si.expires_at,
               si.used_at,
               si.used_by_user_id,
               COALESCE(si.recommended_pack, '') AS recommended_pack,
               COALESCE(st.company_name, '') AS inviter_company_name,
               COALESCE(u.email, '') AS inviter_email
        FROM studio_invites si
        LEFT JOIN users u ON u.id = si.inviter_user_id
        LEFT JOIN studios st ON st.user_id = si.inviter_user_id
        WHERE si.token=%s
        LIMIT 1
        """,
        (token,),
    )
    return cur.fetchone()


def _invite_is_valid(inv: dict) -> tuple[bool, str]:
    if not inv:
        return False, "Invito non trovato"

    if inv.get("used_at"):
        return False, "Invito già usato"

    exp = int(inv.get("expires_at") or 0)
    if exp and exp < now():
        return False, "Invito scaduto"

    if not inv.get("inviter_user_id"):
        return False, "Invito non valido (studio mancante)"

    return True, ""


FISCAL_REGISTRATION_FIELDS = ("vat", "sdi", "pec", "billing_address", "city", "billing_cap", "province")


# Shown again after an error. Passwords and consents must never be listed here.
FORM_FIELDS = ("email", "name", "phone", *FISCAL_REGISTRATION_FIELDS)


def _fiscal_error_field(message: str, billing_address: str) -> str:
    if message.startswith("Completa"):
        return "city" if (billing_address or "").strip() else "billing_address"
    for text, field in (("Partita IVA", "vat"), ("CAP", "billing_cap"), ("Provincia", "province"), ("SDI", "sdi")):
        if text in message:
            return field
    return ""


def registration_fiscal_fields(*, name: str, billing_country: str = "IT", **fields: str) -> dict:
    """Fiscal data is optional at sign-up and enforced again at checkout.

    All fields empty: the account is created with an empty billing profile and
    the paid checkout redirects to the settings page to complete it. Any field
    filled: the whole profile is validated now, so stored data is coherent.
    """
    values = {key: (fields.get(key) or "").strip() for key in FISCAL_REGISTRATION_FIELDS}
    country = (billing_country or "IT").strip().upper() or "IT"
    values["vat"] = compact_vat(values["vat"])
    if not any(values.values()):
        return {"name": name.strip(), **values, "billing_country": country}
    return normalized_italian_fiscal_profile({"name": name, **values, "billing_country": country})


def _input(name: str, type_: str, placeholder: str, value: str = "", required: bool = False, form=None) -> str:
    invalid, message = field_error(form, name)
    if form is not None and type_ != "password":
        value = form.values.get(name, value)
    req = "required" if required else ""
    labels = {
        "email": "Email",
        "password": "Password",  # pragma: allowlist secret
        "password_confirm": "Conferma password",  # pragma: allowlist secret
        "name": "Nome cantina",
        "vat": "Partita IVA",
        "sdi": "Codice SDI",
        "pec": "PEC",
        "phone": "Telefono",
        "contact_name": "Nome del referente",
        "contact_phone": "Telefono del referente",
        "city": "Città",
        "province": "Provincia",
        "billing_address": "Indirizzo di fatturazione",
        "billing_cap": "CAP di fatturazione",
    }
    autocompletes = {
        "email": "email",
        "password": "new-password",  # pragma: allowlist secret
        "password_confirm": "new-password",  # pragma: allowlist secret
        "name": "organization",
        "pec": "section-pec email",
        "phone": "tel",
        "contact_name": "name",
        "contact_phone": "tel",
        "city": "section-billing billing address-level2",
        "province": "section-billing billing address-level1",
        "billing_address": "section-billing billing address-line1",
        "billing_cap": "section-billing billing postal-code",
    }
    autocomplete = autocompletes.get(name, "off")

    return f"""
<input class="input" id="{esc(name)}" name="{esc(name)}" type="{esc(type_)}" value="{esc(value)}"
  aria-label="{esc(labels.get(name, name.replace('_', ' ').title()))}"
  autocomplete="{esc(autocomplete)}" placeholder="{esc(placeholder)}" {req}{f' minlength="{MIN_PASSWORD_LENGTH}" maxlength="{MAX_PASSWORD_LENGTH}"' if type_ == 'password' else ''}{invalid}
  style="width:100%;font-size:15px;padding:14px 15px;border-radius:14px">{message}
""".strip()


@router.get("/register-winery", response_class=HTMLResponse)
def register_winery_get(request: Request, invite: str = "", err: str = "", msg: str = "", next: str = "", field: str = ""):
    invited = asked_invite(request, next)
    if invited and invited.resume and invited.account == "studio":
        return RedirectResponse("/register-studio?next=/app/invite/resume", status_code=303, headers={"Cache-Control": "no-store"})
    invite = (invite or "").strip()
    next = safe_local_path(next, fallback="")
    form = registration_form(request, "/register-winery", FORM_FIELDS, err=err, field=field)
    form.private = bool(invite or invited)  # l'indirizzo può contenere il codice dell'invito
    # Se questo browser ha aperto l'invito lo ritrova da solo, senza il codice nell'indirizzo. Altrimenti si torna al link chiesto.
    form.login_next = "/app/invite/resume" if invited and invited.resume else next or "/app/modules/wine/activate"
    login_url = "/login?next=" + quote(form.login_next, safe="/") if next else "/app/modules/wine/activate"
    terms_invalid, terms_error = field_error(form, "terms_accepted")
    privacy_invalid, privacy_error = field_error(form, "privacy_acknowledged")
    fiscal_open = " open" if form.field in FISCAL_REGISTRATION_FIELDS or any(
        form.values.get(key) for key in ("phone", *FISCAL_REGISTRATION_FIELDS)
    ) else ""

    # A duplicate email already has an inline login action with the invitation target.
    show_login = form.err != EMAIL_TAKEN
    existing_account = (
        f'<a class="btn" href="{esc(login_url)}" style="border-radius:16px;text-align:center;'
        'font-size:16px;padding:15px 18px">Ho già un account</a>' if show_login else ""
    )
    actions = top_actions(
        ("/", "Home"),
        *(((login_url, "Accedi"),) if show_login else ()),
        *([("/register-studio", "Registrati come Studio Grafico")] if not invited else []),
    )

    inv_note = ""
    if invite:
        try:
            with pg() as conn:
                with conn.cursor(row_factory=dict_row) as cur:
                    inv = _invite_get(cur, invite)
                    ok, emsg = _invite_is_valid(inv)

                    if ok:
                        invited_email = (inv.get("studio_email") or "").strip() or "-"
                        inviter_company = (inv.get("inviter_company_name") or "").strip()
                        inviter_email = (inv.get("inviter_email") or "").strip()

                        if inviter_company and inviter_email:
                            inviter_label = f"{inviter_company} · {inviter_email}"
                        elif inviter_company:
                            inviter_label = inviter_company
                        elif inviter_email:
                            inviter_label = inviter_email
                        else:
                            inviter_label = "Studio grafico"

                        perms = []
                        if inv.get("can_view"):
                            perms.append("vedere")
                        if inv.get("can_edit"):
                            perms.append("modificare")
                        if inv.get("can_create"):
                            perms.append("creare")

                        perms_txt = ", ".join(perms) if perms else "-"

                        recommended_pack = (inv.get("recommended_pack") or "").strip().lower()
                        recommended_txt = wine_pack_label(recommended_pack)

                        recommended_html = ""
                        if recommended_txt:
                            recommended_html = f"<br>Piano consigliato: <b>{esc(recommended_txt)}</b>"

                        inv_note = f"""
                        <div class="note" style="margin-top:16px;background:rgba(255,255,255,.72)">
                          <b>Invito Studio rilevato</b><br>
                          Studio invitante: <b>{esc(inviter_label)}</b><br>
                          Email cantina invitata: <b>{esc(invited_email)}</b><br>
                          Permessi: <b>{esc(perms_txt)}</b>{recommended_html}
                        </div>
                        """
                    else:
                        inv_note = f"""
                        <div class="note note-err" style="margin-top:16px">
                          <b>Invito:</b> {esc(emsg)}
                        </div>
                        """

        except Exception:
            inv_note = """
            <div class="note note-err" style="margin-top:16px">
              Errore nel controllo invito. Puoi comunque registrarti.
            </div>
            """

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
                background:rgba(20,184,166,.10);
                color:#0f766e;
                font-size:12px;
                font-weight:900;
                letter-spacing:.08em;
                text-transform:uppercase;
              ">
                Account Cantina
              </div>

              <h1 class="h1" style="margin:14px 0 0;font-size:36px;font-weight:inherit;letter-spacing:-.8px">
                Registrazione Cantina
              </h1>

              <div class="p" style="font-size:16px;margin-top:10px;line-height:1.6">
                Bastano email, password e nome della cantina: in un minuto hai
                3 QR vino gratuiti per provare. I dati di fatturazione servono solo per acquistare.
              </div>
            </div>

            {inv_note}
            {restored_note(form)}

            <form method="post" action="/register-winery" data-login-next="{esc(form.login_next)}" style="margin-top:26px">
              <input type="hidden" name="invite" value="{esc(invite)}">
              <input type="hidden" name="next" value="{esc(next)}">

              <div class="grid2 register-form-grid">
                <div>
                  <label for="email" style="display:block;margin-bottom:7px;font-weight:700;color:#334155">Email</label>
                  {_input("email", "email", "nome@cantina.it", "", True, form=form)}
                </div>

                <div>
                  <label for="password" style="display:block;margin-bottom:7px;font-weight:700;color:#334155">Password (almeno {MIN_PASSWORD_LENGTH} caratteri)</label>
                  {_input("password", "password", "••••••••", "", True, form=form)}
                </div>
              </div>

              <div class="grid2 register-form-grid" style="margin-top:14px">
                <div>
                  <label for="password_confirm" style="display:block;margin-bottom:7px;font-weight:700;color:#334155">Conferma password</label>
                  {_input("password_confirm", "password", "Ripeti la password", "", True, form=form)}
                </div>

                <div>
                  <label for="name" style="display:block;margin-bottom:7px;font-weight:700;color:#334155">Nome Cantina</label>
                  {_input("name", "text", "Cantina XYZ", "", True, form=form)}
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

              <details class="register-fiscal"{fiscal_open} style="margin-top:16px;padding:14px 16px;border:1px dashed rgba(15,23,42,.18);border-radius:14px;background:rgba(255,255,255,.6)">
                <summary style="cursor:pointer;font-weight:800;color:#334155">
                  Dati di fatturazione (facoltativi ora)
                </summary>
                <p class="p" style="margin:8px 0 0;font-size:14px;line-height:1.5">
                  Servono solo quando acquisti crediti: puoi inserirli adesso oppure
                  più tardi da Impostazioni cantina. I 3 QR gratuiti non li richiedono.
                </p>
              <div class="grid2 register-form-grid" style="margin-top:14px">
                <div>
                  <label for="vat" style="display:block;margin-bottom:7px;font-weight:700;color:#334155">P.IVA</label>
                  <small>11 cifre, con o senza IT. Mantieni gli zeri iniziali.</small>
                  {_input("vat", "text", "IT01234567897", form=form)}
                </div>

                <div>
                  <label for="sdi" style="display:block;margin-bottom:7px;font-weight:700;color:#334155">Codice SDI</label>
                  {_input("sdi", "text", "XXXXXXX", form=form)}
                </div>
              </div>

                <div class="grid2 register-form-grid" style="margin-top:14px">
                <div>
                  <label for="pec" style="display:block;margin-bottom:7px;font-weight:700;color:#334155">PEC (in alternativa allo SDI)</label>
                  {_input("pec", "text", "pec@cantinapec.it", form=form)}
                </div>

                <div>
                  <label for="phone" style="display:block;margin-bottom:7px;font-weight:700;color:#334155">Telefono</label>
                  {_input("phone", "text", "+39 0824 ...", form=form)}
                </div>
              </div>

                <div class="grid2 register-form-grid" style="margin-top:14px">
                <div>
                  <label for="billing_address" style="display:block;margin-bottom:7px;font-weight:700;color:#334155">Indirizzo di fatturazione</label>
                  {_input("billing_address", "text", "Via..., n°", form=form)}
                </div>

                <div>
                  <label for="city" style="display:block;margin-bottom:7px;font-weight:700;color:#334155">Città</label>
                  {_input("city", "text", "Benevento", form=form)}
                </div>
              </div>

                <div class="grid2 register-form-grid" style="margin-top:14px">
                <div>
                  <label for="billing_cap" style="display:block;margin-bottom:7px;font-weight:700;color:#334155">CAP</label>
                  {_input("billing_cap", "text", "82100", form=form)}
                </div>

                <div>
                  <label for="province" style="display:block;margin-bottom:7px;font-weight:700;color:#334155">Provincia</label>
                  {_input("province", "text", "BN", form=form)}
                </div>
              </div>
              </details>

              <input type="hidden" name="billing_country" value="IT">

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
                  Crea account Cantina
                </button>

                {existing_account}
              </div>

              <div class="note" style="margin-top:16px;background:rgba(255,255,255,.72)">
                Dopo la registrazione potrai creare lotti, caricare immagini, compilare i dati obbligatori
                ed esportare il QR per la stampa.
              </div>
            </form>
            <script defer src="/static/register-inline.js?v=1"></script>
          </div>

          <aside style="
            padding:42px;
            background:
              radial-gradient(circle at 20% 20%, rgba(167,243,208,.55), transparent 34%),
              radial-gradient(circle at 80% 35%, rgba(191,219,254,.58), transparent 38%),
              linear-gradient(135deg,rgba(236,253,245,.92),rgba(239,246,255,.92));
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
                color:#0f766e;
              ">
                Per le cantine
              </div>

              <div class="h2" style="font-size:28px;margin-top:10px;line-height:1.15">
                Etichette digitali vino sempre aggiornabili.
              </div>

              <div class="p" style="margin-top:12px;line-height:1.65">
                Un’area semplice per creare lotti, gestire dati obbligatori
                e generare QR dinamici professionali.
              </div>

              <div style="display:grid;gap:12px;margin-top:22px">
                <div class="note" style="margin:0;background:rgba(255,255,255,.70)">
                  <b>QR dinamico per il vino</b><br>
                  Informazioni digitali collegate al lotto.
                </div>

                <div class="note" style="margin:0;background:rgba(255,255,255,.70)">
                  <b>Dati aggiornabili</b><br>
                  Modifica e consultazione semplice.
                </div>

                <div class="note" style="margin:0;background:rgba(255,255,255,.70)">
                  <b>QR per la stampa</b><br>
                  File QR pronti per grafica, tipografia e archivio.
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
        title="QRFACILE · Registrazione Cantina",
        subtitle="Registrazione Cantina",
        body_html=body,
        actions_html=actions,
        msg=msg,
        err=err,
    ), form, "/register-winery")


@router.post("/register-winery")
def register_winery_post(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    password_confirm: str = Form(...),
    name: str = Form(...),
    vat: str = Form(""),
    sdi: str = Form(""),
    pec: str = Form(""),
    phone: str = Form(""),
    contact_name: str = Form(""),
    contact_phone: str = Form(""),
    billing_address: str = Form(""),
    city: str = Form(""),
    billing_cap: str = Form(""),
    province: str = Form(""),
    billing_country: str = Form("IT"),
    terms_accepted: str = Form(""),
    privacy_acknowledged: str = Form(""),
    invite: str = Form(""),
    next: str = Form(""),
):
    email = (email or "").strip().lower()
    password = password or ""

    invite = invite.strip() if isinstance(invite, str) else ""
    typed = {
        "email": email, "name": name, "phone": phone, "vat": vat, "sdi": sdi, "pec": pec,
        "billing_address": billing_address, "city": city, "billing_cap": billing_cap, "province": province,
    }

    def back(err: str, field: str = "", *, updated=False):
        return registration_error(
            request, "/register-winery", err, field=field, values=typed, invite=invite, next=next, updated=updated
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

    name = (name or "").strip()
    if not name:
        return back("Indica il nome della cantina", "name")

    try:
        fiscal = registration_fiscal_fields(
            name=name,
            vat=vat,
            sdi=sdi,
            pec=pec,
            billing_address=billing_address,
            city=city,
            billing_cap=billing_cap,
            province=province,
            billing_country=billing_country,
        )
    except HTTPException as exc:
        message = str(exc.detail)
        return back(message, _fiscal_error_field(message, billing_address))

    try:
        with pg() as conn:
            with conn.cursor(row_factory=dict_row) as cur:

                inv = None
                if invite:
                    inv = _invite_get(cur, invite)
                    ok, msg = _invite_is_valid(inv)

                    if not ok:
                        return back(msg)

                try:
                    cur.execute(
                        """
                        INSERT INTO users (
                          email, pass_hash, role, created_at, email_verified, email_verification_required
                        )
                        VALUES (%s,%s,'winery',%s,0,TRUE)
                        RETURNING id
                        """,
                        (email, _hash_pw(password), now()),
                    )
                    user_id = int(cur.fetchone()["id"])

                except UniqueViolation as exc:
                    raise EmailTaken from exc

                cur.execute(
                    """
                    INSERT INTO wineries (
                      owner_user_id, name, vat, sdi, pec, phone, city, province,
                      billing_address, billing_cap, billing_country, created_at
                    )
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                    RETURNING id
                    """,
                    (
                        user_id,
                        fiscal["name"],
                        fiscal["vat"],
                        fiscal["sdi"],
                        fiscal["pec"],
                        (phone or "").strip(),
                        fiscal["city"],
                        fiscal["province"],
                        fiscal["billing_address"],
                        fiscal["billing_cap"],
                        fiscal["billing_country"],
                        now(),
                    ),
                )
                winery_id = int(cur.fetchone()["id"])

                # Crediti gratuiti iniziali QRFACILE:
                # 3 crediti wine = 3 QR vino da 10 anni oppure 1 QR da 25 anni + 1 QR da 10 anni.
                cur.execute(
                    """
                    INSERT INTO credit_ledger
                      (user_id, credit_type, delta, reason, ref_table, ref_id, created_at)
                    VALUES
                      (%s, 'wine', %s, 'seed', 'users', %s, %s)
                    """,
                    (user_id, FREE_WINE_CREDITS_ON_REGISTER, user_id, now()),
                )

                if inv:
                    studio_user_id = int(inv["inviter_user_id"])

                    cur.execute(
                        """
                        INSERT INTO studio_clients (studio_user_id, winery_id, can_view, can_edit, can_create, created_at)
                        VALUES (%s,%s,%s,%s,%s,%s)
                        ON CONFLICT DO NOTHING
                        """,
                        (
                            studio_user_id,
                            winery_id,
                            bool(inv.get("can_view")),
                            bool(inv.get("can_edit")),
                            bool(inv.get("can_create")),
                            now(),
                        ),
                    )

                    cur.execute(
                        """
                        UPDATE studio_invites
                        SET used_at=%s,
                            used_by_user_id=%s,
                            winery_id=%s
                        WHERE token=%s
                        """,
                        (now(), user_id, winery_id, inv["token"]),
                    )

                record_registration_acceptances(cur, user_id=user_id, request=request)

                conn.commit()
    except EmailTaken:
        return back(EMAIL_TAKEN, "email")
    except DatabaseError as exc:
        logger.error("Winery account not created: %s", type(exc).__name__)
        return back(ACCOUNT_NOT_CREATED)

    try:
        base_url = str(getattr(request.app.state, "app_base_url", "") or "").rstrip("/")
        if not base_url:
            base_url = f"{request.url.scheme}://{request.headers.get('host', '')}".rstrip("/")
        create_verification(user_id=user_id, base_url=base_url)
    except Exception:
        # Account remains restricted and can retry from /verify-email-required.
        pass

    return login_after_registration(request, next)
