"""La stessa prova di g6_ruoli_ai_moduli su mini pagine, biglietti e campagne, per ogni ruolo."""
from __future__ import annotations

import prova_g6_ruoli_ai_moduli
import pytest
from area_g5_ruoli_app import solo
from area_g6_ruoli_ai import pronto  # noqa: F401 - fixture automatica
from prova_g6_ruoli_ai_moduli import RUOLI
from prova_marketing import app_con_indirizzo_https  # noqa: F401 - fixture automatica: Marketing vuole un indirizzo https

pytestmark = pytest.mark.area("g6_ruoli_ai_pagine")

prova_grafica_del_modulo = solo(prova_g6_ruoli_ai_moduli.prova_grafica_del_modulo, "ruolo, modulo", [
    (ruolo, modulo) for ruolo in RUOLI for modulo in ("link", "vcard", "marketing")])
