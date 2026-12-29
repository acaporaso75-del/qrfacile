"""Note legali, supporto, accesso, registrazione, recupero e uscita: i collegamenti premuti da chi e' gia' entrato."""
from __future__ import annotations

import prova_g4_tastiera
import prova_sito_legali
import pytest
from area_g5_ruoli_sito import chi, nav, solo  # noqa: F401 - fixture comprese
from prova_sito_legali import prova_recupero_password_collegamenti  # noqa: F401

pytestmark = pytest.mark.area("g5_ruoli_sito_legali")

prova_collegamenti = solo(prova_sito_legali.prova_collegamenti, pagina=(
    "/legal", "/trust", "/support", "/login", "/forgot-password", "/register-winery", "/register-studio"))
prova_email_gia_registrata = solo(prova_sito_legali.prova_email_gia_registrata, pagina=("/register-winery",), prossima=("",))
prova_testata = solo(prova_g4_tastiera.prova_testata, pagina=("/logout",))
