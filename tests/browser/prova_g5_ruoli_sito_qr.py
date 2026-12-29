"""Pagine aperte dai QR (evento, inviti, quiz, segnalazione, biglietto) usate da chi e' gia' entrato con un altro account."""
from __future__ import annotations

import pytest
from area_g5_ruoli_sito import chi, nav  # noqa: F401 - fixture comprese
from prova_admin import admin, prova_segnalazione_e_sospensione  # noqa: F401
from prova_biglietti_pubblici import prova_condividi_contatto  # noqa: F401
from prova_g4_comuni import prova_evento  # noqa: F401
from prova_link import azienda, modulo_link  # noqa: F401
from prova_link_pagine import prova_wifi_e_scansione  # noqa: F401
from prova_moduli_dettagli import (evento_con_inviti, moduli_accesi, prova_inviti_e_conferme,  # noqa: F401
                                   prova_quiz_dalla_scheda_alla_risposta)

pytestmark = pytest.mark.area("g5_ruoli_sito_qr")
