"""Aspetto di inviti, Area Studio, biglietti ed errore 403 per chi lavora con la cantina: schermate a 390 e 1280 px."""
from __future__ import annotations

import pytest
from aiuti_etichette import Errori, entra, prepara  # noqa: F401 - prepara e' una fixture
from area_g8_aspetto_scatti import scatta
from biglietti_comuni import crea_biglietto
from passi_comuni2 import da_lavoro, persona, tabella_commissioni
from prova_ruoli import invito_diretto

pytestmark = pytest.mark.area("g8_aspetto_ruoli")


@pytest.fixture(scope="session", autouse=True)
def commissioni(dsn):
    tabella_commissioni(dsn)


@pytest.mark.parametrize("ruolo", ["studio", "collaboratore"])
def prova_g8_chi_lavora_per_la_cantina(nav, db, cantina, prepara, ruolo):  # noqa: F811
    dati, account = prepara("pubblicato"), persona(db, ruolo)
    entra(nav, account)
    with Errori() as errori:
        for nome, indirizzo in {"area-vuota": "/studio", "cruscotto-vuoto": "/app/dashboard", "menu": "/app/start",
                                "nuovo-vino-senza-cantine": "/app/new-wine-master"}.items():
            scatta(nav, errori, ruolo, nome, indirizzo)
        da_lavoro(db, account, cantina, dati["l"])
        for nome, indirizzo in {
            "area": "/studio", "commissioni": "/studio/commissions", "profilo": "/studio/settings",
            "cantina": f"/studio/winery/{cantina['cantina_id']}", "cruscotto": "/app/dashboard", "scheda": f"/app/wine/{dati['w']}",
            "export": f"/app/wine/{dati['w']}/export", "inviti": "/app/invitations", "crediti": "/app/billing",
        }.items():
            scatta(nav, errori, ruolo, nome, indirizzo)
        nav.ammetti("403 (Forbidden)")
        scatta(nav, errori, ruolo, "403", "/admin", stato=403)


def prova_g8_inviti(nav, dsn, db, cantina, nuovo_studio):
    page, invitato, altro = nav.page, nuovo_studio(), persona(db, "studio")
    _numero, link = invito_diretto(dsn, cantina, invitato, {"can_view": True})
    with Errori() as errori:
        page.goto(link)
        scatta(nav, errori, "visitatore", "invito-da-accettare")
        entra(nav, altro)
        page.goto(link)
        scatta(nav, errori, "studio", "invito-account-sbagliato")
        entra(nav, invitato)
        page.goto(link)
        scatta(nav, errori, "studio", "invito-da-accettare")
        page.get_by_role("button", name="Accetta invito", exact=True).click()
        page.get_by_text("Invito accettato correttamente").wait_for()
        scatta(nav, errori, "studio", "invito-accettato")
        entra(nav, cantina)
        scatta(nav, errori, "cantina", "inviti", "/app/invitations")


def prova_g8_biglietti(nav, db, cantina):
    entra(nav, cantina)
    with Errori() as errori:
        scatta(nav, errori, "cantina", "biglietti-vuoto", "/app/business-cards")
        scatta(nav, errori, "cantina", "biglietto-nuovo", "/app/business-cards/new")
        slug = crea_biglietto(db, cantina)
        scatta(nav, errori, "cantina", "biglietti", "/app/business-cards")
        scatta(nav, errori, "cantina", "biglietto", f"/app/business-cards/{slug}")
        scatta(nav, errori, "visitatore", "biglietto-pubblico", f"/c/{slug}")
