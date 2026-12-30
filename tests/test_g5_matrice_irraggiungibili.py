"""Collegamenti che il codice sa scrivere ma che nessuna pagina mostra: tests/g5_voci_irraggiungibili.tsv rimanda qui.

Se una di queste voci diventa visibile la prova fallisce: allora va tolta dal file e premuta con il browser.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from qrfacile_app import ai_trial, public_guides, ui_shell
from qrfacile_app.main import app
from qrfacile_app.modules import switches

CODICE = Path(ui_shell.__file__).resolve().parent


@pytest.mark.parametrize("acceso", [True, False])
def test_i_miei_qr_non_porta_mai_al_solo_centro_moduli(monkeypatch, acceso):
    """Crediti, azienda: con Link acceso si va a /app/link, con Link spento al riquadro che lo spiega."""
    monkeypatch.setattr(switches, "is_enabled", lambda _chiave: acceso)
    albero = ast.parse((CODICE / "billing_ui.py").read_text(encoding="utf-8-sig"))
    (scelta,) = [x.value for x in ast.walk(albero) if isinstance(x, ast.Assign) and ast.unparse(x.targets[0]) == "my_qr"]
    (casa,) = [x.value for x in ast.walk(albero) if isinstance(x, ast.Assign) and ast.unparse(x.targets[0]) == "home"]
    assert ast.unparse(casa) == "business_home()"
    destinazione = eval(compile(ast.Expression(scelta), "billing_ui.py", "eval"), {"home": ui_shell.business_home()})
    assert destinazione == ("/app/link" if acceso else "/app/start#link-spento")


def test_apri_come_visitatore_ha_sempre_il_sito_davanti(monkeypatch):
    """Senza indirizzo privato la pagina risponde 503: il collegamento senza sito non compare."""
    monkeypatch.setattr(ai_trial, "private_origin", lambda: "")
    with pytest.raises(HTTPException) as errore:
        ai_trial.url("link", "a" * 24)
    assert errore.value.status_code == 503
    monkeypatch.setattr(ai_trial, "private_origin", lambda: "https://prova.example.test")
    monkeypatch.setenv("APP_BASE_URL", "https://prova.example.test")
    assert ai_trial.url("link", "abc") == "https://prova.example.test/prova-ai/link/abc"
    albero = ast.parse((CODICE / "ai_trial.py").read_text(encoding="utf-8-sig"))
    (mostra,) = [x for x in albero.body if isinstance(x, ast.FunctionDef) and x.name == "show"]
    assert [ast.unparse(x.value) for x in ast.walk(mostra) if isinstance(x, ast.Assign) and ast.unparse(x.targets[0]) == "link"] == ["url(key, row['slug'])"]


def test_le_schede_guida_portano_a_un_modulo_e_tutte_le_guide_all_elenco():
    cliente = TestClient(app)
    schede = 0
    for percorso, (lingua, modulo) in public_guides.PAGES.items():
        html = cliente.get(percorso).text
        (elenco,) = re.findall(r'<main><a href="([^"]*)">', html)
        assert elenco == f"/guides/{lingua}"
        tessere = re.findall(r'<a class="tile" href="([^"]*)"', html)
        assert all(re.fullmatch(rf"/guides/{lingua}/[^/]+", x) and x in public_guides.PAGES for x in tessere)
        assert bool(tessere) == (modulo is None)
        schede += len(tessere)
    assert schede == len(public_guides.GUIDES) * len(public_guides.MODULES)
