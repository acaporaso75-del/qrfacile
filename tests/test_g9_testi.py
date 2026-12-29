"""Pagine dell'amministratore, dello studio e della retroetichetta: parole italiane e, senza EAN, che cosa fare."""
from __future__ import annotations

import inspect
import re
from collections import defaultdict
from contextlib import nullcontext
from html import unescape
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from qrfacile_app import admin_customer_ui, admin_home_ui, admin_invoice_handoff_ui, admin_legacy_ui, admin_payouts_ui, gs1_ui, guide_pages
from qrfacile_app import pricing_config, retro_ui, start_ui, studio_area, studio_payout_ui, ui_shell

ENGLISH = re.compile(r"payout|approve|\bpaid\b|legacy|export|sandbox|unknown|\bGTIN\b", re.I)
FORMATS = '<a class="btn btn-primary" href="/app/wine-formats?winery_id=4">Apri Formati ed EAN</a>'
CODE = {"gtin": "09506000134352", "lot": "L01", "status": "attiva"}


def words(html):
    html = re.sub(r"<(style|script)\b.*?</\1>", " ", html, flags=re.S)
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


def fake_pg(rows=(), one=None):
    cursor = SimpleNamespace(execute=lambda *a: None, fetchone=lambda: one, fetchall=lambda: list(rows))
    return lambda: nullcontext(SimpleNamespace(cursor=lambda **k: nullcontext(cursor), commit=lambda: None))


@pytest.fixture(autouse=True)
def quiet_menu(monkeypatch):
    monkeypatch.setattr(ui_shell, "_credits_for_email", lambda *a: {"wine": 1, "generic": 1})
    monkeypatch.setattr(ui_shell, "_studio_menu", lambda *a: ({"wine": 1, "generic": 1}, True, False))
    monkeypatch.setattr(ui_shell, "business_home", lambda: "/app/link")
    monkeypatch.setattr(ui_shell, "_link_home", lambda: "/app/link")


@pytest.mark.parametrize("role,entries", [
    ("admin", ['href="/admin/payouts"', "Pagamenti studi Approva o rifiuta", "QR storici Vecchie pagine"]),
    ("studio", ['href="/studio/commissions"', "Bonus Maturazione e pagamenti"]),
])
def test_side_menu_is_in_italian(role, entries):
    html = ui_shell._sidebar(role, "a@example.test", {"wine": 1, "generic": 1})
    text = words(html)
    assert not ENGLISH.search(text)
    assert entries[0] in html and all(entry in text for entry in entries[1:])


@pytest.fixture
def payouts(monkeypatch):
    row = {"id": 5, "studio_user_id": 3, "amount_eur": 250, "status": "requested", "studio_email": "s@example.test"}
    monkeypatch.setattr(admin_payouts_ui, "pg", fake_pg([row], row))
    monkeypatch.setattr(admin_payouts_ui, "_balances", lambda *a: {"wine": 1, "generic": 1})
    monkeypatch.setattr(admin_payouts_ui, "require_any_role", lambda *a: {"id": 1, "role": "admin", "email": "a@example.test"})
    monkeypatch.setattr(admin_payouts_ui, "require_csrf_or_same_origin", lambda request: None)
    app = FastAPI()
    app.include_router(admin_payouts_ui.router)
    return TestClient(app)


def test_payments_page_is_in_italian_with_the_same_addresses(payouts):
    html = payouts.get("/admin/payouts").text
    assert not ENGLISH.search(words(html))
    assert "Admin · Pagamenti agli studi" in words(html)
    for action, button in (("mark-paid", "Segna pagato"), ("reject", "Rifiuta")):
        assert re.search(rf'action="/admin/payouts/5/{action}".*?name="note".*?>{button}</button>', html, re.S)


@pytest.mark.parametrize("action,said", [("mark-paid", "Richiesta segnata come pagata"), ("reject", "Richiesta rifiutata")])
def test_payment_decision_is_confirmed_in_italian(payouts, action, said):
    page = payouts.post(f"/admin/payouts/5/{action}", data={"note": "x"})
    assert page.url.path == "/admin/payouts" and said in words(page.text)


@pytest.mark.parametrize("stored,shown", [("live", "Reale"), ("sandbox", "Prova"), ("manual", "Manuale"), (None, "Non indicato")])
def test_invoice_page_says_environment_and_pack_in_italian(monkeypatch, stored, shown):
    order = {"id": 12, "pack": "generic_10", "payment_environment": stored, "status": "paid"}
    monkeypatch.setattr(admin_invoice_handoff_ui, "pg", fake_pg([{"o": order}]))
    monkeypatch.setattr(admin_invoice_handoff_ui, "require_any_role", lambda *a: {"id": 1, "role": "admin", "email": "a@example.test"})
    monkeypatch.setattr(admin_invoice_handoff_ui, "csrf_input", lambda request: "")
    text = words(admin_invoice_handoff_ui.invoice_handoff_page(SimpleNamespace()).body.decode())
    assert f"Ordine 12 · QR Link 10 · {shown}" in text and not ENGLISH.search(text)


@pytest.mark.parametrize("key,name", [
    ("start", "Start"), ("PRO", "Cantina"), ("annual_winery", "Cantina (annuale)"), ("assistenza_continuativa", "Assistenza QRFACILE Continuativa"),
    ("unlimited", "Illimitato (vecchio piano)"), ("altro_piano", "altro_piano"), ("", "-"), (None, "-"),
])
def test_customer_page_shows_pack_names_not_keys(key, name):
    assert admin_customer_ui.pack_name(key) == name


def test_different_packs_never_share_a_name():
    keys = [*pricing_config.QR_PACKS, *pricing_config.HISTORICAL_QR_PACKS, *pricing_config.LEGACY_PACKS, *pricing_config.ASSISTED_SERVICES]
    names = [admin_customer_ui.pack_name(key) for key in keys]
    assert len(set(names)) == len(names), names


@pytest.mark.parametrize("role", ["studio", "admin"])
def test_studio_button_says_scarica(monkeypatch, role):
    label = {"label_id": 91, "label_type": "front", "language": "it", "public_enabled": True, "wine_id": 7,
             "wine_name": "Falanghina", "lot": "L01", "vintage": "2024"}
    access = {"name": "Cantina", "can_view": True, "can_edit": True, "can_create": True}
    monkeypatch.setattr(studio_area, "pg", fake_pg([label], access))
    monkeypatch.setattr(studio_area, "studio_exportable_wines", lambda *a: {7})
    monkeypatch.setattr(studio_area, "csrf_input", lambda request: "")
    monkeypatch.setattr(studio_area, "require_any_role", lambda *a: {"id": 3, "role": role, "email": "s@example.test"})
    html = studio_area.studio_winery(SimpleNamespace(), 4).body.decode()
    assert '<a class="btn" href="/app/wine/7?tab=export">Scarica QR</a>' in html
    assert not ENGLISH.search(words(html))


@pytest.fixture
def retro(monkeypatch):
    def open_page(code, *, role="winery", allowed=True, path="/app/wine/7/retro"):
        user = {"id": 9, "email": "a@example.test", "role": role}
        wine = {"winery_id": 4, "winery_name": "Cantina", "wine_name": "Falanghina", "lot": "L01", "volume_ml": 750, "alcohol": 13}

        def gate(request, roles, *, winery_id=None, need="view"):
            assert (winery_id, need) == (4, "create")
            if not allowed:
                raise HTTPException(403, "Non autorizzato")
            return user

        for module in (gs1_ui, retro_ui):
            monkeypatch.setattr(module, "pg", fake_pg(one=code), raising=False)
            monkeypatch.setattr(module, "_wine", lambda *a: wine, raising=False)
            monkeypatch.setattr(module, "_require_export_access", lambda *a: user, raising=False)
        monkeypatch.setattr(gs1_ui, "_enabled", lambda request: None)
        monkeypatch.setattr(gs1_ui, "require_any_role", gate)
        app = FastAPI()
        app.state.app_base_url = "https://example.test"
        app.include_router(retro_ui.router)
        return TestClient(app).get(path)
    return open_page


@pytest.mark.parametrize("role", ["winery", "studio", "admin"])
def test_back_label_without_ean_opens_the_formats(retro, role):
    answer = retro(None, role=role)
    assert answer.status_code == 409 and answer.headers["cache-control"] == "no-store"
    assert "Questo lotto non ha un codice a barre (EAN)" in answer.text
    assert FORMATS in answer.text and 'href="/app/wine/7">Torna al lotto</a>' in answer.text


def test_back_label_without_ean_says_whom_to_ask(retro):
    answer = retro(None, role="studio", allowed=False)
    assert answer.status_code == 409 and "/app/wine-formats" not in answer.text
    text = words(answer.text)
    assert "Questo lotto non ha un codice a barre (EAN)" in text and "Chiedi alla cantina" in text
    assert "creare un nuovo lotto con un formato che ha l’EAN" in text and "permesso di creare lotti" in text


def test_back_label_of_an_unpublished_lot_opens_the_review(retro):
    answer = retro({**CODE, "status": "bozza"})
    assert answer.status_code == 409 and "/app/wine-formats" not in answer.text
    assert '<a class="btn btn-primary" href="/app/wine/7/review">Vai al controllo finale</a>' in answer.text


@pytest.mark.parametrize("allowed", [True, False])
def test_back_label_with_another_kind_of_code(retro, allowed):
    """Il codice c'è ma non è un EAN-13: la bozza ha solo il QR e la pagina lo dice con parole semplici."""
    answer = retro({**CODE, "gtin": "19506000134359"}, role="studio", allowed=allowed)
    text = words(answer.text)
    assert answer.status_code == 200 and "Scarica bozza PDF" in text and "GTIN" not in text
    assert "il codice di questo formato non è un EAN-13: nella bozza c’è solo il QR" in text
    assert ("/app/wine-formats?winery_id=4" in answer.text) is allowed
    assert ("chiedi alla cantina di creare un nuovo lotto con un formato che ha l’EAN-13" in text) is not allowed
    assert "un nuovo lotto" in text and "creare il lotto" not in text


def test_back_label_with_the_ean_is_unchanged(retro):
    answer = retro(CODE)
    assert answer.status_code == 200 and "EAN-13 9506000134352" in answer.text
    assert "Scarica bozza PDF" in answer.text and "/app/wine-formats" not in answer.text


@pytest.mark.parametrize("path", ["bozza.pdf", "anteprima.svg"])
def test_back_label_files_stay_closed_without_ean(retro, path):
    assert retro(None, path=f"/app/wine/7/retro/{path}").status_code == 409


@pytest.mark.parametrize("role", ["winery", "studio", "admin"])
@pytest.mark.parametrize("gtin", ["09506000134353", "00000000000000"])
def test_back_label_with_a_wrong_code_says_what_to_fix(retro, role, gtin):
    answer = retro({**CODE, "gtin": gtin}, role=role)
    text = words(answer.text)
    assert answer.status_code == 409 and answer.headers["cache-control"] == "no-store"
    assert f"Il codice a barre salvato per questo lotto ({gtin}) non è valido" in text and "Assistenza" in text
    assert ("Avvisa anche la cantina" in text) is (role == "studio")
    assert 'href="/support?subject=Codice+a+barre+da+correggere">Scrivi all’assistenza</a>' in answer.text
    assert 'href="/app/wine/7">Torna al lotto</a>' in answer.text
    assert "bozza.pdf" not in answer.text and "anteprima.svg" not in answer.text


@pytest.mark.parametrize("path", ["bozza.pdf", "anteprima.svg"])
def test_a_wrong_code_is_never_drawn(retro, path):
    answer = retro({**CODE, "gtin": "09506000134353"}, path=f"/app/wine/7/retro/{path}")
    assert answer.status_code == 409 and "application/json" in answer.headers["content-type"]


def test_a_wrong_server_address_is_not_blamed_on_the_code(retro, monkeypatch):
    def broken(*args):
        raise ValueError("Origine del Digital Link non valida.")

    monkeypatch.setattr(gs1_ui, "digital_link", broken)
    with pytest.raises(ValueError, match="Origine"):
        retro(CODE)


def test_old_qr_pages_are_in_italian(monkeypatch):
    monkeypatch.setattr(admin_legacy_ui, "pg", fake_pg())
    monkeypatch.setattr(admin_legacy_ui, "require_any_role", lambda *a: {"id": 1, "role": "admin", "email": "a@example.test"})
    html = admin_legacy_ui.admin_legacy_pages(SimpleNamespace(), "").body.decode()
    assert not ENGLISH.search(words(html)) and "Pagine dei QR storici" in words(html)
    assert 'action="/admin/legacy"' in html and "slug" not in html


@pytest.mark.parametrize("known", [True, False])
def test_admin_home_names_the_old_orders(monkeypatch, known):
    numbers = defaultdict(int, orders_revenue_available=True, legacy_revenue_available=known, revenue_legacy_eur=12)
    monkeypatch.setattr(admin_home_ui, "pg", fake_pg())
    monkeypatch.setattr(admin_home_ui, "_kpi", lambda cur: numbers)
    monkeypatch.setattr(admin_home_ui, "_get_active_winery_id", lambda *a: None)
    monkeypatch.setattr(admin_home_ui, "require_any_role", lambda *a: {"id": 1, "role": "admin", "email": "a@example.test"})
    text = words(admin_home_ui.admin_home(SimpleNamespace(), "").body.decode())
    assert f"Vecchi ordini di crediti: {'12.00€' if known else 'non disponibile'}" in text
    assert "legacy" not in text.lower() and "credit_orders" not in text


@pytest.mark.parametrize("available", [0, 250])
def test_studio_bonus_page_is_in_italian(monkeypatch, available):
    monkeypatch.setattr(studio_payout_ui, "pg", fake_pg())
    monkeypatch.setattr(studio_payout_ui, "_balances", lambda *a: {"maturing": 0, "available": available, "requested": 0, "paid": 0})
    monkeypatch.setattr(studio_payout_ui, "require_any_role", lambda *a: {"id": 3, "role": "studio", "email": "s@example.test"})
    html = studio_payout_ui.studio_commissions(SimpleNamespace()).body.decode()
    assert not ENGLISH.search(words(html))
    if available:
        assert re.search(r'action="/studio/request-payout".*?type="submit">\s*Richiedi pagamento\s*</button>', html, re.S)
    else:
        assert "Importo minimo: 200€" in words(html)


def test_guide_has_no_leftover_english():
    client = TestClient(FastAPI())
    client.app.include_router(guide_pages.router)
    client.app.state.gs1_print = True
    text = words(client.get("/guide").text)
    assert "Manuale Cantina" in text and "Strumenti → Esporta" in text
    assert not re.search(r"\b(export|preview)\b", text, re.I)


def test_admin_tile_names_the_payments():
    source = inspect.getsource(start_ui)
    assert "Admin · Pagamenti agli studi" in source and not re.search(r"Payout|i payout", source)
