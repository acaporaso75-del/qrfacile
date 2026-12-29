"""Il pacchetto QR Link con la scritta della vendita reale, pagato dal collaboratore su un PayPal finto e locale."""
from __future__ import annotations

import prova_g5_voci
import pytest
from area_g5_ruoli_app import solo
from finto_paypal import chromium, paypal  # noqa: F401 - fixture
from prova_g5_voci import tabelle_delle_vendite, vendite_link  # noqa: F401 - fixture automatiche

pytestmark = pytest.mark.area("g7_ruoli_c_ordine")

prova_g5_ordine_con_obbligo_di_pagare = solo(prova_g5_voci.prova_g5_ordine_con_obbligo_di_pagare, "ruolo", ["collaboratore"])
