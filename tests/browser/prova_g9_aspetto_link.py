"""QR Link dopo l'accettazione delle condizioni: elenco, nuovo, editor aperto, statistiche, pagina aperta dal QR, account azienda."""
from __future__ import annotations

import pytest
from aiuti_etichette import Errori
from ambiente import SITO_FINTO
from area_g9_aspetto_scatti import foto
from prova_link import azienda, crea_qr, entra_nel_modulo, modulo_link, pubblica_link, qr, salva_destinazione  # noqa: F401 - fixture comprese
from prova_link_pagine import nuovo

pytestmark = pytest.mark.area("g9_aspetto_link")
RUOLO = "business"


def prova_g9_link_dal_primo_qr_alle_statistiche(nav, db, azienda):  # noqa: F811
    page = nav.page
    entra_nel_modulo(nav, azienda)
    nav.ammetti("status of 4")
    with Errori() as errori:
        foto(nav, errori, RUOLO, "link-vuoto", "/app/link")
        foto(nav, errori, RUOLO, "link-nuovo", "/app/link/new")
        numero = crea_qr(page, f"{SITO_FINTO}/estate")
        foto(nav, errori, RUOLO, "link-bozza", f"/app/link/{numero}")
        slug = qr(db, numero)["slug"]
        foto(nav, errori, "visitatore", "link-non-attivo", f"/d/{slug}", stato=404)
        page.goto(f"/app/link/{numero}")
        salva_destinazione(page, "javascript:alert(1)")
        page.get_by_role("alert").wait_for()
        foto(nav, errori, RUOLO, "link-errore")
        page.goto(f"/app/link/{numero}")
        pubblica_link(page)
        page.locator("#stats-detailed").check()
        page.get_by_role("button", name="Salva scelta statistiche").click()
        page.get_by_text("Scelta statistiche salvata").wait_for()
        nav.nuovo_contesto().new_page().goto(f"/d/{slug}")
        foto(nav, errori, RUOLO, "link-online", f"/app/link/{numero}", aperti=True)


def prova_g9_link_pagina_propria(nav, db, azienda):  # noqa: F811
    page = nav.page
    entra_nel_modulo(nav, azienda)
    with Errori() as errori:
        numero = nuovo(page, "minipage")
        foto(nav, errori, RUOLO, "minipagina-editor", aperti=True)
        page.goto(f"/app/link/{numero}")
        page.locator("#mp-title").fill("Bar Centrale")
        page.locator("#mp-text").fill("Aperti tutti i giorni, anche la domenica mattina")
        page.get_by_role("button", name="Usa Mini-pagina e salva").click()
        pubblica_link(page)
        foto(nav, errori, "visitatore", "minipagina-pubblica", f"/d/{qr(db, numero)['slug']}")
        foto(nav, errori, "visitatore", "minipagina-segnala", f"/segnala/{qr(db, numero)['slug']}")
        foto(nav, errori, RUOLO, "link-elenco", "/app/link")


def prova_g9_account_azienda(nav, azienda):  # noqa: F811
    entra_nel_modulo(nav, azienda)
    with Errori() as errori:
        for nome, indirizzo in {"menu": "/app/start", "attiva-wine": "/app/modules/wine/activate", "crediti": "/app/billing",
                                "dati-fatturazione": "/app/billing-profile"}.items():
            foto(nav, errori, RUOLO, nome, indirizzo, aperti=True)
