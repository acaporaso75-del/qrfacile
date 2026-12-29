"""Piani dei moduli su PayPal finto e QR Link di prima dei moduli, per studio, collaboratore e amministratore."""
from __future__ import annotations

import pytest
from area_g5_ruoli_app import cantina_dei_moduli as cantina  # noqa: F401 - fixture
from area_g5_ruoli_app import db, nav, persona, ruoli  # noqa: F401 - fixture
from finto_paypal import chromium, dai_dati_fattura, paypal  # noqa: F401 - fixture comprese
from prova_acquisti_piani import entrata, prova_collegamenti, prova_scelta_e_acquisto, tabelle_dei_piani  # noqa: F401
from prova_altri_moduli import prova_collegamenti_del_qr_link  # noqa: F401

pytestmark = pytest.mark.area("g5_ruoli_app_piani")
chi = ruoli("studio", "collaboratore", "admin")


@pytest.fixture
def azienda(db, persona):  # noqa: F811
    """Nelle prove dei piani compra un'azienda: qui compra la persona del ruolo provato."""
    dai_dati_fattura(db, persona)
    return persona
