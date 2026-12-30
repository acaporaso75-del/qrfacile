"""Centro inviti: numeri di vino ed etichetta solo quando servono, anche senza JavaScript, e passo successivo dopo l'invito accettato."""
from __future__ import annotations

import os
import re

import pytest
from aiuti_etichette import entra, prepara, testo_pagina  # noqa: F401 - prepara e' una fixture
from ambiente import BASE, VISTE
from passi_comuni2 import RUOLI, persona, rientra
from playwright.sync_api import expect
from prova_ruoli import invito_diretto
from sito import controlla_contenuto

pytestmark = pytest.mark.area("g8_centro_inviti")
CENTRO, INVITO = "/app/invitations", "/app/invite/studio/accept/…"
VINO, ETICHETTA = "Numero del vino, solo per un singolo vino", "Numero dell'etichetta, solo per una singola etichetta"


def nello_schermo(page):
    page.wait_for_load_state()  # senza lo stile la larghezza non vale
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def invito(dsn, tipo, mittente, email, cantina_id=None):
    """Il link di un invito creato con la funzione dell'app."""
    os.environ["DATABASE_URL"] = dsn
    from qrfacile_app.services.invitations import create_invitation

    creato = create_invitation(invite_type=tipo, inviter=mittente, recipient_email=email, winery_id=cantina_id, permissions={"can_view": True})
    return f"/app/invite/{tipo}/accept/{creato['raw_token']}"


def salvato(db, email):
    return db.execute("SELECT invite_type, wine_id, label_id, status FROM invites WHERE invitee_email=%s", (email,)).fetchone()


def prova_g8_i_numeri_compaiono_quando_servono(nav, db, cantina, nuovo_studio, prepara):  # noqa: F811
    dati, page = prepara("bozza"), nav.page
    entra(nav, cantina)
    vino, etichetta, tipo = page.get_by_label(VINO), page.get_by_label(ETICHETTA), page.get_by_label("Tipo di invito")
    for scelta, visibile, numero in (("studio", None, None), ("wine", vino, dati["w"]), ("label", etichetta, dati["l"])):
        page.goto(CENTRO)
        for titolo in ("Email del destinatario", "Tipo di invito", "Permessi"):
            expect(page.locator("main").get_by_text(titolo, exact=True)).to_be_visible()
        for campo in (vino, etichetta):
            expect(campo).to_be_hidden()
        # Un numero scritto per un altro tipo non deve partire con l'invito.
        tipo.select_option("wine")
        vino.fill("999999")
        tipo.select_option(scelta)
        for campo in (vino, etichetta):
            (expect(campo).to_be_visible if campo is visibile else expect(campo).to_be_hidden)()
        nello_schermo(page)
        studio = nuovo_studio()
        with nav.controllo(CENTRO, "Crea invito", f"{scelta}: invito creato proprio per ciò che si è scelto"):
            page.get_by_label("Email del destinatario").fill(studio["email"])
            if visibile:
                visibile.fill(str(numero))
            page.get_by_role("button", name="Crea invito", exact=True).click()
            expect(page.get_by_label("Link di invito")).to_be_visible()
            assert tuple(salvato(db, studio["email"]).values()) == (
                scelta, numero if scelta == "wine" else None, numero if scelta == "label" else None, "pending")


def prova_g8_senza_javascript_il_modulo_si_usa(nav, db, cantina, nuovo_studio, prepara):  # noqa: F811
    """La spia dei clic qui non scrive nulla: conta l'effetto."""
    dati, studio = prepara("bozza"), nuovo_studio()
    contesto = nav.browser.new_context(locale="it-IT", base_url=BASE, java_script_enabled=False, **VISTE[nav.vista])
    try:
        page = contesto.new_page()
        page.goto("/login")
        rientra(page, cantina)
        expect(page).to_have_url(re.compile("/app/"))
        page.goto(CENTRO)
        expect(page.get_by_label(VINO)).to_be_visible()
        page.get_by_label("Email del destinatario").fill(studio["email"])
        page.get_by_label("Tipo di invito").select_option("label")
        page.get_by_label(ETICHETTA).fill(str(dati["l"]))
        page.get_by_role("button", name="Crea invito", exact=True).click()
        expect(page.get_by_label("Link di invito")).to_be_visible()
        assert tuple(salvato(db, studio["email"]).values()) == ("label", None, dati["l"], "pending")
    finally:
        contesto.close()


@pytest.mark.parametrize("ruolo", ["studio", "collaboratore", "admin"])
def prova_g8_dall_invito_accettato_alla_cantina(nav, dsn, db, cantina, ruolo):
    page, account, tipo = nav.page, persona(db, ruolo), "collaborator" if ruolo == "collaboratore" else "studio"
    link = invito(dsn, tipo, {"id": cantina["id"], "role": "winery"}, account["email"], cantina["cantina_id"])
    entra(nav, account)
    page.goto(link)
    page.get_by_role("button", name="Accetta invito", exact=True).click()
    expect(page.get_by_text("Invito accettato correttamente")).to_be_visible()
    nello_schermo(page)
    with nav.controllo(CENTRO, "Apri la cantina", "si apre la cantina appena collegata", ruolo):
        page.get_by_role("link", name="Apri la cantina", exact=True).click()
        expect(page).to_have_url(f"{BASE}/studio/winery/{cantina['cantina_id']}")
        expect(testo_pagina(page)).to_contain_text(cantina["nome"])
    if ruolo == "admin":
        return
    db.execute("DELETE FROM studio_clients WHERE studio_user_id=%s", (account["id"],))
    page.goto(CENTRO)
    expect(testo_pagina(page)).to_contain_text(cantina["nome"])
    expect(page.get_by_role("link", name="Apri la cantina", exact=True)).to_have_count(0)


def prova_g8_la_cantina_vede_gli_studi_collegati(nav, dsn, db, cantina, nuovo_studio):
    page, studio = nav.page, nuovo_studio()
    link = invito(dsn, "winery", {"id": studio["id"], "role": "studio"}, cantina["email"])
    entra(nav, cantina)
    page.goto(link)
    page.get_by_role("button", name="Accetta invito", exact=True).click()
    expect(page.get_by_text("Invito accettato correttamente")).to_be_visible()
    with nav.controllo(CENTRO, "Vedi gli studi collegati", "si apre l'elenco, con lo studio appena collegato"):
        page.get_by_role("link", name="Vedi gli studi collegati", exact=True).click()
        expect(page).to_have_url(f"{BASE}/app/winery/settings#studi-grafici")
        expect(testo_pagina(page)).to_contain_text(studio["email"])
    db.execute("DELETE FROM studio_clients WHERE studio_user_id=%s", (studio["id"],))
    page.goto(CENTRO)
    expect(testo_pagina(page)).to_contain_text(studio["email"])
    expect(page.get_by_role("link", name="Vedi gli studi collegati", exact=True)).to_have_count(0)


@pytest.mark.parametrize("ruolo", ["visitatore", *RUOLI])
def prova_g8_testata_dell_invito(nav, dsn, db, cantina, nuovo_studio, ruolo):
    page = nav.page
    _, link = invito_diretto(dsn, cantina, nuovo_studio(), {"can_view": True})
    if ruolo != "visitatore":
        entra(nav, persona(db, ruolo))
    for nome, arrivo in (("Home", "/"), ("Assistenza", "/support")):
        page.goto(link)
        nello_schermo(page)
        expect(page.locator(".topbar-actions .btn-primary")).to_have_count(0)
        with nav.controllo(INVITO, nome, f"in testata: apre {arrivo}", ruolo):
            page.locator(".topbar-actions").get_by_role("link", name=nome, exact=True).click()
            expect(page).to_have_url(BASE + arrivo)
            controlla_contenuto(page, arrivo)
