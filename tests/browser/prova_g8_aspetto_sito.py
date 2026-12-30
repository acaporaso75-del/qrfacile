"""Aspetto delle pagine viste da un visitatore: schermate intere a 390 e 1280 px e fatti misurabili."""
from __future__ import annotations

import pytest
from aiuti_etichette import Errori, entra, prepara  # noqa: F401 - prepara e' una fixture
from area_g8_aspetto_scatti import scatta
from playwright.sync_api import expect

pytestmark = pytest.mark.area("g8_aspetto_sito")
PAGINE = {
    "home": "/", "prezzi": "/pricing", "login": "/login", "login-sessione-scaduta": "/login?expired=1",
    "password-dimenticata": "/forgot-password", "registra-cantina": "/register-winery", "registra-studio": "/register-studio",
    "registra-azienda": "/register-business", "wine": "/wine", "link": "/link", "guide": "/guide", "supporto": "/support",
    "demo-etichetta": "/demo/public-label",
}


def prova_g8_pagine_del_sito(nav):
    with Errori() as errori:
        for nome, indirizzo in PAGINE.items():
            scatta(nav, errori, "visitatore", nome, indirizzo)
            avviso = nav.page.get_by_text("La sessione è scaduta. Accedi di nuovo.", exact=True)
            expect(avviso).to_be_visible() if nome == "login-sessione-scaduta" else expect(avviso).to_have_count(0)


def prova_g8_messaggi_di_errore(nav):
    nav.ammetti("404 (Not Found)")
    page = nav.page
    with Errori() as errori:
        scatta(nav, errori, "visitatore", "404", "/app/pagina-inventata/x", stato=404)
        scatta(nav, errori, "visitatore", "404-qr", "/e/NONESISTE", stato=404)
        page.goto("/login")
        page.get_by_label("Email", exact=True).fill("nessuno@example.test")
        page.get_by_label("Password", exact=True).fill("sbagliata-di-prova")
        nav.ammetti("/login")
        page.get_by_role("button", name="Entra", exact=True).click()
        page.wait_for_load_state()
        scatta(nav, errori, "visitatore", "login-sbagliato")


def prova_g8_pagina_del_qr(nav, prepara):  # noqa: F811
    dati = prepara("pubblicato")
    with Errori() as errori:
        scatta(nav, errori, "visitatore", "qr-pubblico", f"/e/{dati['slug']}")
        scatta(nav, errori, "visitatore", "qr-pubblico-inglese", f"/e/{dati['slug']}?lang=en")


def prova_g8_gia_collegato(nav, cantina):
    entra(nav, cantina)
    with Errori() as errori:
        for nome in ("home", "prezzi", "login"):
            scatta(nav, errori, "cantina", f"{nome}-gia-collegato", PAGINE[nome])
