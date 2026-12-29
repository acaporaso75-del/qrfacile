"""Menù, Quiz, Eventi, Magazzino, grafiche AI e un piano pagato su PayPal finto, per studio, collaboratore e amministratore."""
from __future__ import annotations

import re

import prova_cantina_moduli
import pytest
from aiuti_etichette import entra
from area_g5_ruoli_app import cantina_dei_moduli as cantina  # noqa: F401 - fixture
from area_g5_ruoli_app import db, nav, persona, ruoli, solo  # noqa: F401 - fixture comprese
from finto_paypal import chromium, paypal  # noqa: F401 - fixture
from passi_comuni2 import persona as nuova_persona
from playwright.sync_api import expect
from prova_acquisti_piani import tabelle_dei_piani  # noqa: F401 - fixture automatica
from prova_cantina_moduli import entrata, prova_grafiche_e_piani_dal_menu, prova_paga_un_piano, tutto_acceso  # noqa: F401
from prova_link_pagine import nuovo
from prova_moduli_comuni import modulo, prova_dalla_prima_bozza_all_anteprima, prova_dalla_pubblicazione_alla_scansione  # noqa: F401
from prova_moduli_dettagli import prova_magazzino_giacenza  # noqa: F401

pytestmark = pytest.mark.area("g5_ruoli_app_moduli")
chi = ruoli("studio", "collaboratore", "admin")

prova_riquadro_del_modulo = solo(prova_cantina_moduli.prova_riquadro_del_modulo, "modulo", ["menu", "vcard"])


# ------------------------------------------------------------------ QR Link dell'amministratore


@pytest.mark.parametrize("chi", ["admin"])
def prova_g5_admin_senza_condizioni_di_link(nav, db, persona, chi):  # noqa: F811
    """Le condizioni di QR Link le accetta il cliente: all'amministratore non vengono chieste."""
    page, modulo_condizioni = nav.page, 'form[action="/app/link/accept"]'
    cliente = nav.altro_accesso(nuova_persona(db, "studio"))
    entra(nav, persona)
    with nav.controllo("/app/link", "condizioni di QR Link", "non previste per il ruolo: l'elenco si apre subito, uno studio invece le trova"):
        cliente.goto("/app/link")
        expect(cliente.locator(modulo_condizioni)).to_have_count(1)
        page.goto("/app/link")
        expect(page.locator(modulo_condizioni)).to_have_count(0)
        expect(page.locator('main a[href="/app/link/new"]').first).to_be_visible()


@pytest.mark.parametrize("chi", ["admin"])
@pytest.mark.parametrize("tipo", ["link", "minipage", "pdf"])
def prova_g5_admin_compila_il_contenuto(nav, persona, chi, tipo):  # noqa: F811
    page = nav.page
    entra(nav, persona)
    nuovo(page, tipo)
    with nav.controllo("/app/link/…", "Compila il contenuto", f"{tipo}: la pagina scorre fino al contenuto da compilare"):
        page.get_by_role("link", name="Compila il contenuto", exact=True).click()
        expect(page).to_have_url(re.compile(f"#link-edit-{tipo}$"))
        expect(page.locator(f"#link-edit-{tipo}")).to_be_in_viewport()
