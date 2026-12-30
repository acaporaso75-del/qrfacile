"""Uscita dall'account: si esce solo con l'invio del modulo; la visita della pagina chiede conferma."""

import re
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from qrfacile_app import auth_core, auth_routes, marketing_ui, ui_layout, ui_shell
from qrfacile_app.auth_core import COOKIE

ROOT = Path(__file__).resolve().parents[1]
SITO = "https://app.example.test"
MODULO = re.compile(r'<form [^>]*method="post"[^>]*action="/logout"[^>]*>\s*<button [^>]*type="submit"[^>]*>([^<]+)</button>\s*</form>')


@pytest.fixture
def chiuse(monkeypatch):
    chiuse = []
    monkeypatch.setattr(auth_routes, "_delete_session", chiuse.append)
    return chiuse


@pytest.fixture
def client(chiuse):
    app = FastAPI()
    app.include_router(auth_routes.router)
    client = TestClient(app, base_url=SITO, follow_redirects=False)
    client.cookies.set(COOKIE, "sessione-finta")
    return client


def test_la_visita_chiede_conferma_e_non_chiude_la_sessione(client, chiuse, monkeypatch):
    # Un cookie da solo non identifica una sessione attiva.
    monkeypatch.setattr(auth_core, "_session_user_id", lambda token: 7 if token == "sessione-finta" else None)
    monkeypatch.setattr(auth_core, "_load_user", lambda uid: {"id": uid, "role": "winery", "email": "test@example.test"})
    risposta = client.get("/logout")
    assert risposta.status_code == 200
    assert chiuse == [] and "set-cookie" not in risposta.headers
    assert risposta.headers["cache-control"] == "no-store"
    assert "Vuoi uscire dal tuo account?" in risposta.text
    assert MODULO.findall(risposta.text) == ["Esci dall’account"]


def test_la_visita_con_sessione_scaduta_non_offre_di_uscire(client, chiuse, monkeypatch):
    monkeypatch.setattr(auth_core, "_session_user_id", lambda token: None)
    risposta = client.get("/logout")
    assert risposta.status_code == 200 and risposta.headers["cache-control"] == "no-store"
    assert chiuse == [] and "set-cookie" not in risposta.headers
    assert "Non c’è un accesso attivo" in risposta.text and 'href="/login"' in risposta.text
    assert not MODULO.findall(risposta.text)


def test_la_visita_con_cookie_e_database_non_disponibile_permette_di_uscire(client, chiuse, monkeypatch):
    def non_disponibile(token):
        raise ConnectionError("database di prova non disponibile")

    monkeypatch.setattr(auth_core, "_session_user_id", non_disponibile)
    risposta = client.get("/logout")
    assert risposta.status_code == 200 and risposta.headers["cache-control"] == "no-store"
    assert chiuse == [] and "set-cookie" not in risposta.headers
    assert MODULO.findall(risposta.text) == ["Esci dall’account"]


def test_l_invio_del_modulo_chiude_la_sessione(client, chiuse):
    risposta = client.post("/logout", headers={"origin": SITO})
    assert (risposta.status_code, risposta.headers["location"]) == (303, "/login")
    assert chiuse == ["sessione-finta"]
    assert f'{COOKIE}=""; ' in risposta.headers["set-cookie"] and "Max-Age=0" in risposta.headers["set-cookie"]


def test_si_esce_anche_quando_il_browser_non_ha_piu_la_sessione(client, chiuse):
    client.cookies.clear()
    risposta = client.post("/logout", headers={"referer": f"{SITO}/app/start"})
    assert (risposta.status_code, risposta.headers["location"]) == (303, "/login")


@pytest.mark.parametrize("intestazioni", [
    {}, {"origin": "null"}, {"origin": "https://altro.example.test"}, {"referer": "https://altro.example.test/logout"},
])
def test_un_invio_che_non_parte_dal_sito_non_cambia_nulla(client, chiuse, intestazioni):
    risposta = client.post("/logout", headers=intestazioni)
    assert risposta.status_code == 403
    assert chiuse == [] and "set-cookie" not in risposta.headers


def test_i_punti_comuni_usano_il_modulo_di_uscita():
    azioni = ui_shell.top_actions(("/app/start", "Menu"), ("/logout", "Esci"))
    assert "<a class='btn' href='/app/start'>Menu</a>" in azioni
    assert MODULO.findall(azioni) == ["Esci"]
    assert MODULO.findall(ui_shell._sidebar("winery", "a@example.test", {"wine": 1, "generic": 1})) == ["Esci"]
    assert MODULO.findall(ui_layout.error_page(403, "Accesso", "Non disponibile")) == ["Esci"]


def test_nessuna_pagina_collega_l_uscita_con_un_link():
    collegamento = re.compile(r"""href=\\?["']/logout""")
    pagine = [f for cartella in ("qrfacile_app", "templates", "static") for f in (ROOT / cartella).rglob("*")
              if f.suffix in (".py", ".html", ".js")]
    assert {".py", ".html", ".js"} == {f.suffix for f in pagine}
    assert [f.name for f in pagine if collegamento.search(f.read_text(encoding="utf-8"))] == []
    assert MODULO.findall((ROOT / "templates/app_dashboard.html").read_text(encoding="utf-8")) == ["Esci"]


def test_dalle_pagine_private_di_marketing_il_browser_dice_da_dove_parte_l_uscita():
    """Con no-referrer il browser nasconde l'origine anche al sito stesso, e l'uscita verrebbe rifiutata."""
    privata = marketing_ui.admin({"email": "a@example.test", "role": "winery"}, "")
    assert MODULO.findall(privata.body.decode()) == ["Esci"]
    assert privata.headers["referrer-policy"] == "same-origin"  # agli altri siti non arriva nulla
    assert privata.headers["cache-control"] == "no-store" and privata.headers["x-robots-tag"] == "noindex, nofollow"


@pytest.mark.parametrize("anteprima", [False, True])
def test_le_pagine_pubbliche_di_marketing_non_dicono_da_dove_si_arriva(anteprima):
    pagina = marketing_ui.landing(marketing_ui.clean({"brand": "Prova", "title": "Prova"}), preview=anteprima)
    assert pagina.headers["referrer-policy"] == "no-referrer"
    assert "/logout" not in pagina.body.decode()
