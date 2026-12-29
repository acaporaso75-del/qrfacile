"""Invito aperto con l'account sbagliato, o senza un account: si esce o ci si registra e si torna all'invito, anche senza JavaScript."""
from __future__ import annotations

import os
import re
import secrets

import pytest
from ambiente import BASE, VISTE
from passi_admin_studio import entra
from passi_comuni2 import RUOLI, persona, rientra, sessioni
from playwright.sync_api import expect
from prova_cantina_inviti import _registra_cantina, _registra_studio
from prova_ruoli import invito_diretto

pytestmark = pytest.mark.area("g8_invito")
CAMBIA, INVITO = "Esci da questo account", "/app/invite/resume"
ACCESSO = f"{BASE}/login?next={INVITO}"
REGISTRA = {"cantina": "Registrati come Cantina", "studio": "Registrati come Studio Grafico"}
PAGINE = {"cantina": "/register-winery", "studio": "/register-studio"}


def stato_invito(db, numero):
    return db.execute("SELECT status FROM invites WHERE id=%s", (numero,)).fetchone()["status"]


def invito_sbagliato(page, invitato):
    expect(page.locator("main")).to_contain_text("Questo invito è destinato a un altro indirizzo email.")
    assert invitato["email"] not in page.content()


@pytest.mark.parametrize("ruolo", list(RUOLI))
def prova_g8_esce_e_torna_all_invito(nav, dsn, db, cantina, nuovo_studio, ruolo):
    page, invitato, altro = nav.page, nuovo_studio(), persona(db, ruolo)
    numero, link = invito_diretto(dsn, cantina, invitato, {"can_view": True})
    entra(nav, altro)
    page.goto(link)
    invito_sbagliato(page, invitato)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    with nav.controllo("/app/invite/studio/accept/…", CAMBIA, "sessione chiusa e pagina di accesso che riporta all'invito", ruolo, "/logout"):
        page.get_by_role("button", name=CAMBIA, exact=True).click()
        expect(page).to_have_url(ACCESSO)
        assert sessioni(db, altro) == 0
    rientra(page, invitato)
    expect(page).to_have_url(BASE + INVITO)
    expect(page.get_by_role("button", name="Accetta invito", exact=True)).to_be_visible()
    assert stato_invito(db, numero) == "pending"


@pytest.mark.parametrize("ruolo", list(RUOLI))
def prova_g8_senza_javascript(nav, dsn, db, cantina, nuovo_studio, ruolo):
    """Senza JavaScript la spia dei clic non scrive nulla: qui conta l'effetto, la voce è registrata dalla prova qui sopra."""
    invitato, altro = nuovo_studio(), persona(db, ruolo)
    numero, link = invito_diretto(dsn, cantina, invitato, {"can_view": True})
    contesto = nav.browser.new_context(locale="it-IT", base_url=BASE, java_script_enabled=False, **VISTE[nav.vista])
    try:
        page = contesto.new_page()
        page.goto("/login")
        rientra(page, altro)
        expect(page).to_have_url(re.compile("/(app|studio|admin)"))
        page.goto(link)
        invito_sbagliato(page, invitato)
        page.get_by_role("button", name=CAMBIA, exact=True).click()
        expect(page).to_have_url(ACCESSO)
        assert sessioni(db, altro) == 0
        rientra(page, invitato)
        expect(page).to_have_url(BASE + INVITO)
        page.get_by_role("button", name="Accetta invito", exact=True).click()
        expect(page.get_by_text("Invito accettato correttamente")).to_be_visible()
        assert stato_invito(db, numero) == "accepted"
    finally:
        contesto.close()


@pytest.mark.parametrize("zona", ["main", ".topbar-actions"], ids=["pagina", "testata"])
@pytest.mark.parametrize("tipo", ["studio", "cantina"])
def prova_g8_dall_accesso_ci_si_registra_e_si_ritrova_l_invito(nav, dsn, db, cantina, nuovo_studio, tipo, zona):
    os.environ["DATABASE_URL"] = dsn
    from qrfacile_app.services.invitations import create_invitation

    page, email, parola = nav.page, f"nuova-{secrets.token_hex(5)}@example.test", secrets.token_urlsafe(16)
    da_studio = tipo == "cantina"
    mittente = {"id": nuovo_studio()["id"], "role": "studio"} if da_studio else {"id": cantina["id"], "role": "winery"}
    genere = "winery" if da_studio else "studio"
    invito = create_invitation(invite_type=genere, inviter=mittente, recipient_email=email,
                               winery_id=None if da_studio else cantina["cantina_id"], permissions={"can_view": True})
    page.goto(f"/app/invite/{genere}/accept/{invito['raw_token']}")
    page.get_by_role("link", name="Accedi per accettare", exact=True).click()
    expect(page).to_have_url(ACCESSO)
    arrivo = f"{PAGINE[tipo]}?next={INVITO}"
    with nav.controllo("/login", REGISTRA[tipo], "si apre la registrazione, che conserva l'invito aperto", "visitatore", arrivo):
        page.locator(zona).get_by_role("link", name=REGISTRA[tipo], exact=True).click()
        expect(page).to_have_url(BASE + arrivo)
        expect(page.locator("input[name=next]").first).to_have_value(INVITO)
    crea = (_registra_cantina if da_studio else _registra_studio)(page, email, parola)
    for casella in ("terms_accepted", "privacy_acknowledged"):
        page.locator(f"input[name={casella}]").check()
    page.get_by_role("button", name=crea, exact=True).click()
    expect(page).to_have_url(f"{BASE}/login?created=1&next={INVITO}")
    db.execute("UPDATE users SET email_verified=1 WHERE email=%s", (email,))  # come dopo il link ricevuto per email
    rientra(page, {"email": email, "parola": parola})
    expect(page).to_have_url(BASE + INVITO)
    page.get_by_role("button", name="Accetta invito", exact=True).click()
    expect(page.get_by_text("Invito accettato correttamente")).to_be_visible()
    assert stato_invito(db, invito["id"]) == "accepted"


@pytest.mark.parametrize("ruolo", list(RUOLI))
def prova_g8_registrazione_da_collegato(nav, db, ruolo):
    """Chi è entrato e ha appena creato un secondo account ritrova la pagina di accesso: anche da lì l'invito non si perde."""
    page, account = nav.page, persona(db, ruolo)
    entra(nav, account)
    for tipo, nome in REGISTRA.items():
        arrivo = f"{PAGINE[tipo]}?next={INVITO}"
        for zona, dove in (("main", "nella pagina"), (".topbar-actions", "in testata")):
            page.goto(f"/login?created=1&next={INVITO}")
            with nav.controllo("/login", nome, f"{dove}: si apre la registrazione, che conserva l'invito aperto", ruolo, arrivo):
                page.locator(zona).get_by_role("link", name=nome, exact=True).click()
                expect(page).to_have_url(BASE + arrivo)
                expect(page.locator("input[name=next]").first).to_have_value(INVITO)
    assert sessioni(db, account) == 1
