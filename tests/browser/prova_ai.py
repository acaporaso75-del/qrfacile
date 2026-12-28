"""Area AI: per ora solo la pagina informativa. Le pagine /ai-demo e /app/ai restano spente con APP_ENV=test."""
from __future__ import annotations

import pytest
from ambiente import BASE
from playwright.sync_api import expect

pytestmark = pytest.mark.area("ai")


@pytest.mark.parametrize("nome,arrivo,titolo", [("Note legali", "/legal", "Note legali"), ("Privacy", "/privacy", "Privacy Policy")])
def prova_collegamenti_dell_informativa(nav, nome, arrivo, titolo):
    page = nav.page
    page.goto("/ai-policy")
    expect(page.get_by_role("heading", level=1)).to_have_text("Trasparenza e utilizzo dell’intelligenza artificiale")
    with nav.controllo("/ai-policy", nome, "si apre la pagina giusta", "visitatore"):
        page.locator("a.btn", has_text=nome).first.click()
        expect(page).to_have_url(BASE + arrivo)
        expect(page.locator("h1.legalTitle")).to_have_text(titolo)
