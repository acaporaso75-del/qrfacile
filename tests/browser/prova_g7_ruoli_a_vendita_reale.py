"""Pulsante SmartCard con la scritta della vendita reale, per collaboratore e amministratore. Paga il finto PayPal locale."""
from __future__ import annotations

import prova_g5_voci
import pytest
from area_g7_ruoli_a import solo
from finto_paypal import chromium, paypal  # noqa: F401 - fixture
from prova_moduli2_vendite import tabelle_delle_vendite  # noqa: F401 - prepara il database

pytestmark = pytest.mark.area("g7_ruoli_a_vendita_reale")

prova_g5_smartcard_con_la_scritta_della_vendita = solo(
    prova_g5_voci.prova_g5_smartcard_con_la_scritta_della_vendita, "ruolo, sku", [("collaboratore", "social1"), ("admin", "social5")])
