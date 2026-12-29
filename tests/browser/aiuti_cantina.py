"""Aiuti delle prove prova_cantina_*: stati di partenza del primo vino, uscita, sessione scaduta."""
from __future__ import annotations

import re

import pytest
from aiuti_etichette import crea_vino, foto, prepara  # noqa: F401 - prepara e' una fixture condivisa
from playwright.sync_api import expect

# Righe da togliere al vino completo perche' manchi proprio quel dato.
MANCA = {
    "nutrizione": ("wine_nutrition", "wine_recycle_items"),
    "imballaggi": ("wine_recycle_items",),
    "foto": (),
}


@pytest.fixture
def al_passo(db, app, cantina, prepara):  # noqa: F811
    """Porta il primo vino della cantina al passo indicato: i passi prima sono fatti, questo no."""
    def fai(passo: str) -> dict:
        if passo == "nome":
            return prepara("vuoto")
        if passo == "lotto":
            crea_vino(db, cantina)
            return {}
        if passo == "ingredienti":
            return prepara("bozza")
        if passo == "pubblica":
            dati = prepara("foto")
            foto(app, db, dati["w"], "back")
            return dati
        dati = prepara("completo")
        for tabella in MANCA[passo]:
            db.execute(f"DELETE FROM {tabella} WHERE wine_id=%s", (dati["w"],))
        return dati
    return fai


def contenuto(page):
    """Le pagine piu' vecchie non hanno <main>."""
    return page.locator("main" if page.locator("main").count() else "body")


def pulsante_di_uscita(page):
    """«Logout» o «Esci» della pagina, che sia un collegamento o il pulsante di un modulo."""
    dove = contenuto(page)
    nome = re.compile("^(Logout|Esci)$")
    return dove.get_by_role("link", name=nome).or_(dove.get_by_role("button", name=nome)).first


def sessioni(db, account: dict) -> int:
    return db.execute("SELECT count(*) AS n FROM sessions WHERE user_id=%s", (account["id"],)).fetchone()["n"]


def chiudi_sessioni(db, account: dict) -> None:
    db.execute("DELETE FROM sessions WHERE user_id=%s", (account["id"],))


def sessione_scaduta(page) -> None:
    """La pagina di accesso dice perche' si deve entrare di nuovo. L'indirizzo lo controlla la prova, accanto al clic."""
    expect(page.get_by_text("La sessione è scaduta. Accedi di nuovo.")).to_be_visible()


def rientra(page, account: dict) -> None:
    """Accesso dalla pagina di login gia' aperta, che ricorda dove si voleva andare."""
    page.get_by_label("Email", exact=True).fill(account["email"])
    page.get_by_label("Password", exact=True).fill(account["parola"])
    page.get_by_role("button", name="Entra", exact=True).click()
