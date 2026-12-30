"""Note legali, supporto, accesso, registrazione, recupero e uscita: i collegamenti premuti da chi e' gia' entrato."""
from __future__ import annotations

import prova_g4_tastiera
import prova_sito_legali
import pytest
from area_g5_ruoli_sito import arrivi_da_collegato, chi, controllo_da_collegato, copia, nav, solo  # noqa: F401 - fixture comprese

pytestmark = pytest.mark.area("g5_ruoli_sito_legali")

controlla = controllo_da_collegato(prova_sito_legali.controlla_contenuto)

# /login non c'e': chi e' gia' entrato non vede piu' il modulo, vedi prova_g6_sito_accesso.py.
prova_collegamenti = copia(
    solo(prova_sito_legali.prova_collegamenti, pagina=(
        "/legal", "/trust", "/support", "/forgot-password", "/register-winery", "/register-studio")),
    VOCI={pagina: arrivi_da_collegato(voci, pagina) for pagina, voci in prova_sito_legali.VOCI.items()},
    controlla_contenuto=controlla)
prova_email_gia_registrata = copia(
    solo(prova_sito_legali.prova_email_gia_registrata, pagina=("/register-winery", "/register-studio"), prossima=("",)),
    arrivo_da=lambda arrivo: arrivi_da_collegato({"": arrivo})[""], controlla_contenuto=controlla)
prova_recupero_password_collegamenti = copia(
    prova_sito_legali.prova_recupero_password_collegamenti,
    arrivo_da=lambda arrivo: arrivi_da_collegato({"": arrivo})[""], controlla_contenuto=controlla)
prova_testata = solo(prova_g4_tastiera.prova_testata, pagina=("/logout",))
