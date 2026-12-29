"""Prove browser: Firefox parte senza la memoria dei moduli, che faceva perdere un clic ogni tanto."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace

spec = importlib.util.spec_from_file_location("g8_motori", Path(__file__).resolve().parent / "browser" / "g8_motori.py")
motori = importlib.util.module_from_spec(spec)
spec.loader.exec_module(motori)


def test_firefox_non_ricorda_i_testi_delle_prove_precedenti():
    chiesto = {}
    motori.avvia(SimpleNamespace(firefox=SimpleNamespace(launch=lambda **opzioni: chiesto.update(opzioni))), "firefox", "")
    assert chiesto["firefox_user_prefs"]["browser.formfill.enable"] is False
