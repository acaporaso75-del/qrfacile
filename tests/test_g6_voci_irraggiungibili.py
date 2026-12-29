"""Voci che certe pagine o certi ruoli non mostrano mai, con la prova sul codice.

Se una di queste diventa visibile la prova fallisce: da quel momento va premuta con il browser in quel ruolo.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from qrfacile_app import ui_shell, wine_flow_ui, wine_hub_ui
from qrfacile_app.main import app
from qrfacile_app.modules import switches
from qrfacile_app.modules.content_types.gallery import GalleryType
from qrfacile_app.modules.content_types.minipage import MiniPageType
from qrfacile_app.modules.content_types.training_quiz import TrainingQuizType
from qrfacile_app.services import collaboration_access

CODICE = Path(__file__).resolve().parents[1] / "qrfacile_app"
QUIZ = {"title": "Riciclo", "questions": [{"prompt": "Dove va il tappo?", "choices": ["Sughero", "Vetro", "Carta"], "correct": 1}]}


def chiamate(nome):
    """{file: [argomenti con nome]} di ogni chiamata a questa funzione."""
    usi = {}
    for file in CODICE.rglob("*.py"):
        for nodo in ast.walk(ast.parse(file.read_text(encoding="utf-8-sig"))):
            if isinstance(nodo, ast.Call) and getattr(nodo.func, "id", getattr(nodo.func, "attr", "")) == nome:
                usi.setdefault(file.name, []).append({k.arg: ast.unparse(k.value) for k in nodo.keywords})
    return usi


# ------------------------------------------------------------------ «Guarda» nella scheda del vino


@pytest.mark.parametrize("ruolo", ["winery", "admin"])
def test_cantina_e_amministratore_non_vedono_guarda(monkeypatch, ruolo):
    def nessun_database():
        raise AssertionError("per questi ruoli il permesso di modifica non dipende dai dati")

    monkeypatch.setattr(collaboration_access, "pg", nessun_database)
    modifica = wine_hub_ui._can_edit(7, {"id": 1, "role": ruolo})
    assert modifica is True
    html = wine_hub_ui._asset_card("front", None, 7, "Falanghina", modifica)
    assert ">Gestisci</a>" in html and "Guarda" not in html


def test_guarda_compare_a_chi_non_ha_il_permesso_di_modifica(monkeypatch):
    def negato(*_):
        raise HTTPException(403, "Accesso negato")

    monkeypatch.setattr(wine_flow_ui, "require_studio_wine_assignment", negato)
    html = wine_hub_ui._asset_card("back", None, 7, "Falanghina", wine_hub_ui._can_edit(7, {"id": 1, "role": "studio"}))
    assert ">Guarda</a>" in html and "Gestisci" not in html


def test_la_scheda_decide_sempre_con_il_permesso_vero():
    codice = ast.parse((CODICE / "wine_hub_ui.py").read_text(encoding="utf-8-sig"))
    ultimi = [ast.unparse(n.args[-1]) for n in ast.walk(codice) if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "_asset_card"]
    valori = [ast.unparse(n.value) for n in ast.walk(codice) if isinstance(n, ast.Assign) and ast.unparse(n.targets[0]) == "can_edit"]
    assert ultimi == ["can_edit"] * 2 and valori == ["_can_edit(int(wine_id), user)"]


# ------------------------------------------------------------------ anteprime private e pagine pubbliche


@pytest.mark.parametrize("percorso", ["/app/link/1/preview", "/app/link/1/preview/gallery", "/app/quiz/1/preview"])
def test_le_anteprime_non_si_aprono_senza_accesso(monkeypatch, percorso):
    """«Torna alla bozza» e il quiz di prova non esistono per il visitatore."""
    monkeypatch.setattr(switches, "is_enabled", lambda _chiave: True)
    risposta = TestClient(app).get(percorso, follow_redirects=False)
    assert risposta.status_code in (302, 303, 307) and risposta.headers["location"].startswith("/login")


def test_il_quiz_del_visitatore_invia_alla_pagina_pubblica():
    quiz = TrainingQuizType()
    pubblica = quiz.public_response(QUIZ, slug="abc").body.decode()
    prova = quiz.preview_response(QUIZ, submit_href="/app/quiz/7/preview", return_href="/app/quiz/7").body.decode()
    assert pubblica.count("<form") == prova.count("<form") == 1
    assert '<form method="post" action="/q/abc">' in pubblica and '<form method="post" action="/app/quiz/7/preview">' in prova


@pytest.mark.parametrize("tipo, contenuto", [
    (MiniPageType(), {"title": "Bar", "text": "", "buttons": []}),
    (GalleryType(), {"title": "Sala", "text": "", "images": [], "videos": ["https://example.test/v"]}),
])
def test_bozza_e_pagina_pubblica_hanno_ognuna_il_suo_link(tipo, contenuto):
    bozza = tipo.draft_response(contenuto, qr_item_id=7).body.decode()
    pubblica = tipo.public_response(contenuto, slug="abc").body.decode()
    assert '<footer><a href="/app/link/7">Torna alla bozza</a></footer>' in bozza and "Segnala contenuto" not in bozza
    assert '<a href="/segnala/abc">Segnala contenuto</a></footer>' in pubblica and "Torna alla bozza" not in pubblica


def test_segnala_contenuto_di_page_py_e_solo_nei_qr_link():
    """Quiz, menu, programma e conferma di partecipazione usano la stessa cornice senza codice del QR: nessun link."""
    con_codice = {file for file, usi in chiamate("public_page").items() if any("slug" in u for u in usi)}
    assert con_codice == {"event.py", "gallery.py", "wifi.py"}
    assert "Segnala contenuto" not in TrainingQuizType().public_response(QUIZ, slug="abc").body.decode()


def test_torna_alla_bozza_di_page_py_porta_a_un_qr_link_solo_dalla_galleria():
    verso_link = {file for file, usi in chiamate("draft_preview_page").items() if any("/app/link/" in u["return_href"] for u in usi)}
    assert verso_link == {"gallery.py"}


# ------------------------------------------------------------------ salto al contenuto delle pagine con il menu


def test_senza_ruolo_la_pagina_e_sempre_quella_pubblica():
    """Il salto delle pagine con il menu laterale (page_app) esiste solo quando page() riceve il ruolo di chi e' entrato."""
    assert {file: len(usi) for file, usi in chiamate("page_app").items()} == {"ui_shell.py": 1}
    ospite, entrato = (ui_shell.page("Titolo", "Sotto", "<p>Testo</p>", role=ruolo) for ruolo in ("", "winery"))
    assert '<main class="publicMain" id="main-content"' in ospite and 'id="menu"' not in ospite
    assert '<main class="content" id="main-content"' in entrato and 'id="menu"' in entrato


def test_le_pagine_con_un_ruolo_scritto_nel_codice_chiedono_l_accesso(monkeypatch):
    """Dove il ruolo non viene dalla persona entrata ma e' una parola fissa, il visitatore viene mandato all'accesso."""
    monkeypatch.setattr(switches, "is_enabled", lambda _chiave: True)
    fissi = {file for file, usi in chiamate("page").items() if any(u.get("role", "").startswith("'") for u in usi)}
    percorsi = {n.args[0].value for file in CODICE.rglob("*.py") if file.name in fissi
                for n in ast.walk(ast.parse(file.read_text(encoding="utf-8-sig")))
                if isinstance(n, ast.Call) and ast.unparse(n.func) == "router.get" and isinstance(n.args[0], ast.Constant)}
    assert {"/admin", "/admin/credits", "/admin/modules", "/admin/shield", "/studio/commissions"} <= percorsi, percorsi
    ospite, aperti = TestClient(app), {}
    for percorso in sorted(percorsi):
        risposta = ospite.get(re.sub(r"\{[^}]*\}", "1", percorso), follow_redirects=False)
        if risposta.status_code not in (302, 303, 307) or not risposta.headers["location"].startswith("/login"):
            aperti[percorso] = 'id="menu"' in risposta.text
    # La segnalazione e' pubblica e ha una cornice sua; Shield, quando e' spento, risponde che la pagina non esiste.
    assert set(aperti) <= {"/segnala/{slug}", "/admin/shield", "/admin/shield/wine"} and not any(aperti.values()), aperti
