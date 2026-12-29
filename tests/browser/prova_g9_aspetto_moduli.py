"""Menu', Quiz, Eventi e Magazzino, mai fotografati: elenco, scheda da compilare aperta, anteprima, pubblicazione e pagina del QR."""
from __future__ import annotations

import pytest
from aiuti_etichette import Errori
from area_g9_aspetto_scatti import foto
from prova_moduli_comuni import MODULI, entra, moduli_accesi, nuova_bozza, pubblica  # noqa: F401 - fixture automatica
from strumenti_moduli import riga

pytestmark = pytest.mark.area("g9_aspetto_moduli")
RUOLO = "cantina"


@pytest.mark.parametrize("modulo", MODULI)
def prova_g9_modulo_dalla_bozza_al_qr(nav, db, cantina, modulo):
    page = nav.page
    entra(nav, cantina)
    with Errori() as errori:
        foto(nav, errori, RUOLO, f"{modulo}-vuoto", f"/app/{modulo}")
        foto(nav, errori, RUOLO, f"{modulo}-nuovo", f"/app/{modulo}/new", aperti=True)
        numero = nuova_bozza(page, modulo, "Proposte della casa per la primavera")
        if modulo == "events":  # senza le conferme la pagina degli inviti non si apre
            page.get_by_label("Abilita conferme su invito e preferenze anonime").check()
            page.get_by_role("button", name="Salva la bozza", exact=True).click()
            page.get_by_text("Bozza salvata.").wait_for()
        foto(nav, errori, RUOLO, f"{modulo}-salvato")
        foto(nav, errori, RUOLO, f"{modulo}-anteprima", f"/app/{modulo}/{numero}/preview")
        pubblica(page, modulo, numero)
        foto(nav, errori, RUOLO, f"{modulo}-pubblicato", f"/app/{modulo}/{numero}")
        foto(nav, errori, RUOLO, f"{modulo}-elenco", f"/app/{modulo}")
        foto(nav, errori, "visitatore" if modulo != "warehouse" else RUOLO, f"{modulo}-pagina", f"{MODULI[modulo]['prefisso']}{riga(db, numero)['slug']}", aperti=True)
        altre = {"events": "invites", "warehouse": "stock"}
        if modulo in altre:
            foto(nav, errori, RUOLO, f"{modulo}-{altre[modulo]}", f"/app/{modulo}/{numero}/{altre[modulo]}", aperti=True)
