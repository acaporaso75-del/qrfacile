"""Aspetto delle pagine dell'amministratore, vuote e con dati inventati: schermate a 390 e 1280 px."""
from __future__ import annotations

import pytest
from aiuti_etichette import Errori, entra, prepara  # noqa: F401 - prepara e' una fixture
from area_g8_aspetto_scatti import scatta
from passi_comuni2 import persona, tabella_commissioni
from prova_amministrazione import ordine, richiesta_studio, sblocco, segnalazione  # noqa: F401 - sono fixture

pytestmark = pytest.mark.area("g8_aspetto_admin")
PAGINE = {
    "home": "/admin", "crediti": "/admin/credits", "moduli": "/admin/modules", "sblocchi": "/admin/override-requests",
    "segnalazioni": "/admin/abuse-reports", "qr-storici": "/admin/legacy", "fatture": "/admin/invoices", "paypal": "/admin/paypal-webhooks",
    "pagamenti-studi": "/admin/payouts", "sistema": "/admin/system", "menu": "/app/start", "cruscotto-senza-cantina": "/app/dashboard",
}


@pytest.fixture(scope="session", autouse=True)
def commissioni(dsn):
    tabella_commissioni(dsn)


def prova_g8_pagine_dell_admin(nav, db, cantina, ordine, richiesta_studio, sblocco, segnalazione):  # noqa: F811
    ordine()
    entra(nav, persona(db, "admin"))
    with Errori() as errori:
        for nome, indirizzo in {**PAGINE, "cliente": f"/admin/customer/{cantina['cantina_id']}"}.items():
            scatta(nav, errori, "admin", nome, indirizzo)


def prova_g8_admin_nella_cantina(nav, db, cantina, prepara):  # noqa: F811
    dati, account = prepara("pubblicato"), persona(db, "admin")
    db.execute("UPDATE users SET admin_active_winery_id=%s WHERE id=%s", (cantina["cantina_id"], account["id"]))
    entra(nav, account)
    with Errori() as errori:
        for nome, indirizzo in {"cruscotto": "/app/dashboard", "scheda": f"/app/wine/{dati['w']}"}.items():
            scatta(nav, errori, "admin", nome, indirizzo)
