"""Parole del giro 11: un nome solo per ogni cosa, importi e dettagli tecnici in italiano, nessuna «cantina Cantina»."""
from __future__ import annotations

import re
from html import unescape
from pathlib import Path

import pytest
from test_g4_accesso_vino_nuovo import mondo  # noqa: F401 - mondo e' una fixture condivisa
from test_g6_scelta_lotto import whole
from test_g9_testi import quiet_menu  # noqa: F401 - il menu senza database

from qrfacile_app import guide_pages, guided_flow, studio_payout_ui, ui_shell, wine_compliance_engine_ui
from qrfacile_app.recycling_validation_ui import COMPONENTS

APP = Path(__file__).resolve().parents[1] / "qrfacile_app"
# legal_pages.py resta fuori: i testi legali li cambia solo il proprietario.
PAGINE = sorted(p.relative_to(APP).as_posix() for p in APP.rglob("*.py") if p.name != "legal_pages.py")


def parole(html):
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


def fonte(nome):
    return (APP / f"{nome}.py").read_text(encoding="utf-8")


def test_una_parola_sola_in_tutte_le_pagine():
    """Uscita, vino e commissioni: nessuna pagina usa ancora il nome vecchio."""
    assert len(PAGINE) > 100
    trovate = [(nome, parola) for nome in PAGINE for parola in ("Logout", "etichetta/prodotto", "Bonus", ">Upload<")
               if parola in (APP / nome).read_text(encoding="utf-8")]
    assert trovate == []
    chi_esce = [nome for nome in PAGINE if '("/logout", "' in (APP / nome).read_text(encoding="utf-8")]
    assert len(chi_esce) > 15 and all('("/logout", "Esci")' in (APP / nome).read_text(encoding="utf-8") for nome in chi_esce)


@pytest.mark.parametrize("ruolo", ["winery", "studio", "admin"])
def test_nel_menu_il_vino_non_si_chiama_etichetta(ruolo):
    menu = ui_shell._sidebar(ruolo, "a@example.test", {"wine": 1, "generic": 1})
    voce, = re.findall(r'(?s)<a href="/app/new-wine-master".*?</a>', menu)
    assert parole(voce) == "🍷 Nuovo vino Prodotto" and "etichetta" not in menu.lower().replace("etichette", "")
    assert ("Commissioni" in menu) == (ruolo == "studio") and "Bonus" not in menu


def test_in_testata_e_in_evidenza_la_cantina():
    fuori = ui_shell._public_actions("")
    assert re.findall(r"class='btn btn-primary' href='([^']+)'>([^<]+)<", fuori) == [("/register-winery", "Registrati come Cantina")]
    assert "<a class='btn' href='/register-studio'>Registrati come Studio Grafico</a>" in fuori


@pytest.mark.parametrize("importo, scritto", [(0, "0,00€"), (120.78, "120,78€"), (210.5, "210,50€"), (1234.5, "1.234,50€")])
def test_importi_delle_commissioni_in_italiano(importo, scritto):
    assert studio_payout_ui._euro(importo) == scritto


@pytest.mark.parametrize("nome, scritto", [
    ("Cantina Rossi", "alla Cantina Rossi"), ("CANTINA ROSSI", "alla CANTINA ROSSI"), ("Cantina", "alla Cantina"),
    ("Podere Rossi", "alla cantina Podere Rossi"), ("Cantine Rossi", "alla cantina Cantine Rossi"),
    ("Cantinetta", "alla cantina Cantinetta"), ("Cantina-Rossi", "alla Cantina-Rossi"),
    ("Cantina\u00a0Rossi", "alla Cantina\u00a0Rossi"), ("Cantina\u2009Rossi", "alla Cantina\u2009Rossi"), ("", "alla cantina "), (None, "alla cantina ")])
def test_cantina_si_dice_una_volta(nome, scritto):
    assert f"alla {ui_shell.winery_word(nome)}{nome or ''}" == scritto


def test_il_dato_che_manca_ha_lo_stesso_nome_ovunque():
    problema, = guided_flow.publication_problems({}, ["riciclabilità"])
    assert problema["label"] == "riciclabilità"
    assert guided_flow.mandatory_missing([problema]) == ["Riciclabilità"]


def test_dettagli_tecnici_in_italiano():
    prove = {
        "wine_name": "Falanghina <b>", "extra_present": False, "energy_kj": None, "energy_kcal": "0", "component_count": 0, "missing_codes": [], "all_known_and_consistent": True,
        "missing_fields": ["fat", "salt"], "known_codes": ["GL 71"], "campo_nuovo": 3,
        "mismatches": [{"component": "closure", "code": "GL 71", "expected_components": "bottle, box, other"}],
        "custom_codes": [{"component": "other", "code": "X 9", "material": "bottle"}],
    }
    html = wine_compliance_engine_ui._evidence_html(prove)
    righe = dict(re.findall(r"<dt>(.*?)</dt><dd>(.*?)</dd>", html))
    assert righe == {
        "Nome del vino": "Falanghina &lt;b&gt;", "Ingredienti a testo libero": "No", "Energia (kJ)": "Manca", "Energia (kcal)": "0", "Componenti": "0", "Senza codice": "Nessuno",
        "Tutti riconosciuti e coerenti": "Sì", "Valori mancanti": "grassi, sale", "Codici riconosciuti": "GL 71", "Campo nuovo": "3",
        "Incongruenze": "Componente: tappo, Codice: GL 71, Componenti previsti: bottiglia, scatola, altro",
        "Codici personalizzati": "Componente: altro, Codice: X 9, Materiale: bottle",  # il materiale l'ha scritto la cantina
    }


def test_ogni_parte_dell_imballaggio_ha_un_nome_italiano():
    """Una parte nuova aggiunta al motore non deve comparire in inglese nei dettagli tecnici."""
    for parte in COMPONENTS:
        assert wine_compliance_engine_ui._proof_text("missing_codes", [parte]) not in (parte, ""), parte


def test_guida_e_profilo_senza_gergo():
    for parola in ("console partner", "Workspace", "workflow", "Quiet zone"):
        assert parola not in fonte("guide_pages"), parola
    assert guide_pages.router and "workspace" not in fonte("studio_settings_ui") and "Copie VM" not in fonte("pricing_ui")
    assert "Back export" not in fonte("premium_ui")


@pytest.mark.integration
@pytest.mark.parametrize("ruolo, di_chi", [
    ("winery", "tuoi QR vino"), ("studio", "QR vino della cantina"), ("collaborator", "QR vino della cantina"), ("admin", "QR vino della cantina")])
def test_il_nuovo_lotto_dice_di_chi_sono_i_qr(mondo, ruolo, di_chi):  # noqa: F811
    persona = mondo.mia["titolare"] if ruolo == "winery" else mondo.persona(ruolo)
    if ruolo in ("studio", "collaborator"):
        mondo.collega(persona, mondo.mia)
    testo = parole(whole(mondo, persona, f"/app/new-wine?winery_id={mondo.mia['id']}"))
    assert f"usa 1 dei {di_chi} (2 se scegli" in testo


@pytest.mark.integration
def test_la_pagina_del_nuovo_vino_parla_di_vino(mondo):  # noqa: F811
    html = whole(mondo, mondo.mia["titolare"], "/app/new-wine-master")
    assert "<title>QRFACILE · Nuovo vino</title>" in html and re.search(r'type="submit">Crea il vino</button>', html)
    principale = re.search(r"(?s)<main\b.*</main>", html)[0]
    assert "etichetta" not in parole(principale).lower() and 'name="name"' in principale
