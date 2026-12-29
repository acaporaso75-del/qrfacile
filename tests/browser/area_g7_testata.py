"""Avviso di /login per chi e' gia' entrato: usato dalle prove del sito fatte con una sessione aperta."""
from __future__ import annotations

from ambiente import BASE
from playwright.sync_api import expect

TITOLO, AVVISO = "QRFACILE · Sei già collegato", "Sei già collegato"
VAI, CAMBIA = "Vai alla tua area", "Esci e accedi"


def avviso_account(page, email=""):
    """Si vede l'avviso e non il modulo; con ``email`` si controlla anche quale account nomina."""
    expect(page).to_have_title(TITOLO)
    expect(page.get_by_role("heading", level=1)).to_have_text(AVVISO)
    expect(page.locator('form[action="/login"]')).to_have_count(0)
    if email:
        expect(page.locator("main")).to_contain_text(email)


def area_di(ruolo):
    return BASE + ("/app/dashboard" if ruolo == "cantina" else "/app/start")
