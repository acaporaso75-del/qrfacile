"""Dalla pagina d'errore di un acquisto gia' avviato ai propri ordini, per i ruoli che mancavano. PayPal finto."""
from __future__ import annotations

import pytest
from area_g5_ruoli_app import db, nav, persona, ruoli  # noqa: F401 - fixture
from finto_paypal import chromium, paypal  # noqa: F401 - fixture
from prova_g5_voci_a_ordini import prova_dall_errore_agli_ordini  # noqa: F401
from prova_smartcard_acquisto import cliente, tabelle_delle_vendite  # noqa: F401 - fixture

pytestmark = pytest.mark.area("g7_ruoli_c_errore")
chi = ruoli("studio", "collaboratore", "business", "admin")


@pytest.fixture
def cantina(persona):  # noqa: F811
    """Nella prova originale compra la cantina: qui la persona del ruolo provato, con il suo biglietto."""
    return persona
