"""Parti comuni alle prove g4_ai: impostazioni, nomi scritti a mano e lettura delle bozze. L'AI e' sempre finta e locale."""
from __future__ import annotations

from pathlib import Path

VARIABILI = {"PYTHONPATH": str(Path(__file__).resolve().parent / "avvio_g4_ai"), "PROVE_PIANI": "anteprima",
             "PROVE_GRAFICA": "1", "QRFACILE_AI_BINDINGS": "1"}

# Nome mostrato nel menu dei moduli e nel titolo della pagina.
NOMI = {"wine": "Wine", "link": "Link", "marketing": "Marketing", "vcard": "Biglietti", "menu": "Menù", "events": "Eventi",
        "quiz": "Quiz", "warehouse": "Magazzino"}
STILI = ("Editoriale", "Manifesto", "Essenziale")
PROPOSTE = ("Atelier", "Officina", "Riviera")
SCEGLI = "Scegli questa grafica →"


def bozze(db, account, modulo="link"):
    """Tutte le versioni salvate da questo account, dalla piu' vecchia."""
    return db.execute("SELECT * FROM ai_studio_designs WHERE owner_id=%s AND module=%s ORDER BY id", (account["id"], modulo)).fetchall()


def qr_di_prova(db, account, modulo="link"):
    return db.execute("SELECT * FROM ai_studio_trials WHERE owner_id=%s AND module=%s", (account["id"], modulo)).fetchall()
