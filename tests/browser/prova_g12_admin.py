"""Pannello dell'amministratore: ora italiana nelle pagine con una data e ricerca dei QR storici da svuotare. 390 px e desktop."""
from __future__ import annotations

import re
from datetime import datetime, timezone

import pytest
from aiuti_etichette import Errori, entra
from area_g9_aspetto_scatti import foto
from playwright.sync_api import expect
from prova_amministrazione import admin, commissioni, richiesta_studio, sblocco, segnalazione  # noqa: F401 - sono fixture

pytestmark = pytest.mark.area("g12_admin")
ESTATE, INVERNO = datetime(2026, 7, 1, 22, 30, tzinfo=timezone.utc), datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc)
ESTATE_LETTA, INVERNO_LETTO = "02/07/2026 00:30", "15/01/2026 13:00"


def prova_g12_ora_italiana(nav, db, admin, cantina, sblocco, segnalazione, richiesta_studio):  # noqa: F811
    page = nav.page
    db.execute("UPDATE publish_override_requests SET created_at=%s WHERE id=%s", (int(ESTATE.timestamp()), sblocco))
    db.execute("UPDATE wineries SET created_at=%s WHERE id=%s", (int(ESTATE.timestamp()), cantina["cantina_id"]))
    db.execute("UPDATE users SET created_at=%s WHERE id=%s", (int(INVERNO.timestamp()), cantina["id"]))
    db.execute("UPDATE abuse_reports SET created_at=%s WHERE id=%s", (ESTATE, segnalazione["id"]))
    db.execute("UPDATE payout_requests SET requested_at=%s WHERE id=%s", (INVERNO, richiesta_studio["id"]))
    entra(nav, admin)
    with Errori() as errori:
        for nome, indirizzo, riquadro, frasi in (
            ("sblocchi", "/admin/override-requests", page.locator(".overrideCard", has_text=cantina["email"]), (ESTATE_LETTA,)),
            ("cliente", f"/admin/customer/{cantina['cantina_id']}", page.locator("main"), (ESTATE_LETTA, INVERNO_LETTO)),
            ("segnalazioni", "/admin/abuse-reports", page.locator("article", has_text=segnalazione["slug"]), (f"Ricevuta il {ESTATE_LETTA}",)),
            ("pagamenti", "/admin/payouts", page.locator("article", has_text=richiesta_studio["email"]), (INVERNO_LETTO,)),
        ):
            foto(nav, errori, "admin", f"g12-{nome}", indirizzo)
            with errori.voce(f"ora italiana in {nome}"):
                for frase in frasi:
                    expect(riquadro).to_contain_text(frase)


def prova_g12_svuota_la_ricerca_dei_qr_storici(nav, db, admin):  # noqa: F811
    page, pagina, slug = nav.page, "/admin/legacy", f"storico-{admin['codice']}"
    db.execute("INSERT INTO legacy_pages (slug, title, content_html, source_url, active) VALUES (%s,'Pagina storica','<p>x</p>','',TRUE)", (slug,))
    entra(nav, admin)
    page.goto(f"{pagina}?q=nessuna-con-questo-nome")
    expect(page.get_by_text("Nessun risultato")).to_be_visible()
    with nav.controllo(pagina, "Svuota ricerca", "la ricerca si svuota e torna l'elenco completo", "admin"):
        page.locator(".legacySearch").get_by_role("link", name="Svuota ricerca", exact=True).click()
        expect(page).to_have_url(re.compile("/admin/legacy$"))
        expect(page.locator("input[name=q]")).to_have_value("")
        expect(page.locator(".legacyRow", has_text=f"/{slug}/")).to_be_visible()
