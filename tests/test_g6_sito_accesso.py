"""Chi è già entrato: nel sito trova il pulsante verso la sua area e la pagina di accesso ve lo porta."""
import re
from contextlib import nullcontext
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient

from qrfacile_app import auth_core, auth_routes, email_verification_ui
from qrfacile_app.auth_core import COOKIE
from qrfacile_app.main import app
from qrfacile_app.modules import switches

SITO = "https://testserver"
AREE = {"winery": "/app/dashboard", "studio": "/app/start", "collaborator": "/app/start", "business": "/app/start",
        "admin": "/app/start"}
VETRINE = ("/", "/link", "/menu", "/quiz", "/warehouse", "/events")  # /wine ha «Apri QRFacile Wine» per tutti: test_g8_allinea.py
ACCEDI = 'href="/login">Accedi</a>'
AREA = "La tua area"


@pytest.fixture
def stato(monkeypatch):
    """Sessioni e utenti finti al posto del database: una sola sessione buona, «buona»."""
    stato = SimpleNamespace(utente=None, ultimo=None, accesi=set())

    class Cursore:
        def execute(self, *_a):
            pass

        def fetchone(self):
            return {"last_module": stato.ultimo}

    connessione = SimpleNamespace(cursor=lambda **_k: nullcontext(Cursore()), commit=lambda: None)
    monkeypatch.setattr(auth_core, "_session_user_id", lambda token: 7 if token == "buona" else None)
    monkeypatch.setattr(auth_core, "_load_user", lambda _uid: stato.utente)
    monkeypatch.setattr(auth_routes, "pg", lambda: nullcontext(connessione))
    monkeypatch.setattr(auth_routes, "_delete_session", lambda _token: None)
    # La pagina consulta would_wait prima di is_enabled. Anche la cache fa parte dello stato simulato.
    monkeypatch.setattr(switches, "_cache", {})
    monkeypatch.setattr(switches, "is_enabled", lambda chiave: chiave in stato.accesi)
    return stato


def utente(ruolo="winery", **altro):
    return {"id": 7, "email": "ada@example.test", "role": ruolo, "email_verified": 1, "email_verification_required": True, **altro}


def browser(sessione=""):
    client = TestClient(app, base_url=SITO, follow_redirects=False)
    if sessione:
        client.cookies.set(COOKIE, sessione)
    return client


def area_proposta(risposta):
    """/login senza una pagina chiesta: dice quale account è aperto e propone la sua area, senza rimandare altrove."""
    assert risposta.status_code == 200 and 'action="/login"' not in risposta.text
    assert "no-store" in risposta.headers["cache-control"] and "Sei già collegato" in risposta.text
    (area,) = re.findall(r'href="([^"]*)">Vai alla tua area</a>', risposta.text)
    return area


def arrivo(risposta):
    assert risposta.status_code == 303, risposta.status_code
    assert "no-store" in risposta.headers["cache-control"]
    return risposta.headers["location"]


# --- pagina di accesso ------------------------------------------------------------------------


@pytest.mark.parametrize("ruolo, area", AREE.items())
def test_l_accesso_propone_a_chi_e_entrato_la_sua_area(stato, ruolo, area):
    stato.utente = utente(ruolo)
    assert area_proposta(browser("buona").get("/login")) == area
    assert area_proposta(browser("buona").get("/login?expired=1")) == area


@pytest.mark.parametrize("ruolo, acceso, area", [
    ("winery", True, "/app/link"), ("winery", False, "/app/dashboard"), ("business", False, "/app/start"), ("admin", False, "/app/link")])
def test_vale_l_ultimo_modulo_usato_se_e_acceso(stato, ruolo, acceso, area):
    stato.utente, stato.ultimo, stato.accesi = utente(ruolo), "link", {"link"} if acceso else set()
    assert area_proposta(browser("buona").get("/login")) == area


def test_la_pagina_chiesta_vale_solo_se_e_di_questo_sito(stato):
    stato.utente = utente()
    assert arrivo(browser("buona").get("/login", params={"next": "/app/billing?da=1"})) == "/app/billing?da=1"
    for esterna in ("https://altrove.example.test/", "//altrove.example.test", "/\\altrove.example.test", "javascript:alert(1)",
                    "/%2faltrove.example.test", "app/billing"):
        assert area_proposta(browser("buona").get("/login", params={"next": esterna})) == "/app/dashboard", esterna


@pytest.mark.parametrize("prossima", ["/login", "/login/", "/login?expired=1", "/login?next=/login", "/login#x"])
def test_la_pagina_di_accesso_non_rimanda_a_se_stessa(stato, prossima):
    stato.utente = utente()
    assert area_proposta(browser("buona").get("/login", params={"next": prossima})) == "/app/dashboard"


@pytest.mark.parametrize("ruolo", AREE)
def test_chi_deve_verificare_l_email_va_alla_verifica(stato, ruolo):
    stato.utente = utente(ruolo, email_verified=0)
    client = browser("buona")
    indirizzo = arrivo(client.get("/login", params={"next": "/app/billing"}))
    if ruolo == "admin":
        assert indirizzo == "/app/billing"
        return
    parti = urlsplit(indirizzo)
    assert (parti.path, parse_qs(parti.query)) == ("/verify-email-required", {"next": ["/app/billing"]})
    pagina = client.get(indirizzo)
    assert pagina.status_code == 200 and 'action="/logout"' in pagina.text


@pytest.mark.parametrize("sessione, esiste", [("", True), ("scaduta", True), ("buona", False)], ids=["visitatore", "scaduta", "senza-utente"])
def test_chi_non_e_entrato_vede_il_modulo(stato, sessione, esiste):
    stato.utente = utente() if esiste else None
    risposta = browser(sessione).get("/login?next=/app/billing&expired=1")
    assert risposta.status_code == 200
    assert 'action="/login"' in risposta.text and 'name="next" value="/app/billing"' in risposta.text
    assert "La sessione è scaduta. Accedi di nuovo." in risposta.text
    assert "no-store" in risposta.headers["cache-control"]


@pytest.mark.parametrize("richiesta, messaggio", [("created=1", "Account creato."), ("reset=1", "Password aggiornata.")])
def test_i_messaggi_per_un_altro_account_restano_visibili(stato, richiesta, messaggio):
    """Chi è entrato può creare un secondo account o cambiarne la password, e poi accedere con quello."""
    stato.utente = utente()
    risposta = browser("buona").get(f"/login?{richiesta}")
    assert risposta.status_code == 200
    assert messaggio in risposta.text and 'action="/login"' in risposta.text


def test_un_accesso_rifiutato_mostra_l_errore_anche_con_una_sessione_aperta(stato, monkeypatch):
    stato.utente = utente()
    monkeypatch.setattr(auth_routes, "_login_rate_limited", lambda *_a: True)
    risposta = browser("buona").post("/login", data={"email": "altra@example.test", "password": "x"}, headers={"origin": SITO})
    assert risposta.status_code == 200
    assert "Riprova tra 15 minuti" in risposta.text and 'action="/login"' in risposta.text


def test_dopo_l_uscita_si_vede_il_modulo(stato):
    stato.utente, client = utente(), browser()
    client.headers["cookie"] = f"{COOKIE}=buona"
    risposta = client.post("/logout", headers={"origin": SITO})
    assert (risposta.status_code, risposta.headers["location"]) == (303, "/login")
    assert f'{COOKIE}=""' in risposta.headers["set-cookie"]
    del client.headers["cookie"]
    assert 'action="/login"' in client.get("/login").text


@pytest.mark.parametrize("sessione, esiste", [("", True), ("scaduta", True), ("buona", False)], ids=["visitatore", "scaduta", "senza-utente"])
def test_l_uscita_senza_accesso_attivo_propone_di_accedere(stato, sessione, esiste):
    stato.utente = utente() if esiste else None
    risposta = browser(sessione).get("/logout")
    assert risposta.status_code == 200 and risposta.headers["cache-control"] == "no-store"
    assert "Non c’è un accesso attivo" in risposta.text and 'href="/login">Accedi</a>' in risposta.text
    assert "Vuoi uscire" not in risposta.text and 'action="/logout"' not in risposta.text


@pytest.mark.parametrize("ruolo", AREE)
def test_l_uscita_di_chi_e_entrato_chiede_ancora_conferma(stato, ruolo):
    stato.utente = utente(ruolo)
    risposta = browser("buona").get("/logout")
    assert "Vuoi uscire dal tuo account?" in risposta.text and 'action="/logout"' in risposta.text
    assert "Resta collegato" in risposta.text and "set-cookie" not in risposta.headers


# --- sito pubblico ----------------------------------------------------------------------------


@pytest.mark.parametrize("pagina", VETRINE)
@pytest.mark.parametrize("ruolo, area", AREE.items())
def test_il_sito_porta_chi_e_entrato_alla_sua_area(stato, pagina, ruolo, area):
    stato.utente = utente(ruolo)
    risposta = browser("buona").get(pagina)
    assert risposta.status_code == 200
    assert ACCEDI not in risposta.text
    testata = risposta.text.split("<main", 1)[0]
    assert f'<a class="btn" href="{area}">{AREA}</a>' in testata
    assert risposta.headers["cache-control"] == "private, no-store"
    assert "cookie" in risposta.headers["vary"].lower()
    assert "ada@example.test" not in risposta.text


@pytest.mark.parametrize("pagina", VETRINE)
@pytest.mark.parametrize("sessione", ["", "scaduta"])
def test_il_visitatore_vede_accedi(stato, pagina, sessione):
    stato.utente = utente()
    risposta = browser(sessione).get(pagina)
    assert ACCEDI in risposta.text.split("<main", 1)[0] and AREA not in risposta.text
    assert "cookie" in risposta.headers["vary"].lower()


def test_la_pagina_link_accesa_segue_la_stessa_regola(stato):
    stato.utente, stato.accesi = utente("business"), {"link"}
    assert ACCEDI not in browser("buona").get("/link").text
    assert ACCEDI in browser().get("/link").text


def test_il_pulsante_di_chi_deve_verificare_l_email_porta_alla_verifica(stato):
    stato.utente = utente(email_verified=0)
    assert f'href="/verify-email-required?next=/app/dashboard">{AREA}</a>' in browser("buona").get("/").text


def test_senza_database_il_sito_e_l_accesso_restano_aperti(stato, monkeypatch):
    def guasto(_token):
        raise RuntimeError("database spento")

    monkeypatch.setattr(auth_core, "_session_user_id", guasto)
    for pagina, voce in (("/", ACCEDI), ("/link", ACCEDI), ("/wine", 'href="/app/modules/wine/activate">Apri QRFacile Wine</a>')):
        risposta = browser("buona").get(pagina)
        assert risposta.status_code == 200 and voce in risposta.text
    assert 'action="/login"' in browser("buona").get("/login").text


# --- email verificata -------------------------------------------------------------------------


@pytest.fixture
def verificata(monkeypatch):
    monkeypatch.setattr(email_verification_ui, "verify_email", lambda _token: {"user_id": 7})
    monkeypatch.setattr(email_verification_ui, "write_audit_event", lambda **_k: None)


def test_email_verificata_da_chi_e_entrato(stato, verificata):
    stato.utente = utente()
    risposta = browser("buona").get("/verify-email/prova")
    assert 'href="/app/dashboard">Vai alla tua area</a>' in risposta.text
    assert "/login" not in risposta.text
    assert "no-store" in risposta.headers["cache-control"]


def test_email_verificata_con_un_altro_account_aperto(stato, verificata):
    """L'indirizzo confermato non è quello collegato: prima si esce, poi si accede con quello giusto."""
    stato.utente = utente(id=8, email="altra@example.test")
    risposta = browser("buona").get("/verify-email/prova")
    corpo = risposta.text.split("<main", 1)[1]
    assert "altra@example.test" in corpo and 'action="/logout"' in corpo
    assert "Vai alla tua area" not in corpo and "/login" not in risposta.text


def test_email_verificata_dal_visitatore(stato, verificata):
    risposta = browser().get("/verify-email/prova")
    assert "href='/login'>Accedi</a>" in risposta.text.split("<main", 1)[1]
    assert "Vai alla tua area" not in risposta.text
