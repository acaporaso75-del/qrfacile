"""Prove g7_ruoli_a: le prove gia' scritte per la cantina, rifatte da chi entra con un altro ruolo.

Un file prova_g7_ruoli_a_* importa le prove originali e, da qui, le fixture che cambiano solo la persona:
``chi`` e' il ruolo, ``cantina`` e' una persona di quel ruolo, ``nav`` lo scrive nel registro.
"""
from __future__ import annotations

import re
import types

import pytest
from area_g5_ruoli_app import ruoli, solo  # noqa: F401 - li usano le prove
from passi_comuni2 import RUOLI, persona
from playwright.sync_api import expect

ALTRI = ("studio", "collaboratore", "business", "admin")


def con(prova, **cambi):
    """La stessa prova, con gli stessi casi, dove alcuni aiuti del suo file sono sostituiti."""
    copia = types.FunctionType(prova.__code__, {**prova.__globals__, **cambi}, prova.__name__, prova.__defaults__, prova.__closure__)
    copia.pytestmark = list(getattr(prova, "pytestmark", []))
    return copia


def per(prova, *nomi):
    """La stessa prova soltanto per questi ruoli."""
    return pytest.mark.parametrize("chi", nomi)(con(prova))


@pytest.fixture
def cantina(db, chi):
    """Chi possiede biglietti, campagne e schede della prova: una persona del ruolo scelto."""
    return persona(db, chi)


@pytest.fixture
def nav(nav, db, chi):
    """Nel registro va il ruolo di chi e' entrato, controllato nel database; un ruolo scritto dalla prova resta quello."""
    page, entra, controllo = nav.page, nav.entra, nav.controllo

    def entra_e_controlla(email, parola, altra=None):
        entra(email, parola, altra)
        if altra is not None and altra is not page:
            return
        assert db.execute("SELECT role FROM users WHERE email=%s", (email,)).fetchone()["role"] == RUOLI[chi]
        expect(page).not_to_have_url(re.compile("/login"))
        if chi == "admin":
            page.goto("/app/start")  # l'amministratore arriva alla sua console, gli altri direttamente al lavoro

    def controllo_di_chi_entra(pagina, elemento, atteso, ruolo="", destinazione=""):
        return controllo(pagina, elemento, atteso, ruolo or chi, destinazione)

    nav.ruolo, nav.entra, nav.controllo = chi, entra_e_controlla, controllo_di_chi_entra
    return nav
