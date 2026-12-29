"""Etichette e collegamenti che il codice sa scrivere ma che nessuna pagina mostra, con la prova del perche'.

Se un listino, una pagina o un modulo cambia e una di queste voci diventa visibile, la prova fallisce:
da quel momento la voce va premuta con il browser.
"""
from __future__ import annotations

import ast
import asyncio
import re
from html import unescape
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.requests import Request

from qrfacile_app import billing_ui, paypal_ui, pricing_config, pricing_ui, retro_ui
from qrfacile_app.checkout_ui import paypal_checkout_form
from qrfacile_app.main import app
from qrfacile_app.modules import private_editor, switches
from qrfacile_app.modules.content_types.base import ContentError
from qrfacile_app.modules.events.qr_workflow import EDITOR as EVENTI
from qrfacile_app.modules.menu.app_ui import EDITOR as MENU
from qrfacile_app.modules.quiz.qr_workflow import EDITOR as QUIZ
from qrfacile_app.modules.warehouse.qr_workflow import EDITOR as MAGAZZINO

CODICE = Path(__file__).resolve().parents[1] / "qrfacile_app"
PULSANTE = re.compile(r"<button\b([^>]*\bdata-paypal-submit\b[^>]*)>(.*?)</button>", re.S)
MODULI = {"menu": MENU, "events": EVENTI, "quiz": QUIZ, "warehouse": MAGAZZINO}


def richiesta(percorso, entrato):
    intestazioni = [(b"host", b"127.0.0.1:8000")] + ([(b"cookie", b"session_token=prova")] if entrato else [])
    return Request({"type": "http", "method": "GET", "scheme": "http", "path": percorso, "query_string": b"",
                    "headers": intestazioni, "server": ("127.0.0.1", 8000), "client": ("prova", 1), "app": app})


def pulsanti(html):
    """[(etichetta, spento)] dei pulsanti di pagamento."""
    return [(" ".join(unescape(testo).split()), " disabled" in attributi) for attributi, testo in PULSANTE.findall(html)]


@pytest.fixture(params=["sandbox", "live"])
def vendita(request, monkeypatch):
    monkeypatch.setenv("PAYPAL_MODE", request.param)
    monkeypatch.setattr(switches, "is_enabled", lambda _chiave: True)
    return request.param


# ------------------------------------------------------------------ checkout_ui.py: 14 etichette, 5 visibili


def test_il_modulo_di_pagamento_e_usato_solo_da_tre_pagine():
    usi = {}
    for file in CODICE.rglob("*.py"):
        for nodo in ast.walk(ast.parse(file.read_text(encoding="utf-8-sig"))):
            if isinstance(nodo, ast.Call) and getattr(nodo.func, "id", getattr(nodo.func, "attr", "")) == "paypal_checkout_form":
                usi.setdefault(file.name, []).append({k.arg: ast.unparse(k.value) for k in nodo.keywords})
    assert {nome: len(x) for nome, x in usi.items()} == {"billing_ui.py": 1, "pricing_ui.py": 1, "studio_area.py": 1}
    (crediti,), (prezzi,), (studio,) = usi["billing_ui.py"], usi["pricing_ui.py"], usi["studio_area.py"]
    # Crediti: etichette di base. Prezzi: sempre "Acquista", mai spento. Studio: solo il vecchio pacchetto spento.
    assert not {"button_label", "disabled_label"} & set(crediti)
    assert prezzi["button_label"] == "'Acquista'" and not {"disabled", "disabled_label"} & set(prezzi)
    assert (studio["disabled"], studio["disabled_label"]) == ("True", "'Vecchio pacchetto non acquistabile online'")


@pytest.mark.parametrize("entrato", [False, True])
def test_la_pagina_prezzi_mostra_solo_acquista(vendita, monkeypatch, entrato):
    monkeypatch.setattr(paypal_ui, "PAYPAL_WEBHOOK_ID", "prova")  # in vendita reale il pagamento vende solo se e' configurato
    html = pricing_ui.pricing_page(richiesta("/pricing", entrato)).body.decode()
    assert pulsanti(html) == [("Acquista", False)] * len(pricing_config.QR_PACKS)
    assert html.count('action="/login"') == (0 if entrato else 3)
    assert html.count('action="/paypal/start"') == (3 if entrato else 0)


@pytest.mark.parametrize("percorso", ["/app/billing", "/studio/winery/1"])
def test_crediti_e_studio_non_si_aprono_senza_accesso(percorso):
    """Quindi il modulo che manda a /login compare solo nella pagina dei prezzi."""
    risposta = TestClient(app).get(percorso, follow_redirects=False)
    assert risposta.status_code in (302, 303, 307) and risposta.headers["location"].startswith("/login")
    assert "data-paypal-submit" not in risposta.text


def test_la_pagina_crediti_mostra_solo_pulsanti_accesi(vendita):
    visibili = [(k, v) for k, v in pricing_config.list_billing_packs() if not v.get("hidden_in_billing") and k != "unlimited"]
    schede = {k: pulsanti(billing_ui._pack_card(richiesta("/app/billing", True), k, v)) for k, v in visibili}
    link = "Ordine con obbligo di pagare · 29€" if vendita == "live" else "Acquista ora"
    assert schede.pop("generic_10") == [(link, False)]
    assert len(schede) == 6 and all(x == [("Acquista ora", False)] for x in schede.values())


def test_l_ordine_con_obbligo_di_pagare_ha_un_prezzo_intero(monkeypatch):
    """Con il listino attuale non puo' comparire ne' "Su richiesta" ne' un prezzo con i centesimi."""
    monkeypatch.setenv("PAYPAL_MODE", "live")
    prezzo = pricing_config.get_purchase_pack("generic_10")["amount_cents"]
    assert prezzo and prezzo % 100 == 0
    etichette = {k: pulsanti(paypal_checkout_form(richiesta("/app/billing", True), pack=k)) for k, _ in pricing_config.list_billing_packs()}
    assert {k for k, ((testo, _),) in etichette.items() if testo.startswith("Ordine")} == {"generic_10"}


# ------------------------------------------------------------------ private_editor.py


@pytest.fixture
def senza_archivio(monkeypatch):
    """Le pagine dei moduli senza database: accesso gia' fatto e collegamento alla grafica AI vuoto."""
    monkeypatch.setattr(switches, "is_enabled", lambda _chiave: True)
    monkeypatch.setattr(private_editor, "require_any_role", lambda *_: {"id": 1, "role": "winery", "email": "prova@example.test"})
    monkeypatch.setattr(private_editor, "resume_link", lambda _modulo: "")


@pytest.mark.parametrize("modulo", MODULI)
def test_una_scheda_nuova_non_e_mai_pubblicata(senza_archivio, monkeypatch, modulo):
    """All'indirizzo /new il pulsante e' sempre "Salva la bozza", anche dopo un errore."""
    editor = MODULI[modulo]
    percorso = f"/app/{modulo}/new"

    async def campi(*_args, **_kwargs):
        return {}

    def rifiuta(*_args, **_kwargs):
        raise ContentError("Campo mancante")

    monkeypatch.setattr(private_editor, "checked_fields", campi)
    monkeypatch.setattr(type(editor.content), "parse", rifiuta)
    aperta = editor.new_get(richiesta(percorso, True))
    con_errore = asyncio.run(editor.new_post(richiesta(percorso, True)))
    assert (aperta.status_code, con_errore.status_code) == (200, 422)
    for risposta in (aperta, con_errore):
        html = risposta.body.decode()
        assert f'action="{percorso}"' in html and "Salva la bozza" in html
        assert "Salva le modifiche" not in html and "Inviti, conferme e preferenze" not in html


@pytest.mark.parametrize("modulo", MODULI)
def test_modifiche_e_inviti_dopo_la_pubblicazione(senza_archivio, monkeypatch, modulo):
    """Il quiz pubblicato e' di sola lettura; gli inviti sono solo del programma di un evento."""
    editor = MODULI[modulo]
    monkeypatch.setattr(type(editor.content), "is_complete", lambda *_: True)
    monkeypatch.setattr(type(editor.content), "editor_html", lambda *_: "")
    monkeypatch.setattr(editor, "detail_actions", lambda *_: "azioni del QR")
    html = editor._editor(richiesta(f"/app/{modulo}/7", True), {"id": 1, "role": "winery"}, {"title": "Prova", "invites": True},
                          draft_id=7, slug="ABCD2345", published=True).body.decode()
    assert "azioni del QR" in html
    assert ("Salva le modifiche" in html) == (modulo != "quiz")
    assert (f'href="/app/{modulo}/7/invites"' in html) == (modulo == "events")
    assert html.count("/invites") == (1 if modulo == "events" else 0)


# ------------------------------------------------------------------ retro_ui.py


@pytest.mark.parametrize("bevanda", retro_ui.BEVERAGES)
def test_la_guida_non_offre_la_bozza_pdf(bevanda):
    """La bozza si scarica solo dal proprio lotto: nella guida il pulsante non c'e' e l'indirizzo non esiste."""
    guida = FastAPI()  # l'app accende queste pagine solo con la stampa GS1
    guida.include_router(retro_ui.router)
    cliente = TestClient(guida)
    pagina = cliente.get("/guide/retroetichetta", params={"bevanda": bevanda})
    assert pagina.status_code == 200 and 'class="retro-controls"' in pagina.text
    assert "Scarica bozza PDF" not in pagina.text and "bozza.pdf" not in pagina.text
    assert cliente.get("/guide/retroetichetta/bozza.pdf", params={"stile": "avorio"}).status_code == 404
