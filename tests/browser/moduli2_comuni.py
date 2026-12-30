"""Persone, accessi e passi comuni alle prove moduli2_*: ogni ruolo usa le stesse pagine della cantina."""
from __future__ import annotations

import re

from ambiente import BASE, crea_account
from playwright.sync_api import expect

# Nome del ruolo nella matrice e valore nel database.
RUOLI = {"cantina": "winery", "studio": "studio", "collaboratore": "collaborator", "business": "business", "admin": "admin"}


def entrato(nav, db, ruolo, page=None):
    """Crea una persona con quel ruolo e la fa entrare; restituisce l'account."""
    account = crea_account(db, RUOLI[ruolo])
    nav.entra(account["email"], account["parola"], page)
    expect(page or nav.page).to_have_url(re.compile(r"/(app|studio|admin)(/|$|\?)"))
    return account


def scade_la_sessione(db, account):
    assert db.execute("DELETE FROM sessions WHERE user_id=%s", (account["id"],)).rowcount >= 1


def al_login(page):
    expect(page).to_have_url(re.compile("/login"))
    expect(page.get_by_role("button", name="Entra", exact=True)).to_be_visible()


def negata(page, titolo="Accesso non consentito"):
    """Pagina d'errore chiara, senza i contenuti della pagina chiesta."""
    expect(page.get_by_role("heading", level=1)).to_have_text(titolo)


def al_centro_moduli(page):
    expect(page).to_have_url(f"{BASE}/app/start")
    expect(page).to_have_title("QRFACILE · Centro Moduli")
