"""Grafiche AI: ritorno al modulo da ognuno degli otto e ripresa di ognuna delle tre proposte, per ogni ruolo.

Le bozze scelte sono scritte nel database: nessun modello AI viene chiamato.
"""
from __future__ import annotations

import pytest
from ambiente import BASE
from area_g4_ai import NOMI
from grafica_comuni2 import proposte, scegli_grafica, tabelle_della_grafica
from passi_admin_studio import entra
from passi_comuni2 import RUOLI, persona
from playwright.sync_api import expect
from strumenti_moduli import accendi

pytestmark = pytest.mark.area("g7_ruoli_a_ai")


@pytest.fixture(scope="session", autouse=True)
def pronto(dsn):
    tabelle_della_grafica(dsn)
    accendi(dsn, "link", "menu", "events", "quiz", "warehouse")


@pytest.mark.parametrize("ruolo", RUOLI)
def prova_g7_ritorno_al_modulo(nav, db, ruolo):
    page, account = nav.page, persona(db, ruolo)
    entra(nav, account)
    for modulo, nome in NOMI.items():
        scegli_grafica(db, account, modulo)
        page.goto(f"/app/ai/{modulo}/prova")
        expect(page.locator(".phone")).to_contain_text(f"Ditta {account['codice']}")
        with nav.controllo(f"/app/ai/{modulo}/prova", f"← {nome}", "si torna alla bozza di quel modulo", ruolo):
            page.get_by_role("link", name=f"← {nome}", exact=True).click()
            expect(page).to_have_url(f"{BASE}/app/ai/{modulo}")
            expect(page.get_by_role("heading", name="Scegli la grafica", exact=True)).to_be_visible()


@pytest.mark.parametrize("ruolo", RUOLI)
def prova_g7_continua_con_ogni_proposta(nav, db, ruolo):
    page, account = nav.page, persona(db, ruolo)
    entra(nav, account)
    numero = scegli_grafica(db, account, "link")
    for scelta, proposta in enumerate(proposte()):
        db.execute("UPDATE ai_studio_designs SET selected=%s WHERE id=%s", (scelta, numero))
        page.goto("/app/ai/link")
        elemento = f"Continua con {proposta} →"
        with nav.controllo("/app/ai/link", elemento, f"si riprende la proposta {scelta + 1}", ruolo):
            page.get_by_role("link", name=elemento, exact=True).click()
            expect(page).to_have_url(f"{BASE}/app/ai/link/prova")
            expect(page.get_by_role("link", name="Modifica la pagina", exact=True)).to_have_attribute(
                "href", f"/app/ai/link/prova?choice={scelta}")
