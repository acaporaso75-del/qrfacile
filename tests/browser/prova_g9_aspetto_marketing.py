"""Marketing, grafiche AI e piani, mai fotografati. L'AI e' finta: tre stili fissi, nessuna chiamata."""
from __future__ import annotations

import pytest
from aiuti_etichette import Errori
from area_g9_aspetto_scatti import foto
from grafica_comuni2 import scegli_grafica, tabelle_della_grafica
from prova_marketing import COMPLETI, app_con_indirizzo_https, campagna_pubblicata, entra  # noqa: F401 - fixture: vuole un indirizzo https
from strumenti_moduli import accendi, compila

pytestmark = pytest.mark.area("g9_aspetto_marketing")
RUOLO = "cantina"
ESEMPI = ("wine", "link", "marketing", "vcard", "menu", "events", "quiz", "warehouse")


@pytest.fixture(scope="session", autouse=True)
def pronto(dsn):
    tabelle_della_grafica(dsn)
    accendi(dsn, "link", "menu", "events", "quiz", "warehouse")


def prova_g9_marketing(nav, db, cantina):
    page = nav.page
    entra(nav, cantina)
    nav.ammetti("status of 4")
    with Errori() as errori:
        foto(nav, errori, RUOLO, "marketing-vuoto", "/app/marketing")
        foto(nav, errori, RUOLO, "marketing-nuova", "/app/marketing/new", aperti=True)
        slug = campagna_pubblicata(nav, db, cantina, COMPLETI)["slug"]
        foto(nav, errori, RUOLO, "marketing-pubblicata", aperti=True)
        db.execute("INSERT INTO marketing_days (campaign, day, openings) VALUES (%s, current_date, 7) ON CONFLICT DO NOTHING", (slug,))
        foto(nav, errori, RUOLO, "marketing-statistiche", f"/app/marketing/{slug}/stats", aperti=True)
        foto(nav, errori, RUOLO, "marketing-elenco", "/app/marketing")
        foto(nav, errori, "visitatore", "marketing-pagina", f"/m/{slug}")
        page.goto("/app/marketing/new")
        page.locator('[name="brand"]').fill("Bar")
        page.locator('[name="title"]').fill("Prova")
        page.locator('[name="cta"]').fill("Vai")
        page.get_by_role("button", name="Pubblica", exact=True).click()
        page.get_by_role("alert").wait_for()
        foto(nav, errori, RUOLO, "marketing-errore")


def prova_g9_grafica_ai(nav, db, cantina):
    page = nav.page
    entra(nav, cantina)
    with Errori() as errori:
        foto(nav, errori, RUOLO, "ai-vuota", "/app/ai/link", aperti=True)
        scegli_grafica(db, cantina, "link")
        foto(nav, errori, RUOLO, "ai-tre-proposte", "/app/ai/link", aperti=True)
        foto(nav, errori, RUOLO, "ai-personalizza", "/app/ai/link/prova?choice=1", aperti=True)
        compila(page, {"label": "Vedi il catalogo", "target": "https://sito.example.test/catalogo"})
        page.get_by_role("button", name="Salva e prova la pagina →", exact=True).click()
        page.get_by_role("heading", name="3 di 4 · Prova la pagina").wait_for()
        foto(nav, errori, RUOLO, "ai-prova", "/app/ai/link/prova", aperti=True)
        page.get_by_role("button", name="Genera il QR di prova · 0 €", exact=True).click()
        page.get_by_role("heading", name="4 di 4 · QR pronto").wait_for()
        foto(nav, errori, RUOLO, "ai-qr")
        slug = db.execute("SELECT slug FROM ai_studio_trials WHERE owner_id=%s", (cantina["id"],)).fetchone()["slug"]
        foto(nav, errori, "visitatore", "ai-pagina", f"/prova-ai/link/{slug}")
        scegli_grafica(db, cantina, "wine")
        foto(nav, errori, RUOLO, "ai-wine", "/app/ai/wine/prova")
        foto(nav, errori, RUOLO, "piani", "/app/piani", aperti=True)
        foto(nav, errori, RUOLO, "menu-tutto-acceso", "/app/start", aperti=True)


def prova_g9_esempi_ai(nav):
    with Errori() as errori:
        for modulo in ESEMPI:
            foto(nav, errori, "visitatore", f"ai-esempi-{modulo}", f"/ai-demo/{modulo}", aperti=True)
