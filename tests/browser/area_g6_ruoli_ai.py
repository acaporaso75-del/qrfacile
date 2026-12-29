"""Parti comuni alle prove g6_ruoli_ai: chi entra, pagine pubblicate da lui, prova gratuita. L'AI e' sempre finta e locale."""
from __future__ import annotations

import pytest
from grafica_comuni2 import tabelle_della_grafica
from passi_admin_studio import entra
from passi_comuni2 import persona
from prova_comuni2_grafica import pagina_pubblicata
from prova_link import pubblica_link
from prova_link_pagine import nuovo
from prova_marketing import prepara
from strumenti_moduli import accendi, riga


@pytest.fixture(scope="session", autouse=True)
def pronto(dsn):
    tabelle_della_grafica(dsn)
    accendi(dsn, "link", "menu", "events", "quiz", "warehouse")


def entrato(nav, db, ruolo):
    """Una persona nuova di questo ruolo, gia' entrata."""
    account = persona(db, ruolo)
    prepara(nav.contesto)
    entra(nav, account)
    return account


def pubblicata(nav, db, account, modulo, request):
    """Come pagina_pubblicata; all'amministratore QR Link non chiede le condizioni (modules/link/app_ui.py, _accepted)."""
    if modulo != "link" or account["ruolo"] != "admin":
        return pagina_pubblicata(nav, db, account, modulo, request)
    page = nav.page
    numero = nuovo(page, "minipage")
    page.locator("#mp-title").fill("Bar Centrale")
    page.locator("#mp-text").fill("Aperti tutti i giorni")
    page.get_by_role("button", name="Usa Mini-pagina e salva").click()
    pubblica_link(page)
    return f"/app/link/{numero}", "/app/link/…", riga(db, numero)["slug"]


def piano_di_prova(db, account, inizio="now()", fine="now()+interval '90 days'"):
    """La prova di 90 giorni gia' avviata: il pulsante che la avvia ha le sue prove in comuni2_attiva."""
    db.execute(f"""INSERT INTO module_passes (owner_id, sku, source, request_key, amount_cents, starts_at, ends_at)
                   VALUES (%s,'trial','trial',%s,0,{inizio},{fine})""", (account["id"], f"prova-{account['codice']}"))
