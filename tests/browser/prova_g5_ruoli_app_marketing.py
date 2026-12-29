"""Contatti, social e codice del buono nell'anteprima di una campagna, per studio, collaboratore e amministratore."""
from __future__ import annotations

import prova_moduli2_marketing
import pytest
from area_g5_ruoli_app import solo
from prova_marketing import app_con_indirizzo_https  # noqa: F401 - prepara l'app

pytestmark = pytest.mark.area("g5_ruoli_app_marketing")

prova_m2_contatti_in_anteprima = solo(prova_moduli2_marketing.prova_m2_contatti_in_anteprima, "ruolo", ["studio", "collaboratore", "admin"])
