"""Home, QR Link e prezzi con i moduli accesi, premuti da chi e' gia' entrato."""
from __future__ import annotations

import re

import prova_sito_accesi
import pytest
from area_g7_prezzi_testi import A_PREVENTIVO, ARRIVO_PREVENTIVO, ASSISTENZA, PREVENTIVO
from area_g5_ruoli_sito import arrivi_da_collegato, chi, controllo_da_collegato, copia, nav  # noqa: F401 - fixture comprese
from prova_sito_accesi import moduli_accesi  # noqa: F401 - fixture

pytestmark = pytest.mark.area("g5_ruoli_sito_accesi")

PREZZI, SERVIZIO = "/pricing", "/support?subject="
# Gli inviti a registrarsi, in testata e nelle schede, li vede solo chi non e' entrato.
A_REGISTRARSI = ("Inizia gratis", "Registrati come Cantina", "Registrati come Studio Grafico")
CONDIZIONI = ("condizioni di acquisto", "richiedi preventivo")  # accanto al pagamento: le vede solo chi puo' pagare


def voci_dei_prezzi(ruolo):
    """Chi non puo' comprare i pacchetti vino trova un altro collegamento in ogni scheda, al posto del pagamento."""
    voci = {"La tua area" if nome == "Accedi" else nome: arrivo for nome, arrivo in prova_sito_accesi.VOCI[PREZZI].items()
            if nome not in A_REGISTRARSI}
    if ruolo != "cantina":
        voci = {nome: arrivo for nome, arrivo in voci.items() if nome not in CONDIZIONI}
        voci |= {PREVENTIVO: ARRIVO_PREVENTIVO} if ruolo in A_PREVENTIVO else {ASSISTENZA: SERVIZIO}
    return arrivi_da_collegato(voci, PREZZI)


def indirizzo(pagina, arrivo):
    """Ogni scheda porta il codice del proprio pacchetto: quale scheda porta quale codice lo controlla g7_prezzi."""
    atteso = prova_sito_accesi.assoluto(pagina, arrivo)
    return re.compile(re.escape(atteso) + "(start|pro|plus)$") if arrivo == SERVIZIO else atteso


@pytest.mark.parametrize("pagina", prova_sito_accesi.VOCI)
def prova_collegamenti(nav, chi, pagina):  # noqa: F811
    voci = voci_dei_prezzi(chi) if pagina == PREZZI else arrivi_da_collegato(prova_sito_accesi.VOCI[pagina], pagina)
    copia(prova_sito_accesi.prova_collegamenti, VOCI={pagina: voci}, assoluto=indirizzo,
          controlla=controllo_da_collegato(prova_sito_accesi.controlla))(nav, pagina)
