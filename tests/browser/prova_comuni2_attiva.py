"""«Avvia 90 giorni gratis e continua» dalla scelta della grafica AI, per ogni ruolo.

Il pulsante esiste solo in produzione: qui il riconoscimento dell'ambiente e' sostituito, vedi avvio_comuni2.
"""
from __future__ import annotations

import re

import pytest
from ambiente import BASE
from grafica_comuni2 import scegli_grafica, tabelle_della_grafica
from passi_admin_studio import due_clic, entra, scade_la_sessione
from passi_comuni2 import RUOLI, persona
from playwright.sync_api import expect

pytestmark = pytest.mark.area("comuni2_attiva")
CONTINUA = "Avvia 90 giorni gratis e continua"


@pytest.fixture(scope="session", autouse=True)
def tabelle(dsn):
    tabelle_della_grafica(dsn)


@pytest.fixture(params=RUOLI)
def account(request, db):
    return persona(db, request.param)


def piani(db, account):
    return [r["sku"] for r in db.execute("SELECT sku FROM module_passes WHERE owner_id=%s", (account["id"],))]


def prova_avvia_e_continua(nav, db, account):
    page, ruolo = nav.page, account["ruolo"]
    scegli_grafica(db, account, "link")
    entra(nav, account)
    page.goto("/app/ai/link/prova")
    vecchia = page.context.new_page()
    vecchia.goto("/app/ai/link/prova")
    with nav.controllo("/app/ai/link/prova", CONTINUA, "due clic: una sola prova e si torna alla grafica scelta", ruolo):
        due_clic(page, page.get_by_role("button", name=CONTINUA, exact=True))
        expect(page).to_have_url(f"{BASE}/app/ai/link/prova#grafica")
        expect(page.locator("#grafica")).to_be_in_viewport()
        expect(page.get_by_role("button", name=CONTINUA)).to_have_count(0)
        expect(page.locator("#grafica")).to_contain_text(f"Ditta {account['codice']}")
        assert piani(db, account) == ["trial"]
    with nav.controllo("/app/ai/link/prova", CONTINUA, "da una scheda vecchia la prova non riparte", ruolo):
        vecchia.get_by_role("button", name=CONTINUA, exact=True).click()
        expect(vecchia.get_by_role("button", name=CONTINUA)).to_have_count(0)
        assert piani(db, account) == ["trial"]


def prova_sessione_scaduta(nav, db, account):
    page = nav.page
    scegli_grafica(db, account, "link")
    entra(nav, account)
    page.goto("/app/ai/link/prova")
    scade_la_sessione(db, account)
    with nav.controllo("/app/ai/link/prova", CONTINUA, "a sessione scaduta torna all'accesso e non attiva nulla", account["ruolo"]):
        page.get_by_role("button", name=CONTINUA, exact=True).click()
        expect(page).to_have_url(re.compile("/login"))
        assert piani(db, account) == []


def prova_prova_terminata(nav, db):
    page, studio = nav.page, persona(db, "studio")
    scegli_grafica(db, studio, "link")
    db.execute("""INSERT INTO module_passes (owner_id, sku, source, request_key, amount_cents, starts_at, ends_at)
                  VALUES (%s,'trial','trial','vecchia',0,now()-interval '91 days',now()-interval '1 day')""", (studio["id"],))
    entra(nav, studio)
    with nav.controllo("/app/ai/link/prova", "Consulta i piani", "a prova finita non la offre di nuovo e porta ai piani", "studio"):
        page.goto("/app/ai/link/prova")
        expect(page.get_by_role("button", name=CONTINUA)).to_have_count(0)
        page.get_by_role("link", name="Consulta i piani").click()
        expect(page).to_have_url(f"{BASE}/app/piani")
        expect(page.get_by_text(re.compile("Prova terminata il"))).to_be_visible()
