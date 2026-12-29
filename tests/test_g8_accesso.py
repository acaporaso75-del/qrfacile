"""Uscita da un invito aperto con l'account sbagliato e registrazione dalla pagina di accesso: l'invito non si perde.

Si torna solo a pagine scritte nell'elenco del server: nulla di ciò che arriva dalla richiesta diventa un indirizzo.
"""
import re

import pytest

from qrfacile_app import auth_routes
from qrfacile_app.auth_core import COOKIE
from tests.test_g6_sito_accesso import SITO, browser, stato, utente  # noqa: F401 - fixture compresa
from tests.test_g7_inviti import DESTINATARIO, apri

INVITO = "/app/invite/resume"
USCITA = re.compile(r'<form\b[^>]*method="post"[^>]*action="/logout"[^>]*>(.*?)</form>', re.S)
CAMPO = re.compile(r'<input type="hidden" name="([^"]*)" value="([^"]*)">')
ESTERNI = ("https://altrove.example.test/", "//altrove.example.test", "/\\altrove.example.test", "javascript:alert(1)", "/%2faltrove.example.test")


def esci(monkeypatch, campi, intestazioni=None):
    chiuse = []
    monkeypatch.setattr(auth_routes, "_delete_session", chiuse.append)
    risposta = browser("buona").post("/logout", data=campi, headers={"origin": SITO} if intestazioni is None else intestazioni)
    return risposta, chiuse


# --- uscita dall'invito -----------------------------------------------------------------------


@pytest.mark.parametrize("ruolo", ["winery", "studio", "collaborator", "admin", "business"])
def test_l_uscita_dall_invito_funziona_senza_script(stato, monkeypatch, ruolo):  # noqa: F811
    """Si invia il modulo così come sta scritto nella pagina: è il server a riportare all'invito."""
    pagina = apri(monkeypatch, ruolo, DESTINATARIO).body.decode()
    (modulo,) = USCITA.findall(pagina)
    assert "Esci da questo account</button>" in modulo
    assert "fetch(" not in pagina and "location.assign" not in pagina
    risposta, chiuse = esci(monkeypatch, dict(CAMPO.findall(modulo)))
    assert (risposta.status_code, risposta.headers["location"]) == (303, f"/login?next={INVITO}")
    assert chiuse == ["buona"] and f'{COOKIE}=""' in risposta.headers["set-cookie"]
    assert "invite_resume" not in risposta.headers["set-cookie"]  # il ricordo dell'invito resta


@pytest.mark.parametrize("ritorno", ["", "altro", "INVITO", " invito", "invito/", INVITO, f"/login?next={INVITO}", "/app/billing", *ESTERNI])
def test_un_ritorno_fuori_elenco_porta_alla_pagina_di_accesso(stato, monkeypatch, ritorno):  # noqa: F811
    risposta, chiuse = esci(monkeypatch, {"ritorno": ritorno, "next": ritorno})
    assert (risposta.status_code, risposta.headers["location"]) == (303, "/login")
    assert chiuse == ["buona"]


@pytest.mark.parametrize("intestazioni", [{}, {"origin": "null"}, {"origin": "https://altro.example.test"}, {"referer": "https://altro.example.test/logout"}])
def test_il_ritorno_non_scavalca_il_controllo_di_origine(stato, monkeypatch, intestazioni):  # noqa: F811
    risposta, chiuse = esci(monkeypatch, {"ritorno": "invito"}, intestazioni)
    assert risposta.status_code == 403 and chiuse == [] and "set-cookie" not in risposta.headers


# --- registrazione dalla pagina di accesso ----------------------------------------------------


def registrazioni(html):
    return re.findall(r"""href=["'](/register-(?:winery|studio)[^"']*)["']""", html)


@pytest.mark.parametrize("aperto", [INVITO, "/app/invite/studio/accept/abc_DEF-123", "/app/invite/winery/accept/abc_DEF-123"])
@pytest.mark.parametrize("sessione, prima", [("", ""), ("", "expired=1&"), ("buona", "created=1&")])
def test_chi_si_registra_dall_accesso_conserva_l_invito(stato, sessione, prima, aperto):  # noqa: F811
    stato.utente = utente()
    risposta = browser(sessione).get(f"/login?{prima}next={aperto}")
    assert risposta.status_code == 200
    # in testata e nella pagina; la registrazione conserva il ritorno fino al primo accesso
    assert sorted(registrazioni(risposta.text)) == sorted([f"/register-{chi}?next={aperto}" for chi in ("winery", "studio")] * 2)
    modulo = browser().get(f"/register-studio?next={aperto}").text
    assert f'name="next" value="{aperto}"' in modulo


def test_l_invito_resta_anche_dopo_un_accesso_rifiutato(stato, monkeypatch):  # noqa: F811
    monkeypatch.setattr(auth_routes, "_login_rate_limited", lambda *_a: True)
    risposta = browser().post("/login", data={"email": "altra@example.test", "password": "x", "next": INVITO}, headers={"origin": SITO})
    assert set(registrazioni(risposta.text)) == {f"/register-{chi}?next={INVITO}" for chi in ("winery", "studio")}


@pytest.mark.parametrize("chiesta", ["", "/app/billing", "/app/invitations", "/app/invite/altro/accept/abc", f"{INVITO}/altro", f"{INVITO}?x=1",
                                     '/app/invite/studio/accept/"><b>x', "/app/invite/studio/accept/a/../../x", *ESTERNI])
def test_ogni_altra_pagina_non_passa_alla_registrazione(stato, chiesta):  # noqa: F811
    risposta = browser().get("/login", params={"next": chiesta})
    assert risposta.status_code == 200
    assert sorted(registrazioni(risposta.text)) == ["/register-studio"] * 2 + ["/register-winery"] * 2
