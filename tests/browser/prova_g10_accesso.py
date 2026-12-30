"""Invito che non si perde fra registrazione e accesso, invito che il browser non ricorda più e «Torna indietro» premuto dalla cantina."""
from __future__ import annotations

import secrets

import pytest
from aiuti_etichette import testo_pagina
from ambiente import BASE
from passi_admin_studio import entra
from passi_comuni2 import RUOLI, persona, rientra, sessioni
from playwright.sync_api import expect
from prova_g7_ruoli_c_inviti import invito_dello_studio
from prova_g8_centro_inviti import invito
from prova_g8_invito import ACCESSO, INVITO, stato_invito
from prova_ruoli import invito_diretto
from sito import controlla_contenuto

pytestmark = pytest.mark.area("g10_accesso")
CENTRO, PAGINA_INVITO = "/app/invitations", "/app/invite/…/accept/…"
APRI, RIAPRI = "Apri l’invito", "Riapri l’invito"


def nello_schermo(page):
    page.wait_for_load_state()  # senza lo stile la larghezza non vale
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def dimentica(page):
    """Passano più di 30 minuti: il browser perde il riferimento all'invito, il link resta valido."""
    page.context.clear_cookies(name="invite_resume")


def accetta(page, db, numero):
    page.get_by_role("button", name="Accetta invito", exact=True).click()
    expect(page.get_by_text("Invito accettato correttamente")).to_be_visible()
    assert stato_invito(db, numero) == "accepted"


@pytest.mark.parametrize("nome, zona", [("Accedi", ".topbar-actions"), ("Ho già un account", 'form[action="/register-studio"]')], ids=["testata", "modulo"])
def prova_g10_dalla_registrazione_studio_all_accesso(nav, dsn, db, cantina, nuovo_studio, nome, zona):
    page, studio = nav.page, nuovo_studio()
    numero, link = invito_diretto(dsn, cantina, studio, {"can_view": True})
    page.goto(link)
    page.get_by_role("link", name="Registrati per accettare", exact=True).click()
    expect(page).to_have_url(f"{BASE}/register-studio?next={INVITO}")
    nello_schermo(page)
    with nav.controllo("/register-studio", nome, "si apre l'accesso con l'invito ancora aperto", "visitatore", f"/login?next={INVITO}"):
        page.locator(zona).get_by_role("link", name=nome, exact=True).click()
        expect(page).to_have_url(ACCESSO)
    rientra(page, studio)
    expect(page).to_have_url(BASE + INVITO)
    accetta(page, db, numero)


def prova_g10_pagina_dell_invito_rimasta_aperta(nav, dsn, db, cantina, nuovo_studio):
    """Il visitatore torna dopo più di 30 minuti: l'accesso ritrova il link della pagina da cui viene."""
    page, studio = nav.page, nuovo_studio()
    numero, link = invito_diretto(dsn, cantina, studio, {"can_view": True})
    page.goto(link)
    dimentica(page)
    page.get_by_role("link", name="Accedi per accettare", exact=True).click()
    expect(page).to_have_url(ACCESSO)
    rientra(page, studio)
    expect(page).to_have_url(link)
    accetta(page, db, numero)


@pytest.mark.parametrize("ruolo", ["visitatore", *RUOLI])
def prova_g10_dall_accesso_si_apre_l_invito(nav, dsn, db, cantina, nuovo_studio, ruolo):
    page = nav.page
    _, link = invito_diretto(dsn, cantina, nuovo_studio(), {"can_view": True})
    if ruolo != "visitatore":
        entra(nav, persona(db, ruolo))
    page.goto(f"/login?created=1&next={link.removeprefix(BASE)}")
    expect(testo_pagina(page)).to_contain_text("Prima di registrarti apri l’invito")
    nello_schermo(page)
    with nav.controllo("/login", APRI, "si apre l'invito, che da qui in poi il browser ricorda", ruolo):
        page.locator("main").get_by_role("link", name=APRI, exact=True).click()
        expect(page).to_have_url(link)
        expect(testo_pagina(page)).to_contain_text("Sei stato invitato")
        assert [c for c in page.context.cookies() if c["name"] == "invite_resume"]


@pytest.mark.parametrize("ruolo", ["visitatore", *RUOLI])
def prova_g10_invito_non_ricordato(nav, db, cantina, ruolo):
    """Senza il riferimento e senza il link: la pagina spiega che cosa fare e ogni pulsante porta in un posto utile."""
    page, account = nav.page, cantina if ruolo == "cantina" else persona(db, "studio" if ruolo == "visitatore" else ruolo)
    if ruolo != "visitatore":
        entra(nav, account)
    nav.ammetti("404")

    def apri():
        assert page.goto(INVITO).status == 404
        expect(page.get_by_role("heading", level=1)).to_have_text("Riapri il link dell’invito")
        expect(testo_pagina(page)).to_contain_text("chiedi a chi ti ha invitato")
        nello_schermo(page)

    apri()
    with nav.controllo(INVITO, "Assistenza", "apre il supporto", ruolo, "/support"):
        page.locator("main").get_by_role("link", name="Assistenza", exact=True).click()
        expect(page).to_have_url(f"{BASE}/support")
        controlla_contenuto(page, "/support")
    apri()
    if ruolo == "visitatore":
        with nav.controllo(INVITO, "Accedi", "dopo l'accesso si apre il Centro inviti", ruolo, f"/login?next={CENTRO}"):
            page.locator("main").get_by_role("link", name="Accedi", exact=True).click()
            expect(page).to_have_url(f"{BASE}/login?next={CENTRO}")
            rientra(page, account)
            expect(page).to_have_url(BASE + CENTRO)
            expect(page.get_by_role("heading", level=1)).to_have_text("Centro inviti")
    elif ruolo == "business":
        expect(page.locator("main").get_by_role("link", name="Centro inviti")).to_have_count(0)
    else:
        with nav.controllo(INVITO, "Centro inviti", "si apre il Centro inviti", ruolo, CENTRO):
            page.locator("main").get_by_role("link", name="Centro inviti", exact=True).click()
            expect(page).to_have_url(BASE + CENTRO)
            expect(page.get_by_role("heading", level=1)).to_have_text("Centro inviti")


@pytest.mark.parametrize("ruolo", [r for r in RUOLI if r != "business"])
def prova_g10_risposta_arrivata_tardi(nav, dsn, db, cantina, nuovo_studio, ruolo):
    """L'invito resta in attesa: dal messaggio si riapre e si accetta."""
    page, account = nav.page, cantina if ruolo == "cantina" else persona(db, ruolo)
    if ruolo == "cantina":
        link = invito_dello_studio(dsn, nuovo_studio(), account["email"])[1]
    else:  # ogni account risponde solo all'invito del suo tipo
        link = invito(dsn, "collaborator" if ruolo == "collaboratore" else "studio", {**cantina, "role": "winery"}, account["email"], cantina["cantina_id"])
    numero = db.execute("SELECT id FROM invites WHERE invitee_email=%s", (account["email"],)).fetchone()["id"]
    entra(nav, account)
    page.goto(link)
    dimentica(page)
    nav.ammetti("404")
    page.get_by_role("button", name="Accetta invito", exact=True).click()
    expect(testo_pagina(page)).to_contain_text("La tua risposta non è stata registrata")
    assert stato_invito(db, numero) == "pending"
    nello_schermo(page)
    with nav.controllo("/app/invite/decide", RIAPRI, "si torna all'invito, ancora in attesa", ruolo):
        page.locator("main").get_by_role("link", name=RIAPRI, exact=True).click()
        expect(page).to_have_url(BASE + link)
        expect(page.get_by_role("button", name="Accetta invito", exact=True)).to_be_visible()
    accetta(page, db, numero)


def prova_g10_la_cantina_torna_indietro_da_un_errore(nav, db, cantina):
    page, inesistente = nav.page, "/app/wine/999999999"
    entra(nav, cantina)
    nav.ammetti("404")
    page.goto("/")
    with nav.controllo("/app/wine/…", "Torna indietro", "si ritrova la pagina di prima, con la sessione ancora aperta", "cantina"):
        assert page.goto(inesistente).status == 404
        expect(page.locator("main a.btn")).to_have_text(["Torna indietro", "Assistenza"])
        nello_schermo(page)
        page.get_by_role("link", name="Torna indietro", exact=True).click()
        expect(page).to_have_url(f"{BASE}/")
        controlla_contenuto(page, "/")
        assert sessioni(db, cantina) == 1


@pytest.mark.parametrize("ruolo", ["studio", "collaboratore", "admin"])
def prova_g10_centro_inviti_vuoto(nav, db, ruolo):
    """Chi può invitare arriva al modulo e lo usa davvero; all'amministratore il pulsante non si propone."""
    page, account, email = nav.page, persona(db, ruolo), f"cantina-{secrets.token_hex(5)}@example.test"
    entra(nav, account)
    page.goto(CENTRO)
    expect(testo_pagina(page)).to_contain_text("Qui troverai gli inviti")
    nello_schermo(page)
    invita = page.locator("main").get_by_role("link", name="Invita una cantina", exact=True)
    if ruolo == "admin":
        expect(invita).to_have_count(0)
        return
    with nav.controllo(CENTRO, "Invita una cantina", "si apre il modulo dell'Area Studio, e l'invito si crea", ruolo, "/studio#studio-invite-form"):
        invita.click()
        expect(page).to_have_url(f"{BASE}/studio#studio-invite-form")
        expect(page.locator("#studio-invite-form")).to_be_in_viewport()
    page.get_by_label("Email della cantina da invitare", exact=True).fill(email)
    page.locator("#studio-invite-form").get_by_role("button", name="Invita una cantina", exact=True).click()
    expect(page.get_by_label("Link di invito")).to_be_visible()
    assert db.execute("SELECT status FROM invites WHERE invitee_email=%s", (email,)).fetchone()["status"] == "pending"
    page.goto(CENTRO)
    expect(testo_pagina(page)).not_to_contain_text("Qui troverai gli inviti")
