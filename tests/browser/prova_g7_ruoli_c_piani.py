"""Piani dei moduli scelti e pagati dalla cantina su un PayPal finto e locale: le prove dell'azienda, con la cantina."""
from __future__ import annotations

import pytest
from area_g5_ruoli_app import db, nav, persona, ruoli  # noqa: F401 - fixture
from finto_paypal import chromium, dai_dati_fattura, paypal  # noqa: F401 - fixture comprese
from prova_acquisti_piani import entrata, prova_collegamenti, prova_scelta_e_acquisto, tabelle_dei_piani  # noqa: F401

pytestmark = pytest.mark.area("g7_ruoli_c_piani")
chi = ruoli("cantina")


@pytest.fixture
def azienda(db, persona):  # noqa: F811
    """Nelle prove dei piani compra un'azienda: qui una cantina senza crediti, con i dati per la fattura."""
    db.execute("INSERT INTO wineries (owner_user_id, name, created_at) VALUES (%s,%s,1)", (persona["id"], f"Cantina Piani {persona['codice']}"))
    dai_dati_fattura(db, persona)
    return persona
