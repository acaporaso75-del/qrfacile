"""Amministrazione: indirizzo di origine delle pagine storiche e segnalazione di un QR che non c'e' piu'."""
from __future__ import annotations

import pytest
from ambiente import BASE, SITO_FINTO
from passi_admin_studio import entra
from passi_comuni2 import persona
from playwright.sync_api import expect
from psycopg.types.json import Jsonb

pytestmark = pytest.mark.area("g4_admin_collegamenti")


@pytest.fixture
def admin(db):
    return persona(db, "admin")


def prova_apri_vecchio(nav, db, admin):
    page, slug = nav.page, f"storica-{admin['codice']}"
    db.execute("INSERT INTO legacy_pages (slug, title, content_html, source_url, active) VALUES (%s,%s,'<p>Scheda</p>',%s,TRUE)",
               (slug, f"Pagina {slug}", f"{SITO_FINTO}/{slug}"))
    entra(nav, admin)
    page.goto(f"/admin/legacy?q={slug}")
    with nav.controllo("/admin/legacy", "Apri vecchio", f"in un'altra scheda si apre {SITO_FINTO}/{slug}", "admin"):
        with page.expect_popup() as attesa:
            page.locator(".legacyRow", has_text=f"/{slug}/").get_by_role("link", name="Apri vecchio", exact=True).click()
        expect(attesa.value).to_have_url(f"{SITO_FINTO}/{slug}")
        expect(attesa.value.get_by_role("heading", level=1)).to_have_text(f"Listino /{slug}")
        expect(page).to_have_url(f"{BASE}/admin/legacy?q={slug}")


def prova_segnalazione_di_un_qr_cancellato(nav, db, admin):
    """Cancellato il QR, la segnalazione resta in elenco: si deve poter chiudere e non si puo' piu' sospendere nulla."""
    page, testo = nav.page, f"QR cancellato {admin['codice']}"
    numero = db.execute("INSERT INTO abuse_reports (qr_item_id, reason, details) VALUES (NULL,'other',%s) RETURNING id", (testo,)).fetchone()["id"]
    entra(nav, admin)
    page.goto("/admin/abuse-reports")
    scheda = page.locator("article", has_text=testo)
    expect(scheda).to_contain_text("QR non attivo")
    expect(scheda.get_by_role("button", name="Sospendi il QR e chiudi")).to_have_count(0)
    with nav.controllo("/admin/abuse-reports", "-", "QR cancellato: al posto del codice c'è un trattino, senza link", "admin"):
        expect(scheda).to_contain_text("QR - ")
        expect(scheda.get_by_role("link")).to_have_count(0)
    with nav.controllo("/admin/abuse-reports", "Segna come gestita", "QR già cancellato: la segnalazione si chiude con il nome di chi l'ha gestita",
                       "admin"):
        scheda.get_by_role("button", name="Segna come gestita", exact=True).click()
        expect(scheda).to_have_count(0)
        riga = db.execute("SELECT handled_at, handled_by FROM abuse_reports WHERE id=%s", (numero,)).fetchone()
        assert riga["handled_at"] and riga["handled_by"] == admin["id"]


def prova_segnalazione_di_un_qr_esistente(nav, db, admin):
    page, slug = nav.page, f"G4{admin['id']:06d}"
    contenuto = {"type": "link", "url": f"{SITO_FINTO}/{slug}", "content": {"link": {"url": f"{SITO_FINTO}/{slug}"}}}
    qr = db.execute(
        """INSERT INTO qr_items (owner_user_id, qr_type, module, status, slug, title, public_path, payload, created_at, updated_at)
           VALUES (%s,'external','link','attiva',%s,'Listino',%s,%s,1,1) RETURNING id""",
        (persona(db, "business")["id"], slug, f"/d/{slug}", Jsonb(contenuto))).fetchone()["id"]
    db.execute("INSERT INTO abuse_reports (qr_item_id, reason, details) VALUES (%s,'other','da guardare')", (qr,))
    entra(nav, admin)
    page.goto("/admin/abuse-reports")
    with nav.controllo("/admin/abuse-reports", slug, f"da /d/{slug} si apre in un'altra scheda il contenuto segnalato", "admin"):
        link = page.locator("article", has_text=slug).get_by_role("link", name=slug, exact=True)
        expect(link).to_have_attribute("href", f"/d/{slug}")
        with page.expect_popup() as attesa:
            link.click()
        expect(attesa.value).to_have_url(f"{SITO_FINTO}/{slug}")
        expect(attesa.value.get_by_role("heading", level=1)).to_have_text(f"Listino /{slug}")
