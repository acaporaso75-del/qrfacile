"""Prove browser con piu' motori: scelta del motore ed esiti che non entrano nella matrice dei pulsanti."""
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

RADICE = Path(__file__).resolve().parents[1]


def carica(nome, percorso):
    spec = importlib.util.spec_from_file_location(nome, RADICE / percorso)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


motori = carica("g8_motori", "tests/browser/g8_motori.py")


def test_senza_variabile_resta_chromium():
    assert motori.motore_scelto({}) == "chromium"
    assert motori.file_esiti("chromium") == "results.json"


@pytest.mark.parametrize("sbagliato", ["", "safari", "Firefox"])
def test_un_motore_sconosciuto_e_un_errore(sbagliato):
    with pytest.raises(ValueError):
        motori.motore_scelto({"PROVE_MOTORE": sbagliato})


@pytest.mark.parametrize("motore", ["firefox", "webkit"])
def test_un_motore_che_manca_non_viene_sostituito(motore):
    def assente(**_opzioni):
        raise RuntimeError("Executable doesn't exist")

    def vietato(**_opzioni):
        raise AssertionError("ha ripiegato su Chromium")

    finto = SimpleNamespace(chromium=SimpleNamespace(launch=vietato), **{motore: SimpleNamespace(launch=assente)})
    with pytest.raises(RuntimeError):
        motori.avvia(finto, motore, "")
    with pytest.raises(AssertionError):
        motori.controlla_motore(SimpleNamespace(browser_type=SimpleNamespace(name="chromium")), motore)


@pytest.mark.parametrize("motore", ["firefox", "webkit"])
def test_la_matrice_non_legge_gli_esiti_degli_altri_motori(motore, tmp_path, monkeypatch, capsys):
    matrice = carica("build_button_matrix_g8", "scripts/build_button_matrix.py")
    monkeypatch.setattr(matrice, "carica_rotte", lambda *_a: ([], []))
    monkeypatch.setattr(matrice, "costruisci", lambda *_a: {})
    monkeypatch.setattr(matrice.Progetto, "da_cartella", lambda *_a: None)
    esiti = tmp_path / "esiti" / f"motore-{motore}-ruoli"
    esiti.mkdir(parents=True)
    (esiti / motori.file_esiti(motore)).write_text(json.dumps({"commit": "", "controlli": []}), encoding="utf-8")
    argomenti = [str(tmp_path / "MATRICE"), "--esiti", str(tmp_path / "esiti"), "--giro", "https://github.com/a/b/actions/runs/1"]
    with pytest.raises(SystemExit):
        matrice.main(argomenti)
    assert "nessun results.json trovato" in capsys.readouterr().err
