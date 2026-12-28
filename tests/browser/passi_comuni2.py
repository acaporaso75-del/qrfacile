"""Passi delle prove sugli elementi comuni visti da studio, collaboratore e amministratore."""
from __future__ import annotations

import re

import psycopg
from aiuti_etichette import assegna, collega
from ambiente import RADICE, crea_account
from passi_admin_studio import COMMISSIONI
from playwright.sync_api import expect
from strumenti import menu_dal_telefono

RUOLI = {"studio": "studio", "collaboratore": "collaborator", "admin": "admin", "cantina": "winery", "business": "business"}
INTERNI = ("studio", "collaboratore", "admin")
ACCESSO = re.compile(r"/login(\?[^#]*)?$")


def persona(db, ruolo):
    account = {**crea_account(db, RUOLI[ruolo]), "ruolo": ruolo}
    if ruolo == "studio":
        db.execute("INSERT INTO studios (user_id, company_name, created_at) VALUES (%s,%s,1)",
                   (account["id"], f"Studio Segno {account['codice']}"))
    return account


def da_lavoro(db, account, cantina, etichetta, *, export=True):
    """Lo studio riceve l'etichetta, l'amministratore sceglie la cantina: come fanno invito, assegnazione e contesto."""
    if account["ruolo"] == "admin":
        db.execute("UPDATE users SET admin_active_winery_id=%s WHERE id=%s", (cantina["cantina_id"], account["id"]))
    else:
        collega(db, cantina, account)
        assegna(db, etichetta, account, export=export)


def tabella_commissioni(dsn):
    with psycopg.connect(dsn, autocommit=True) as db:
        db.execute(COMMISSIONI)


def migrazioni_di_staging(dsn, *nomi):
    """Le migrazioni vere, che accettano solo il database di staging, sul database usa e getta della CI.

    Cambia in memoria il solo nome atteso: tabelle e vincoli restano quelli dei file.
    """
    with psycopg.connect(dsn, autocommit=True) as db:
        base = db.execute("SELECT current_database()").fetchone()[0]
        assert base.startswith("qrfacile_test_")
        for nome in nomi:
            testo = (RADICE / "sql" / f"2026_{nome}.sql").read_text(encoding="utf-8")
            assert "'qrfacile_staging_db'" in testo
            db.execute(testo.replace("'qrfacile_staging_db'", f"'{base}'"))


def sessioni(db, account):
    return db.execute("SELECT count(*) AS n FROM sessions WHERE user_id=%s", (account["id"],)).fetchone()["n"]


def uscita(page, zona):
    """«Logout» per come lo legge una persona, che sia un link o un pulsante."""
    return page.locator(zona).get_by_text("Logout", exact=True)


def menu_in_alto(page):
    """«Menu» della testata; sul telefono e' quello del menu in fondo, raggiunto con il salto."""
    return menu_dal_telefono(page) or page.locator(".topbar-actions").get_by_role("link", name="Menu", exact=True)


def rientra(page, account):
    """Accede dalla pagina di accesso gia' aperta, senza cambiarne l'indirizzo."""
    expect(page).to_have_url(ACCESSO)
    page.get_by_label("Email", exact=True).fill(account["email"])
    page.get_by_label("Password", exact=True).fill(account["parola"])
    page.get_by_role("button", name="Entra", exact=True).click()
