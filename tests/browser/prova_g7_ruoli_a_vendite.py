"""Piani SmartCard di studio, collaboratore, azienda e amministratore. PayPal e' finto e locale, come in prova_moduli2_vendite."""
from __future__ import annotations

import prova_g4_vendite_assistenza
import prova_moduli2_vendite as originali
import pytest
from area_g7_ruoli_a import ALTRI, con, nav, ruoli, solo  # noqa: F401 - fixture comprese
from finto_paypal import chromium, paypal  # noqa: F401 - fixture
from prova_moduli2_vendite import tabelle_delle_vendite  # noqa: F401 - prepara il database

pytestmark = pytest.mark.area("g7_ruoli_a_vendite")
chi = ruoli(*ALTRI)


def cliente(nav, db, ruolo="", **altro):  # noqa: F811
    """Il cliente della prova originale, con il ruolo di chi entra."""
    return originali.cliente(nav, db, ruolo or nav.ruolo, **altro)


prova_m2_vendite_piani_per_numero_di_biglietti = con(originali.prova_m2_vendite_piani_per_numero_di_biglietti, cliente=cliente)
prova_m2_vendite_indietro_e_ricomincia = con(originali.prova_m2_vendite_indietro_e_ricomincia, cliente=cliente)
prova_m2_vendite_esito_incerto = con(originali.prova_m2_vendite_esito_incerto, cliente=cliente)
# Qui il ruolo e' gia' un parametro della prova: ``chi`` e' lo stesso.
prova_m2_vendite_dati_di_fatturazione = solo(originali.prova_m2_vendite_dati_di_fatturazione, "ruolo, chi", [
    (r, r) for r in ("collaboratore", "business", "admin")], ids=["collaboratore", "business", "admin"])
prova_m2_vendite_acquisto = solo(originali.prova_m2_vendite_acquisto, "ruolo, sku, chi", [
    ("collaboratore", "social5", "collaboratore"), ("business", "social10", "business"), ("admin", "social1", "admin")],
    ids=["collaboratore", "business", "admin"])
prova_g4_assistenza_con_pagamento_in_verifica = solo(
    prova_g4_vendite_assistenza.prova_g4_assistenza_con_pagamento_in_verifica, "ruolo, chi", [("business", "business")], ids=["business"])
