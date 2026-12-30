"""Registrazione, recupero della password e verifica dell'email usati da chi e' gia' entrato.

"visitatore" vuol dire "chi guarda la pagina": la fixture ``nav`` di area_g5_ruoli_sito lo registra col ruolo collegato.
"""
from __future__ import annotations

import re
import secrets

import pytest
from ambiente import BASE
from area_g5_ruoli_sito import chi, nav  # noqa: F401 - fixture comprese
from passi_comuni2 import sessioni
from playwright.sync_api import expect
from prova_accesso import collegamento, link_recupero, sceglie_password, utente
from prova_cantina_inviti import _registra_cantina, _registra_studio
from prova_link import modulo_link  # noqa: F401 - accende la registrazione delle aziende

pytestmark = pytest.mark.area("g5_ruoli_sito_account")


def _registra_azienda(page, email, parola):
    for nome, valore in (("Nome dell'attività o tuo nome", "Bar Invitato"), ("Email", email), ("Password", parola),
                         ("Conferma password", parola)):
        page.get_by_label(nome, exact=True).fill(valore)
    return "Crea account"


# pagina: chi compila il modulo, ruolo salvato, dove si legge il nome salvato
REGISTRAZIONI = {
    "/register-winery": (_registra_cantina, "winery", "SELECT name AS nome FROM wineries WHERE owner_user_id=%s", "Cantina Invitata"),
    "/register-studio": (_registra_studio, "studio", "SELECT company_name AS nome FROM studios WHERE user_id=%s", "Studio Invitato"),
    "/register-business": (_registra_azienda, "business", "SELECT display_name AS nome FROM users WHERE id=%s", "Bar Invitato"),
}


@pytest.mark.parametrize("pagina", REGISTRAZIONI)
def prova_registrazione_da_collegato(nav, db, posta, pagina):  # noqa: F811
    """Chi e' entrato puo' creare un secondo account: nasce separato e la sua sessione resta aperta."""
    page, (compila, ruolo, dove, nome) = nav.page, REGISTRAZIONI[pagina]
    email = f"secondo-{secrets.token_hex(5)}@example.test"
    page.goto(pagina)
    pulsante = compila(page, email, secrets.token_urlsafe(16))
    for casella in ("terms_accepted", "privacy_acknowledged"):
        page.locator(f"input[name={casella}]").check()
    with nav.controllo(pagina, pulsante, f"nuovo account {ruolo} da verificare, separato da quello collegato", "visitatore"):
        page.get_by_role("button", name=pulsante, exact=True).click()
        expect(page).to_have_url(re.compile(r"/login\?created=1"))
        expect(page.get_by_text("Account creato. Ti abbiamo inviato un’email")).to_be_visible()
        riga = utente(db, email)
        assert (riga["role"], riga["email_verified"], riga["email_verification_required"]) == (ruolo, 0, True)
        assert db.execute(dove, (riga["id"],)).fetchone()["nome"] == nome
        assert db.execute("SELECT count(*) AS n FROM legal_acceptances WHERE user_id=%s", (riga["id"],)).fetchone()["n"] == 2
        collegamento(posta.attendi(email)[0])
        assert riga["id"] != nav.account["id"] and sessioni(db, riga) == 0
        assert nav.collegato(), "la sessione di chi era entrato non c'e' piu'"


def prova_recupero_password_da_collegato(nav, db, posta):  # noqa: F811
    """Chi e' entrato cambia la propria password dal recupero: tutte le sue sessioni si chiudono e vale solo la nuova."""
    page, account, nuova_parola = nav.page, nav.account, secrets.token_urlsafe(16)
    with nav.controllo("/forgot-password", "Invia link di recupero", "un solo messaggio, all'indirizzo di chi e' collegato", "visitatore"):
        # Dalla pagina di accesso non si passa piu': a chi e' gia' entrato si apre la sua area.
        page.goto("/forgot-password")
        page.get_by_label("Email", exact=True).fill(account["email"])
        page.get_by_role("button", name="Invia link di recupero").click()
        expect(page.get_by_role("status")).to_contain_text("Se l’email è registrata, riceverai un link")
        link = link_recupero(posta.attendi(account["email"])[0])
        assert len(posta.per(account["email"])) == 1 and nav.collegato()
    prima = utente(db, account["email"])["pass_hash"]
    page.goto(link)
    with nav.controllo("/reset-password", "Salva nuova password", "password cambiata e sessione chiusa", "visitatore"):
        sceglie_password(page, nuova_parola)
        expect(page).to_have_url(re.compile(r"/login\?reset=1"))
        expect(page.get_by_text("Password aggiornata. Ora puoi accedere.")).to_be_visible()
        assert utente(db, account["email"])["pass_hash"] != prima
        assert sessioni(db, account) == 0
    page.goto("/app/start")
    expect(page).to_have_url(re.compile("/login"))
    nav.entra(account["email"], account["parola"])
    expect(page.get_by_role("alert")).to_contain_text("Email o password sbagliate")
    nav.entra(account["email"], nuova_parola)
    expect(page).to_have_url(re.compile("/(app|studio|admin)"))
    assert nav.collegato()


def prova_verifica_email_da_collegato(nav, db, posta):  # noqa: F811
    page, account = nav.page, nav.account
    db.execute("UPDATE users SET email_verified=0, email_verification_required=TRUE WHERE id=%s", (account["id"],))
    nuova_email = "Chiedi una nuova email"  # chi è già entrato non deve accedere

    def collegamento_sbagliato():
        nav.ammetti("404")
        assert page.goto("/verify-email/collegamento-inesistente").status == 404
        expect(page.get_by_role("heading", level=1)).to_have_text("Verifica non riuscita")

    with nav.controllo("/verify-email/…", nuova_email, "si apre subito la richiesta di una nuova email", "visitatore"):
        collegamento_sbagliato()
        page.get_by_role("link", name=nuova_email).click()
        expect(page).to_have_url(f"{BASE}/verify-email-required")
        expect(page.get_by_role("heading", name="Verifica il tuo indirizzo email")).to_be_visible()
        expect(page.get_by_text(account["email"])).to_be_visible()
    page.get_by_role("button", name="Invia di nuovo l'email").click()
    link = collegamento(posta.attendi(account["email"])[0])
    with nav.controllo("/verify-email/…", "Vai alla tua area", "email confermata, poi si apre la sua area", "visitatore"):
        page.goto(link)
        expect(page.get_by_role("heading", level=1)).to_have_text("Email verificata")
        assert utente(db, account["email"])["email_verified"] == 1
        page.locator("main").get_by_role("link", name="Vai alla tua area", exact=True).click()
        expect(page).to_have_url(BASE + ("/app/dashboard" if nav.chi == "cantina" else "/app/start"))
        expect(page.locator(".sidebarUserEmail")).to_have_text(account["email"])
    with nav.controllo("/verify-email/…", "Vai alla tua area", "a email confermata porta alla sua area, senza chiedere altro", "visitatore"):
        collegamento_sbagliato()
        expect(page.get_by_role("link", name=nuova_email)).to_have_count(0)
        page.locator("main").get_by_role("link", name="Vai alla tua area", exact=True).click()
        expect(page).to_have_url(BASE + ("/app/dashboard" if nav.chi == "cantina" else "/app/start"))
        expect(page.locator(".sidebarUserEmail")).to_have_text(account["email"])
