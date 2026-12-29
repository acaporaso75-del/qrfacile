"""Menù, Quiz, Eventi, Magazzino, grafiche AI e un piano pagato su PayPal finto, per studio, collaboratore e amministratore."""
from __future__ import annotations

import prova_cantina_moduli
import pytest
from area_g5_ruoli_app import cantina_dei_moduli as cantina  # noqa: F401 - fixture
from area_g5_ruoli_app import db, nav, persona, ruoli, solo  # noqa: F401 - fixture comprese
from finto_paypal import chromium, paypal  # noqa: F401 - fixture
from prova_acquisti_piani import tabelle_dei_piani  # noqa: F401 - fixture automatica
from prova_cantina_moduli import entrata, prova_grafiche_e_piani_dal_menu, prova_paga_un_piano, tutto_acceso  # noqa: F401
from prova_link_pagine import prova_compila_il_contenuto, prova_condizioni_ed_elenco
from prova_moduli_comuni import modulo, prova_dalla_prima_bozza_all_anteprima, prova_dalla_pubblicazione_alla_scansione  # noqa: F401
from prova_moduli_dettagli import prova_magazzino_giacenza  # noqa: F401

pytestmark = pytest.mark.area("g5_ruoli_app_moduli")
chi = ruoli("studio", "collaboratore", "admin")

prova_riquadro_del_modulo = solo(prova_cantina_moduli.prova_riquadro_del_modulo, "modulo", ["menu", "vcard"])
# Le condizioni di QR Link le accettano gia' tutti gli altri ruoli nelle prove moduli2_link.
prova_condizioni_ed_elenco = solo(prova_condizioni_ed_elenco, "chi", ["admin"])
prova_compila_il_contenuto = solo(prova_compila_il_contenuto, "chi, tipo", [("admin", tipo) for tipo in ("link", "minipage", "pdf")])


@pytest.fixture
def azienda(persona):  # noqa: F811
    """Le prove di QR Link sono scritte per un'azienda: qui entra la persona del ruolo provato."""
    return persona
