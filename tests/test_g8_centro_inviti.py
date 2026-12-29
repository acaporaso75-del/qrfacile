"""Centro inviti leggibile, passo successivo dopo l'invito accettato, testata dell'invito e messaggio di accesso rifiutato."""
import re
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest

from qrfacile_app import auth_routes, db, invitations_ui
from tests.test_g6_ruoli_ai_inviti import request_of
from tests.test_g6_sito_accesso import SITO, browser
from tests.test_g7_inviti import DESTINATARIO, apri

TITOLI = {"recipient_email": "Email del destinatario", "invite_type": "Tipo di invito", "wine_id": "Numero del vino, solo per un singolo vino",
          "label_id": "Numero dell'etichetta, solo per una singola etichetta", "preset": "Permessi"}


def centro(monkeypatch, ruolo, *righe):
    richiesta = request_of(ruolo)
    cursore = SimpleNamespace(execute=lambda *_a: None, fetchall=lambda: list(righe))
    monkeypatch.setattr(db, "pg", lambda: nullcontext(SimpleNamespace(cursor=lambda **_k: nullcontext(cursore))))
    monkeypatch.setattr(invitations_ui, "require_any_role", lambda *_a: richiesta.state._auth_user)
    monkeypatch.setattr(invitations_ui, "csrf_input", lambda _r: "")
    return invitations_ui.invitation_center(richiesta).body.decode()


def riga(**altro):
    adesso = datetime.now(timezone.utc)
    return {"id": 5, "invite_type": "studio", "invitee_email": "chi@example.invalid", "status": "accepted", "expires_at": adesso + timedelta(days=1),
            "created_at": adesso, "inviter_user_id": 99, "permissions_json": {}, "winery_name": "Cantina Prova", "inviter_email": "c@example.invalid",
            "access_closed": False, "winery_id": 31, "can_open": True, **altro}


# --- modulo «Nuovo invito» --------------------------------------------------------------------


def test_ogni_campo_ha_un_titolo_che_si_legge(monkeypatch):
    modulo = centro(monkeypatch, "winery").split("action='/app/invitations'")[1].split("</form>")[0].replace("&#39;", "'")
    for nome, titolo in TITOLI.items():
        (campo,) = re.findall(rf"<(?:input|select) [^>]*id='([^']+)' name='{nome}'", modulo)
        assert f"<label for='{campo}'>{titolo}</label>" in modulo
    assert "placeholder" not in modulo


def test_senza_script_i_numeri_restano_visibili(monkeypatch):
    """Li nasconde solo lo script: senza, il modulo si usa ancora per intero, e il titolo dice quando servono."""
    modulo = centro(monkeypatch, "winery").split("action='/app/invitations'")[1].split("</form>")[0]
    for tipo in ("wine", "label"):
        assert f"data-invite-for='{tipo}'" in modulo
    assert "hidden" not in modulo.replace("type='hidden'", "") and "disabled" not in modulo and "display:none" not in modulo


# --- passo successivo -------------------------------------------------------------------------

CANTINA, STUDI = "href='/studio/winery/31'>Apri la cantina</a>", "href='/app/winery/settings#studi-grafici'>Vedi gli studi collegati</a>"


@pytest.mark.parametrize("ruolo", ["studio", "admin", "winery"])
def test_dopo_un_invito_accettato_c_e_il_passo_successivo(monkeypatch, ruolo):
    pagina = centro(monkeypatch, ruolo, riga())
    assert (CANTINA in pagina, STUDI in pagina) == (ruolo != "winery", ruolo == "winery")


@pytest.mark.parametrize("ruolo", ["studio", "admin", "winery"])
@pytest.mark.parametrize("altro", [{"status": "pending"}, {"status": "rejected"}, {"status": "revoked"}, {"access_closed": True}, {"inviter_user_id": 23}])
def test_senza_un_accesso_ricevuto_il_passo_non_c_e(monkeypatch, ruolo, altro):
    pagina = centro(monkeypatch, ruolo, riga(**altro))
    assert "Apri la cantina" not in pagina and "Vedi gli studi collegati" not in pagina


@pytest.mark.parametrize("ruolo", ["studio", "admin", "winery"])
def test_senza_piu_il_collegamento_il_passo_non_c_e(monkeypatch, ruolo):
    pagina = centro(monkeypatch, ruolo, riga(can_open=False))
    assert "Apri la cantina" not in pagina and "Vedi gli studi collegati" not in pagina


# --- testata dell'invito ----------------------------------------------------------------------


@pytest.mark.parametrize("ruolo, email", [(None, DESTINATARIO), *((r, e) for r in ("winery", "studio", "admin", "business") for e in (DESTINATARIO, "chi@example.invalid"))])
def test_nell_invito_spicca_solo_la_risposta(monkeypatch, ruolo, email):
    """In testata niente accesso o registrazione: porterebbero altrove, e l'invito andrebbe perso."""
    testata = apri(monkeypatch, ruolo, email).body.decode().split("topbar-actions", 1)[1].split("</div>", 1)[0]
    assert "btn-primary" not in testata and "/register-" not in testata and "/login" not in testata
    assert re.findall(r"href='([^']+)'>([^<]+)<", testata) == [("/", "Home"), ("/support", "Assistenza")]


# --- accesso rifiutato ------------------------------------------------------------------------


def test_l_accesso_rifiutato_non_dice_se_l_email_esiste(monkeypatch):
    def risposta(utente):
        cursore = SimpleNamespace(execute=lambda *_a: None, fetchone=lambda: utente)
        connessione = SimpleNamespace(cursor=lambda **_k: nullcontext(cursore), commit=lambda: None)
        monkeypatch.setattr(auth_routes, "pg", lambda: nullcontext(connessione))
        monkeypatch.setattr(auth_routes, "_login_rate_limited", lambda *_a: False)
        return browser().post("/login", data={"email": "ada@example.test", "password": uuid4().hex}, headers={"origin": SITO})

    esiste = risposta({"id": 7, "email": "ada@example.test", "pass_hash": auth_routes.pbkdf2_sha256.hash("giusta"), "role": "winery"})
    manca = risposta(None)
    assert esiste.status_code == manca.status_code == 200 and esiste.text == manca.text
    assert "set-cookie" not in esiste.headers and "set-cookie" not in manca.headers
    assert "Email o password sbagliate" in esiste.text
    assert auth_routes.LOGIN_LIMITED_MSG.startswith("Email o password sbagliate, oppure troppi tentativi.")
