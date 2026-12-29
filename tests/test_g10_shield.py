"""Shield: due approvazioni insieme, secondo fattore non configurato. Pannello: incassi reali e di prova ben distinti."""
import inspect
import os
import re
from collections import defaultdict
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from test_g4_accesso_vino_nuovo import mondo  # noqa: F401 - e' una fixture condivisa
from test_g5_admin_cantina import conta
from test_g7_permessi_creazione import Richiesta, altra  # noqa: F401 - altra e' una fixture condivisa
from test_g9_rifiniture import richiesta
from test_g9_stalli import approva, in_due  # noqa: F401 - approva e' una fixture condivisa
from test_g9_testi import fake_pg, words

from qrfacile_app import admin_home_ui, admin_otp, admin_stats_ui
from qrfacile_app.shield import admin as pannello
from qrfacile_app.shield import events

SBAGLIATO, NON_PRONTO = "Codice sbagliato, scaduto o già usato.", "Il secondo fattore non è configurato"


# ---------------------------------------------------------------- due approvazioni insieme


@pytest.mark.integration
def test_two_approvals_by_the_same_person_at_once(mondo, altra, monkeypatch, approva):  # noqa: F811
    # Lo stesso quarto d'ora per tutta la prova: il registro raggruppa cosi' gli eventi uguali.
    monkeypatch.setattr(events, "time", SimpleNamespace(time=lambda: 1_800_000_000))
    altra.execute("SELECT 1 FROM wineries WHERE id=%s FOR UPDATE", (mondo.mia["id"],))
    insieme = [Richiesta(approva), Richiesta(approva)]
    in_due(mondo)
    altra.rollback()
    for r in insieme:
        r.join(30)
        assert not r.is_alive()
    (rifiuto,) = [r.errore for r in insieme if r.errore]
    assert isinstance(rifiuto, HTTPException), repr(rifiuto)
    assert rifiuto.status_code == 409 and "già approvato questa etichetta" in rifiuto.detail
    # Salvata una volta sola: niente versione e niente evento dalla seconda.
    assert conta(mondo, "shield_wine_labels") == 1
    assert mondo.db.execute("SELECT repeats FROM shield_events").fetchall() == [{"repeats": 1}]
    # Dopo il rifiuto si approva di nuovo come sempre.
    assert approva()
    assert conta(mondo, "shield_wine_labels") == 2
    assert mondo.db.execute("SELECT repeats FROM shield_events").fetchall() == [{"repeats": 2}]


# ---------------------------------------------------------------- secondo fattore


INVII = pytest.mark.parametrize("invio", [
    lambda codice: pannello.action(richiesta(), "11111111-1111-1111-1111-111111111111", "t", "close", codice),
    lambda codice: pannello.wine_review(richiesta(), "QA", "t", "impronta", codice)], ids=["incidente", "etichetta"])


@pytest.fixture
def riconosciuto(monkeypatch):
    monkeypatch.setattr(pannello, "admin", lambda _r: 9)
    monkeypatch.setattr(pannello, "require_csrf", lambda *_a: None)
    monkeypatch.setattr(pannello, "pg", lambda: pytest.fail("senza un codice giusto non si apre il database"))
    monkeypatch.setattr("qrfacile_app.shield.wine.enabled", lambda: True)


@pytest.fixture
def fattore(monkeypatch, tmp_path):
    from passlib.totp import TOTP

    if os.name != "posix":
        pytest.skip("servono i permessi POSIX dei file")
    totp, chiave = TOTP.new(), tmp_path / "9.key"
    chiave.write_text(totp.base32_key, encoding="ascii")
    chiave.chmod(0o600)
    monkeypatch.setenv("QRFACILE_ADMIN_OTP_DIR", str(tmp_path))
    monkeypatch.setenv("QRFACILE_ADMIN_OTP_STATE", str(tmp_path / "contatori"))
    return SimpleNamespace(chiave=chiave, codice=lambda: totp.generate().token)


def rifiutato(invio, codice):
    with pytest.raises(HTTPException) as rifiuto:
        invio(codice)
    assert rifiuto.value.status_code == 403
    return rifiuto.value.detail


GUASTI = {
    "cartella-non-indicata": lambda f, m: m.delenv("QRFACILE_ADMIN_OTP_DIR"),
    "chiave-assente": lambda f, m: f.chiave.unlink(),
    "chiave-vuota": lambda f, m: f.chiave.write_text("", encoding="ascii"),
    "chiave-illeggibile": lambda f, m: f.chiave.write_text("non una chiave!", encoding="ascii"),
    "chiave-aperta-a-tutti": lambda f, m: f.chiave.chmod(0o644),
    "contatori-non-indicati": lambda f, m: m.delenv("QRFACILE_ADMIN_OTP_STATE"),
    "contatori-relativi": lambda f, m: m.setenv("QRFACILE_ADMIN_OTP_STATE", "contatori"),
    "contatori-senza-cartella": lambda f, m: m.setenv("QRFACILE_ADMIN_OTP_STATE", str(f.chiave.parent / "manca" / "contatori")),
    "contatori-rovinati": lambda f, m: (f.chiave.parent / "contatori").write_text("non e' un archivio " * 99, encoding="ascii"),
}


@INVII
@pytest.mark.parametrize("guasto", GUASTI.values(), ids=GUASTI)
def test_a_missing_second_factor_is_not_a_wrong_code(riconosciuto, fattore, monkeypatch, invio, guasto):
    codice = fattore.codice()
    guasto(fattore, monkeypatch)
    for provato in (codice, "abcdef"):
        detto = rifiutato(invio, provato)
        assert NON_PRONTO in detto and SBAGLIATO not in detto
        assert str(fattore.chiave.parent) not in detto and "QRFACILE" not in detto


@INVII
def test_a_wrong_or_used_code_is_still_a_wrong_code(riconosciuto, fattore, invio):
    assert SBAGLIATO in rifiutato(invio, "abcdef")
    codice = fattore.codice()
    assert admin_otp.accept(9, codice)
    assert SBAGLIATO in rifiutato(invio, codice)


def test_asking_whether_it_is_ready_uses_no_code(fattore):
    codice = fattore.codice()
    assert admin_otp.ready(9) and not admin_otp.ready(8)
    assert admin_otp.accept(9, codice) and admin_otp.ready(9)
    assert not admin_otp.accept(9, codice)


@INVII
@pytest.mark.parametrize("ruolo, atteso", [("winery", 403), ("admin", 404)], ids=["non-amministratore", "shield-spento"])
def test_nobody_else_learns_about_the_second_factor(monkeypatch, invio, ruolo, atteso):
    def solo_admin(_richiesta, ruoli):
        if ruolo not in ruoli:
            raise HTTPException(403)
        return {"id": 9}

    monkeypatch.delenv("SHIELD_ENABLED", raising=False)
    monkeypatch.setattr(pannello, "require_any_role", solo_admin)
    monkeypatch.setattr(pannello.admin_otp, "accept", lambda *_a: pytest.fail("il codice non va nemmeno guardato"))
    with pytest.raises(HTTPException) as rifiuto:
        invio("123456")
    assert rifiuto.value.status_code == atteso and "fattore" not in str(rifiuto.value.detail)


# ---------------------------------------------------------------- incassi


def test_real_and_test_takings_cannot_be_confused(monkeypatch):
    numeri = defaultdict(int, orders_revenue_available=True, legacy_revenue_available=True, revenue_live_eur=11, revenue_sandbox_eur=22,
                         revenue_manual_eur=33, revenue_unknown_eur=44, revenue_legacy_eur=55)
    monkeypatch.setattr(admin_home_ui, "pg", fake_pg())
    monkeypatch.setattr(admin_home_ui, "_kpi", lambda cur: numeri)
    monkeypatch.setattr(admin_home_ui, "_get_active_winery_id", lambda *a: None)
    monkeypatch.setattr(admin_home_ui, "require_any_role", lambda *a: {"id": 1, "role": "admin", "email": "a@example.test"})
    testo = re.sub(r"\s+", " ", words(admin_home_ui.admin_home(SimpleNamespace(), "").body.decode()))
    for frase in ("Incassi reali verificati 11.00€", "Pagamenti di prova, non sono soldi veri: 22.00€", "Registrati a mano: 33.00€",
                  "Vecchi ordini, non si sa se reali o di prova: 44.00€",
                  "Vecchi ordini di crediti: 55.00€ (non si sa se reali o di prova)"):
        assert frase in testo
    assert not re.search(r"\b(?:live|sandbox|kpi)\b", testo, re.I)


def test_the_old_statistics_page_does_not_promise_real_takings():
    fonte = inspect.getsource(admin_stats_ui.admin_dashboard)
    assert "Vecchi ordini di crediti pagati, reali o di prova (€)" in fonte and "Fatturato" not in fonte
