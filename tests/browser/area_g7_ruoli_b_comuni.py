"""Aiuti delle prove g7_ruoli_b: chi entra ha gia' davanti il vino della cantina, con il ruolo scelto nella prova."""
from __future__ import annotations

import pytest
from aiuti_collaboratore import affida, collega_persona
from aiuti_etichette import entra
from ambiente import BASE
from passi_comuni2 import RUOLI, persona
from playwright.sync_api import expect

INTERNI = ("studio", "collaboratore", "admin")
DEL_VINO = ("cantina", *INTERNI)
COLLEGATI = (*DEL_VINO, "business")
LINGUE = (("EN", "en", "Ingredients"), ("IT", "it", "Ingredienti"))


def chi_entra(db, cantina, ruolo, *etichette):
    """La cantina stessa, oppure una persona di quel ruolo con il permesso di creare e le etichette affidate.

    L'azienda non lavora per nessuna cantina: ha solo il suo account."""
    if ruolo == "cantina":
        return {**cantina, "ruolo": ruolo}
    account = persona(db, ruolo)
    if ruolo == "admin":
        db.execute("UPDATE users SET admin_active_winery_id=%s WHERE id=%s", (cantina["cantina_id"], account["id"]))
    elif ruolo != "business":
        collega_persona(db, cantina, account, crea=True)
        for etichetta in etichette:
            affida(db, etichetta, account)
    return account


@pytest.fixture
def al_lavoro(nav, db, cantina, prepara):
    """Vino della cantina nello stato scelto e persona del ruolo scelto gia' entrata."""
    def fai(ruolo: str, stato: str) -> dict:
        dati = prepara(stato)
        account = chi_entra(db, cantina, ruolo, dati["l"])
        entra(nav, account)
        return {**dati, "account": account}
    return fai


def ancora_entrato(nav, db, account) -> None:
    """La sessione aperta dal browser e' viva ed e' di una persona con il ruolo provato."""
    assert any(c["name"] == "session_token" for c in nav.contesto.cookies())
    riga = db.execute("SELECT count(*) AS n FROM sessions s JOIN users u ON u.id=s.user_id WHERE u.id=%s AND u.role=%s",
                      (account["id"], RUOLI[account["ruolo"]])).fetchone()
    assert riga["n"] == 1


def cambia_lingua(nav, pagina: str, indirizzo: str, testo: str, ruolo: str) -> None:
    """Preme le due lingue della pagina del vino: stesso indirizzo, stesso vino, testi nella lingua scelta."""
    page = nav.page
    page.goto(indirizzo)
    for sigla, lingua, parola in LINGUE:
        with nav.controllo(pagina, sigla, f"stesso vino in {lingua}", ruolo):
            page.locator(".languageSwitch").get_by_role("link", name=sigla, exact=True).click()
            expect(page).to_have_url(f"{BASE}{indirizzo}?lang={lingua}")
            expect(page.locator("html")).to_have_attribute("lang", lingua)
            expect(page.get_by_text(parola, exact=True).first).to_be_visible()
            expect(page.get_by_role("heading", level=1)).to_have_text(testo)
