"""Ci si registra da un indirizzo che contiene l'invito: il codice sparisce dall'indirizzo e l'invito si ritrova e si accetta."""
from __future__ import annotations

import secrets

import pytest
from ambiente import BASE
from passi_comuni2 import rientra
from playwright.sync_api import expect
from prova_cantina_inviti import _registra_cantina, _registra_studio
from prova_g8_invito import INVITO, PAGINE, invito_per, stato_invito

pytestmark = pytest.mark.area("g11_inviti")


@pytest.mark.parametrize("ricordato", [True, False], ids=["ricordato", "non-ricordato"])
@pytest.mark.parametrize("tipo", ["studio", "cantina"])
def prova_g11_dopo_la_registrazione_il_codice_non_resta(nav, dsn, db, cantina, nuovo_studio, tipo, ricordato):
    page, email, parola = nav.page, f"nuova-{secrets.token_hex(5)}@example.test", secrets.token_urlsafe(16)
    numero, link = invito_per(dsn, tipo, email, cantina, nuovo_studio)
    codice = link.rsplit("/", 1)[1]
    if ricordato:
        page.goto(link)
    page.goto(f"{PAGINE[tipo]}?next={link}")
    crea = (_registra_cantina if tipo == "cantina" else _registra_studio)(page, email, parola)
    for casella in ("terms_accepted", "privacy_acknowledged"):
        page.locator(f"input[name={casella}]").check()
    with nav.controllo(PAGINE[tipo], crea, "account creato: l'accesso ritrova l'invito senza il suo codice", "visitatore"):
        page.get_by_role("button", name=crea, exact=True).click()
        expect(page).to_have_url(f"{BASE}/login?created=1&next={INVITO}")
    expect(page.locator("main")).to_contain_text("Per rispondere all’invito serve un account")
    assert codice not in page.content()
    page.wait_for_load_state()  # senza lo stile la larghezza non vale
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    db.execute("UPDATE users SET email_verified=1 WHERE email=%s", (email,))  # come dopo il link ricevuto per email
    rientra(page, {"email": email, "parola": parola})
    expect(page).to_have_url(BASE + INVITO)
    page.get_by_role("button", name="Accetta invito", exact=True).click()
    expect(page.get_by_text("Invito accettato correttamente")).to_be_visible()
    assert stato_invito(db, numero) == "accepted"
