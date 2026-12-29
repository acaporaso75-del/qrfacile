"""Pannello dell'amministratore nel browser: importi e parole in italiano, email intera negli sblocchi, chiave debole e 409 di Shield."""
from __future__ import annotations

import re
import time

import psycopg
import pytest
from aiuti_etichette import Errori, entra
from area_admin_shield import CARTELLA_OTP
from area_g9_aspetto_scatti import foto
from playwright.sync_api import expect
from prova_admin_shield import admin  # noqa: F401 - e' una fixture
from prova_amministrazione import ordine, sblocco  # noqa: F401 - sono fixture
from prova_g10_shield import APPROVA, NON_PRONTO, RIESAME, approvate, esamina, etichetta, in_attesa  # noqa: F401 - etichetta e' una fixture

pytestmark = pytest.mark.area("g11_admin")
RUOLO = "admin"
GERGO = re.compile(r"\b(?:console|reset|logout|tot|30gg|webhook|provider|smtp)\b|QRFACILE_|\d\.\d\d ?€|€ ?\d+\.\d\d\b", re.I)
RIGHE = """e => { const r = document.createRange(); r.selectNodeContents(e); return new Set([...r.getClientRects()].map(q => Math.round(q.top))).size; }"""


def prova_g11_pagine_in_italiano(nav, db, admin, cantina, ordine, sblocco):  # noqa: F811
    page, numero = nav.page, ordine()
    db.execute("""INSERT INTO paypal_webhook_events (event_id, event_type, payment_environment, verification_status, payload_sha256, failure_code)
                  VALUES (%s,'PAYMENT.CAPTURE.REFUNDED','sandbox','manual_review',repeat('a',64),'payment_state_requires_review')""", (f"EV-{time.time_ns()}",))
    db.execute("""INSERT INTO paypal_webhook_events (event_id, event_type, payment_environment, verification_status, payload_sha256, failure_code)
                  VALUES (%s,'PAYMENT.CAPTURE.REVERSED','sandbox','manual_review',repeat('c',64),'payment_state_requires_review')""", (f"EV-{time.time_ns()}",))
    entra(nav, admin)
    with Errori() as errori:
        for nome, indirizzo, frasi in (
            ("pannello", "/admin", ("Pannello di amministrazione", "al lordo di eventuali rimborsi", "negli ultimi 30 giorni")),
            ("crediti", "/admin/credits", ("Ultimi movimenti manuali",)),
            ("paypal", "/admin/paypal-webhooks", ("Pagamento rimborsato", "Pagamento ripreso da PayPal", "da controllare a mano su PayPal")),
            ("fatture", "/admin/invoices", ("Manca l'indirizzo email di chi fa le fatture", "€ 120,78")),
            ("sblocchi", "/admin/override-requests", (cantina["email"],)),
        ):
            foto(nav, errori, RUOLO, f"g11-{nome}", indirizzo)
            with errori.voce(f"parole di {nome}"):
                testo = page.locator("main").inner_text() + page.locator(".topbar-actions").inner_text()
                assert all(frase in testo for frase in frasi), testo
                assert not GERGO.search(testo), GERGO.search(testo)
        with errori.voce("email degli sblocchi su una riga"):
            assert page.locator(".overrideInfoGrid b", has_text=cantina["email"]).first.evaluate(RIGHE) == 1
    assert numero


def prova_g11_chiave_debole(nav, db, admin, etichetta):  # noqa: F811
    page, chiave = nav.page, CARTELLA_OTP / f"{admin['id']}.key"
    chiave.write_text("=" * 32, encoding="ascii")
    nav.ammetti("403")
    entra(nav, admin)
    esamina(page, etichetta)
    with nav.controllo(RIESAME, APPROVA, "con una chiave del secondo fattore non valida lo dice e non approva", RUOLO):
        page.get_by_label("Codice del secondo fattore").fill(admin["codice_otp"]())
        page.get_by_role("button", name=APPROVA).click()
        expect(page.get_by_text(NON_PRONTO)).to_be_visible()
        assert approvate(db, etichetta) == 0


def prova_g11_incidente_chiuso_durante_l_approvazione(nav, dsn, db, admin, etichetta):  # noqa: F811
    page = nav.page
    nav.ammetti("409")
    entra(nav, admin)
    # Il registro raggruppa gli eventi uguali per quarto d'ora: le due approvazioni devono caderci dentro insieme.
    if (resta := 900 - time.time() % 900) < 20:
        time.sleep(resta + 1)
    esamina(page, etichetta)
    page.get_by_label("Codice del secondo fattore").fill(admin["codice_otp"]())
    page.get_by_role("button", name=APPROVA).click()
    expect(page.get_by_role("heading", name="QRFACILE Shield")).to_be_visible()
    esamina(page, etichetta)
    with nav.controllo(RIESAME, APPROVA, "se intanto si chiude l'incidente di prima il rifiuto lo dice e non salva", RUOLO):
        with psycopg.connect(dsn) as blocco:
            blocco.execute("SELECT 1 FROM wineries WHERE id=%s FOR UPDATE", (etichetta["winery_id"],))
            page.get_by_label("Codice del secondo fattore").fill(admin["codice_otp"]())
            page.get_by_role("button", name=APPROVA).click(no_wait_after=True)
            in_attesa(db, 1)
            db.execute("UPDATE shield_events SET closed_at=now(), closed_by=%s WHERE qr=%s", (admin["id"], etichetta["qr_item_id"]))
            blocco.rollback()
        expect(page.get_by_text("se il suo incidente è stato chiuso")).to_be_visible(timeout=15_000)
        assert approvate(db, etichetta) == 1
