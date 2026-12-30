"""Crediti, Impostazioni cantina, etichette e invito allo studio: data e ora italiane, qualunque sia il fuso del server."""
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_g12_admin import ISTANTI, fuso_del_server  # noqa: F401 - fuso_del_server e' una fixture
from test_g9_testi import fake_pg, quiet_menu, words  # noqa: F401 - quiet_menu e' una fixture automatica

from qrfacile_app import billing_ui, label_acl_ui, studio_settings_ui, winery_settings_ui

APP = Path(__file__).resolve().parents[1] / "qrfacile_app"
VUOTI = [None, 0]
COLLEGATO = {"id": 3, "can_view": True, "can_edit": False, "can_create": False, "studio_email": "s@example.test"}


def crediti(monkeypatch, **righe):
    """La pagina Crediti con le righe date: movimenti, ordini, piano attivo."""
    monkeypatch.setattr(billing_ui, "pg", fake_pg())
    monkeypatch.setattr(billing_ui, "require_any_role", lambda *a: {"id": 1, "role": "winery", "email": "a@example.test"})
    for nome, vuoto in {"_cleanup_old_pending_orders": None, "_balances": {"wine": 1, "generic": 1}, "_ledger": [], "_orders": [],
                        "_active_subscription": {}, "_annual_allowances": "", "_recommended_pack_from_invite": "",
                        "_billing_winery_id": None, "_link_refusal": "", "_packs_to_ask": set(), "_pack_card": ""}.items():
        monkeypatch.setattr(billing_ui, nome, lambda *a, _v=righe.get(nome, vuoto), **k: _v)
    return words(billing_ui.billing(SimpleNamespace()).body.decode())


@pytest.mark.parametrize("istante, letto", ISTANTI)
def test_credits_page_shows_the_italian_time(monkeypatch, fuso_del_server, istante, letto):  # noqa: F811
    epoch, unita_annuali = int(istante.timestamp()), billing_ui._annual_allowances
    testo = crediti(
        monkeypatch,
        _ledger=[{"credit_type": "wine", "delta": 1, "reason": "seed", "created_at": epoch}],
        _orders=[{"pack": "start", "amount_cents": 100, "status": "paid", "created_at": epoch}],
        _active_subscription={"plan": "pro", "expires_at": epoch})
    assert f"Richiesta del {letto}" in testo and f"Valido fino al {letto}" in testo
    assert testo.count(letto) == 3
    unita = SimpleNamespace(execute=lambda *a: None, fetchall=lambda: [{"delta": 5, "annual_used": 2, "expires_at": epoch}])
    monkeypatch.setattr(billing_ui, "now", lambda: epoch - 1)
    assert f"3 unità residue su 5 · Utilizzabili fino al {letto}" in words(unita_annuali(unita, 1))
    monkeypatch.setattr(billing_ui, "now", lambda: epoch)
    assert f"0 unità residue su 5 · Scadute il {letto}" in words(unita_annuali(unita, 1))


@pytest.mark.parametrize("vuoto", VUOTI)
def test_credits_page_without_a_date_shows_a_dash(monkeypatch, vuoto):
    testo = crediti(monkeypatch, _orders=[{"pack": "start", "amount_cents": 100, "status": "paid", "created_at": vuoto}],
                    _active_subscription={"plan": "pro", "expires_at": vuoto})
    assert "Richiesta del - " in testo and "Valido fino al - " in testo


def test_the_days_left_do_not_change(monkeypatch):
    monkeypatch.setattr(billing_ui, "now", lambda: 1_800_000_000)
    for giorni, avviso in ((7, "Scadenza imminente"), (30, "entro 30 giorni"), (60, "entro 60 giorni")):
        testo = words(billing_ui._subscription_box({"plan": "pro", "expires_at": 1_800_000_000 + giorni * 86400 + 3600}))
        assert f"Giorni rimanenti {giorni} " in testo and avviso in testo


@pytest.mark.parametrize("istante, letto", ISTANTI)
def test_winery_settings_show_the_italian_day(fuso_del_server, istante, letto):  # noqa: F811
    giorno = letto[:10]
    scheda = words(winery_settings_ui._row_card({**COLLEGATO, "created_at": int(istante.timestamp())}, ""))
    assert re.search(rf"Dal {giorno}(?! \d\d:)", scheda)
    # Il database consegna le date degli inviti nel fuso del suo collegamento: il giorno letto deve restare quello italiano.
    for fuso in (timezone.utc, timezone(timedelta(hours=-5)), timezone(timedelta(hours=9))):
        invito = {"id": 4, "invitee_email": "s@example.test", "created_at": istante.astimezone(fuso), "expires_at": istante.astimezone(fuso)}
        assert re.search(rf"Creato il {giorno} · valido fino al {giorno}(?! \d\d:)", words(winery_settings_ui._invite_card(invito, "")))


@pytest.mark.parametrize("vuoto", VUOTI)
def test_winery_settings_without_a_date_show_a_dash(vuoto):
    assert "Dal - " in words(winery_settings_ui._row_card({**COLLEGATO, "created_at": vuoto}, ""))
    invito = {"id": 4, "invitee_email": "s@example.test", "created_at": None, "expires_at": None}
    assert "Creato il - · valido fino al - " in words(winery_settings_ui._invite_card(invito, ""))


def invito_studio(scadenza):
    return words(studio_settings_ui._studio_invite_public_page(
        token="prova", inv={"studio_email": "s@example.test", "winery_name": "Colle", "expires_at": scadenza}, heading="Invito", message="").body.decode())


@pytest.mark.parametrize("istante, letto", ISTANTI)
def test_studio_invite_shows_the_italian_time(fuso_del_server, istante, letto):  # noqa: F811
    assert f"Scadenza invito: {letto}" in invito_studio(int(istante.timestamp()))


@pytest.mark.parametrize("vuoto", VUOTI)
def test_studio_invite_without_a_date_shows_a_dash(vuoto):
    assert "Scadenza invito: - " in invito_studio(vuoto)


def test_label_access_still_has_no_date(monkeypatch):
    """La pagina non ha mai mostrato una data: resta il trattino di sempre."""
    persona = {"studio_user_id": 3, "active": True, "email": "s@example.test", "account_role": "studio", "can_view": True, "created_at": 1, "updated_at": 1}
    etichetta = {"label_id": 9, "winery_id": 4, "wine_id": 7, "owner_user_id": 1, "wine_name": "Falanghina", "winery_name": "Colle"}
    monkeypatch.setattr(label_acl_ui, "pg", fake_pg([persona], etichetta))
    monkeypatch.setattr(label_acl_ui, "require_any_role", lambda *a: {"id": 1, "role": "winery", "email": "a@example.test"})
    monkeypatch.setattr(label_acl_ui, "csrf_input", lambda request: "")
    html = label_acl_ui.label_acl(SimpleNamespace(), 9).body.decode()
    assert re.search(r'class="muted">-</td>', html) and "1970" not in html


def test_no_page_reads_the_clock_in_the_server_zone():
    """localtime e fromtimestamp senza fuso danno l'ora del server, non quella italiana."""
    vietate = re.compile(r"\blocaltime\(|\bctime\(|\bfromtimestamp\([^,\n]*\)\s*(?:\.|$)", re.M)
    assert [f.relative_to(APP).as_posix() for f in sorted(APP.rglob("*.py")) if vietate.search(f.read_text(encoding="utf-8"))] == []
