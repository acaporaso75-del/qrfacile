"""Prova gratuita e simulazione dei piani per ogni ruolo.

Il riconoscimento dell'ambiente e' sostituito, vedi avvio_comuni2/sitecustomize.py: non si prova quel controllo.
"""
from __future__ import annotations

import re

import pytest
from ambiente import BASE
from passi_admin_studio import due_clic, entra, scade_la_sessione
from passi_comuni2 import RUOLI, migrazioni_di_staging, persona
from playwright.sync_api import expect

pytestmark = pytest.mark.area("comuni2_piani")
PAGINA, GRATIS, SIMULA = "/app/piani", "Avvia 90 giorni gratis", "Conferma simulazione · 0 €"


@pytest.fixture(scope="session", autouse=True)
def tabelle(dsn):
    migrazioni_di_staging(dsn, "module_plans_trial")


@pytest.fixture(params=RUOLI)
def account(request, db):
    return persona(db, request.param)


def piani(db, account):
    righe = db.execute("SELECT * FROM module_passes WHERE owner_id=%s ORDER BY id", (account["id"],)).fetchall()
    return [(r["sku"], r["source"], r["amount_cents"], (r["ends_at"] - r["starts_at"]).days) for r in righe]


def prova_prova_gratuita(nav, db, account):
    page, ruolo = nav.page, account["ruolo"]
    entra(nav, account)
    page.goto(PAGINA)
    vecchia = page.context.new_page()
    vecchia.goto(PAGINA)
    with nav.controllo(PAGINA, GRATIS, "due clic: una sola prova di 90 giorni e il pulsante sparisce, anche con Indietro", ruolo):
        due_clic(page, page.get_by_role("button", name=GRATIS, exact=True))
        expect(page.get_by_text(re.compile("Prova attiva fino al .* 0/100 QR"))).to_be_visible()
        expect(page.get_by_role("button", name=GRATIS)).to_have_count(0)
        assert piani(db, account) == [("trial", "trial", 0, 90)]
        page.goto("/app/start")
        page.go_back()
        expect(page.get_by_text(re.compile("Prova attiva fino al"))).to_be_visible()
        expect(page.get_by_role("button", name=GRATIS)).to_have_count(0)
    with nav.controllo(PAGINA, GRATIS, "da una scheda vecchia la prova non riparte", ruolo):
        vecchia.get_by_role("button", name=GRATIS, exact=True).click()
        expect(vecchia.get_by_text(re.compile("Prova attiva fino al"))).to_be_visible()
        assert piani(db, account) == [("trial", "trial", 0, 90)]


def prova_simulazione_a_zero_euro(nav, db, account):
    page, ruolo = nav.page, account["ruolo"]
    entra(nav, account)
    page.goto(f"{PAGINA}?sku=business")
    with nav.controllo(PAGINA, SIMULA, "due clic: un solo piano simulato, nell'elenco, senza ordini", ruolo):
        due_clic(page, page.get_by_role("button", name=SIMULA, exact=True))
        expect(page).to_have_url(BASE + PAGINA)
        expect(page.get_by_text(re.compile("^Business · 9,90 € · "))).to_have_count(1)
        piano, = piani(db, account)
        assert piano[:3] == ("business", "simulation", 990) and 27 <= piano[3] <= 31
        assert db.execute("SELECT count(*) AS n FROM orders WHERE user_id=%s", (account["id"],)).fetchone()["n"] == 0


@pytest.mark.parametrize("pulsante, via", [(GRATIS, PAGINA), (SIMULA, f"{PAGINA}?sku=link")])
def prova_sessione_scaduta(nav, db, account, pulsante, via):
    page = nav.page
    entra(nav, account)
    page.goto(via)
    scade_la_sessione(db, account)
    with nav.controllo(PAGINA, pulsante, "a sessione scaduta torna all'accesso e non attiva nulla", account["ruolo"]):
        page.get_by_role("button", name=pulsante, exact=True).click()
        expect(page).to_have_url(re.compile("/login"))
        assert piani(db, account) == []


def prova_piano_inesistente(nav, db):
    page, studio = nav.page, persona(db, "studio")
    nav.ammetti("404")
    entra(nav, studio)
    with nav.controllo(PAGINA, "piano inesistente", "pagina non trovata, nessun piano", "studio"):
        assert page.goto(f"{PAGINA}?sku=inventato").status == 404
        expect(page.get_by_role("button", name=SIMULA)).to_have_count(0)
        assert piani(db, studio) == []
