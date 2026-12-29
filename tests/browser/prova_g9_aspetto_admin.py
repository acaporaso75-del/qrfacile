"""Pagine dell'amministratore mai fotografate: registro e revisione AI, Shield. Shield e' acceso solo in questo ambiente finto."""
from __future__ import annotations

import pytest
from aiuti_etichette import Errori, entra
from area_g9_aspetto_scatti import CAMPI, casella_accanto, foto
from prova_admin_shield import PAGINA, admin, incidente  # noqa: F401 - sono fixture
from prova_amministrazione import output_ai  # noqa: F401 - e' una fixture
from strumenti import vino

pytestmark = pytest.mark.area("g9_aspetto_admin")
RUOLO = "admin"
REGISTRO, REVISIONE = "/admin/compliance/ai-systems", "/admin/compliance/ai-review"


def prova_g9_registro_e_revisione_ai(nav, db, admin, output_ai):  # noqa: F811
    page = nav.page
    entra(nav, admin)
    with Errori() as errori:
        foto(nav, errori, RUOLO, "ai-revisione-prima", REVISIONE)
        output_ai()
        output_ai("prohibited")
        foto(nav, errori, RUOLO, "ai-revisione", REVISIONE)
        page.goto(REGISTRO)
        for campo, valore in {"system_key": f"prova_{admin['codice']}", "name": "Aiuto per gli ingredienti", "provider": "fornitore finto", "model": "modello-1",
                              "description": "Propone gli ingredienti", "intended_purpose": "Compilazione", "human_oversight_procedure": "Controlla una persona"}.items():
            page.locator(f'[name="{campo}"]').fill(valore)
        page.get_by_role("button", name="Salva nel registro").click()
        page.wait_for_load_state()
        foto(nav, errori, RUOLO, "ai-registro", REGISTRO)
        caselle = page.locator("input[type=checkbox]").all()
        assert len(caselle) == 7
        for casella in caselle:
            with errori.voce("casella del registro AI"):
                casella_accanto(casella)


def prova_g9_shield(nav, db, admin, incidente, vino_completo):  # noqa: F811
    page, riga = nav.page, vino(db, vino_completo)
    db.execute("UPDATE qr_items SET status='attiva' WHERE id=%s", (riga["qr_item_id"],))
    for gravita in ("P1", "P2", "P3"):
        incidente("INDIRIZZO_SOSPETTO", gravita)
    nav.ammetti("Blocked script execution in 'about:srcdoc'")
    nav.ammetti("status of 4")
    entra(nav, admin)
    with Errori() as errori:
        foto(nav, errori, RUOLO, "shield", PAGINA)
        foto(nav, errori, RUOLO, "shield-senza-risultati", f"{PAGINA}?q=nessuno")
        foto(nav, errori, RUOLO, "shield-conteggi", f"{PAGINA}?days=7&export=true")
        page.goto(PAGINA)
        for numero, modulo in enumerate(page.locator("main form:has(input:not([type=hidden]))").all()):
            with errori.voce(f"modulo {numero} di Shield"):
                misura = modulo.evaluate(CAMPI)
                assert misura == {"senza_titolo": [], "attaccati": 0}, misura
        page.locator("input[name=slug]").fill(riga["slug"])
        page.get_by_role("button", name="Esamina").click()
        page.get_by_role("heading", name="Verifica entrambe le lingue prima di approvare").wait_for()
        foto(nav, errori, RUOLO, "shield-etichetta")
        page.locator("input[name=otp]").fill("abcdef")
        page.get_by_role("button", name="Approva e fissa le due versioni per questo lotto").click()
        page.wait_for_load_state()
        foto(nav, errori, RUOLO, "shield-codice-sbagliato")
