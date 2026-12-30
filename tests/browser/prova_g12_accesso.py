"""Giro 12: la pagina «Accedi», l'email di un invito che ne sostituisce un altro e l'invito ricordato dopo la registrazione."""
from __future__ import annotations

import secrets
import time

import pytest
from aiuti_etichette import entra
from ambiente import BASE
from playwright.sync_api import expect
from prova_cantina_inviti import _registra_cantina, _registra_studio
from prova_g8_invito import INVITO, PAGINE, invito_per

pytestmark = pytest.mark.area("g12_accesso")
CENTRO = "/app/invitations"
FRASE = "Usa questo link: sostituisce quello che ti avevamo mandato prima."


def nello_schermo(page):
    page.wait_for_load_state()  # senza lo stile la larghezza non vale
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def prova_g12_dal_recupero_alla_pagina_accedi(nav):
    page = nav.page
    for pagina in ("/forgot-password", "/reset-password?token=inesistente"):
        page.goto(pagina)
        nello_schermo(page)
        with nav.controllo(pagina.split("?")[0], "Torna all'accesso", "si apre la pagina «Accedi»", "visitatore", destinazione="/login"):
            page.locator("main").get_by_role("link", name="Torna all'accesso", exact=True).click()
            expect(page).to_have_url(f"{BASE}/login")
            expect(page).to_have_title("QRFACILE · Accedi")
            expect(page.get_by_role("heading", level=1)).to_have_text("Accedi a QRFACILE")
            nello_schermo(page)


def prova_g12_il_secondo_invito_dice_quale_link_usare(nav, posta, cantina, nuovo_studio):
    page, email, link = nav.page, nuovo_studio()["email"], []
    entra(nav, cantina)
    for volta, atteso in enumerate(("il primo messaggio non parla di altri link", "il secondo messaggio dice di usare il suo link"), 1):
        page.goto(CENTRO)
        with nav.controllo(CENTRO, "Crea invito", atteso):
            page.get_by_label("Email del destinatario").fill(email)
            page.get_by_role("button", name="Crea invito", exact=True).click()
            link.append(page.get_by_label("Link di invito").input_value())
            messaggi = [m.get_content() for m in posta.attendi(email, volta)]
            assert len(messaggi) == volta and link[-1] in messaggi[-1]
            assert (FRASE in messaggi[-1]) is (volta == 2)
    ospite = nav.nuovo_contesto().new_page()
    nav.ammetti("410")
    ospite.goto(link[0])
    expect(ospite.locator("main")).to_contain_text("Questo invito è stato revocato")
    ospite.goto(link[1])
    expect(ospite.locator("main")).to_contain_text("Sei stato invitato")


@pytest.mark.parametrize("tipo", ["studio", "cantina"])
def prova_g12_la_registrazione_fa_ripartire_i_trenta_minuti(nav, dsn, cantina, nuovo_studio, tipo):
    page, email, parola = nav.page, f"nuova-{secrets.token_hex(5)}@example.test", secrets.token_urlsafe(16)
    _, link = invito_per(dsn, tipo, email, cantina, nuovo_studio)
    page.goto(link)

    def riferimento():
        return next(c for c in nav.contesto.cookies() if c["name"] == "invite_resume")

    # Come se l'invito fosse aperto da 28 minuti: ne restano due.
    aperto = riferimento()
    nav.contesto.add_cookies([{**aperto, "expires": time.time() + 120}])
    assert riferimento()["expires"] < time.time() + 130
    page.goto(f"{PAGINE[tipo]}?next={INVITO}")
    crea = (_registra_cantina if tipo == "cantina" else _registra_studio)(page, email, parola)
    for casella in ("terms_accepted", "privacy_acknowledged"):
        page.locator(f"input[name={casella}]").check()
    with nav.controllo(PAGINE[tipo], crea, "account creato: l'invito resta ricordato per altri 30 minuti", "visitatore"):
        page.get_by_role("button", name=crea, exact=True).click()
        expect(page).to_have_url(f"{BASE}/login?created=1&next={INVITO}")
        nuovo = riferimento()
        assert 1700 < nuovo["expires"] - time.time() < 1810
        assert {k: v for k, v in nuovo.items() if k != "expires"} == {k: v for k, v in aperto.items() if k != "expires"}
    nello_schermo(page)
