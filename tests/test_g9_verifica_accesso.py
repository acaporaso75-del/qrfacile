"""Seconda lettura dell'accesso: destinazioni fisse per gli inviti, uscita con moduli insoliti, recupero e pagina di verifica."""
import asyncio
import re
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from html import unescape
from types import SimpleNamespace
from urllib.parse import parse_qs, urljoin, urlsplit

import pytest
from fastapi import Request

from qrfacile_app import auth_routes, invitations_ui
from qrfacile_app.auth_core import COOKIE
from qrfacile_app.main import app
from qrfacile_app.services import email_verification
from qrfacile_app.upload_guard import UploadGuard
from tests.test_g6_sito_accesso import (  # noqa: F401 - fixture compresa
    AREE,
    SITO,
    browser,
    stato,
    utente,
)
from tests.test_g8_accesso import (  # noqa: F401 - fixture compresa
    INVITO,
    LINK,
    aperto,
    registrazioni,
)
from tests.test_g9_accesso import recupero  # noqa: F401 - fixture

BASE = f"/app/invite/studio/accept/{LINK}"
ALTRO = "altrove.example.test"
SCARTATE = [f"//{ALTRO}{BASE}", f"/\\{ALTRO}{BASE}", f"{BASE}\\@{ALTRO}", f"{BASE}/%2f{ALTRO}", f"{BASE}?a=%2F%2F{ALTRO}", f"{BASE}%5c{ALTRO}",
            f"{BASE}?a=\r\nLocation: https://{ALTRO}", f"{BASE}\n//{ALTRO}", f"{BASE}?a=\tb", f"https://{ALTRO}{BASE}?a=1"]
ALTRI_PERCORSI = [f"{BASE}//{ALTRO}", f"{BASE}//", f"{BASE}/../../../../admin", f"{BASE}%3Fa=1", f"{BASE};a=1", f"{BASE}@{ALTRO}", f"{INVITO}/", f"{INVITO}?a=1"]
IN_CODA = [f"{BASE}?a=//{ALTRO}", f"{BASE}/?next=https://{ALTRO}", f"{BASE}#//{ALTRO}", f"{BASE}?/../../admin", f"  {BASE}/  "]


def richiesta_col_riferimento():
    biscotti = f"{COOKIE}=buona; {invitations_ui.RESUME_COOKIE}={invitations_ui._resume_value(7)}"
    return Request({"type": "http", "method": "GET", "scheme": "https", "path": "/", "query_string": b"", "server": ("testserver", 443),
                    "headers": [(b"host", b"testserver"), (b"cookie", biscotti.encode())]})


@pytest.mark.parametrize("chiesta", SCARTATE + ALTRI_PERCORSI)
def test_non_e_un_invito(aperto, chiesta):  # noqa: F811
    aperto()
    assert auth_routes.asked_invite(richiesta_col_riferimento(), INVITO).resume
    assert auth_routes.asked_invite(richiesta_col_riferimento(), chiesta) is None
    if chiesta in SCARTATE:
        assert auth_routes.safe_local_path(chiesta, fallback="") == ""


@pytest.mark.parametrize("chiesta", IN_CODA)
def test_cio_che_segue_il_codice_non_sceglie_la_destinazione(aperto, chiesta):  # noqa: F811
    client = aperto()
    assert registrazioni(client.get("/login", params={"next": chiesta}).text) == [f"/register-studio?next={INVITO}"] * 2
    risposta = client.get("/register-winery", params={"next": chiesta})
    assert (risposta.status_code, risposta.headers["location"]) == (303, f"/register-studio?next={INVITO}")


@pytest.mark.parametrize("chiesta", SCARTATE + ALTRI_PERCORSI + IN_CODA)
def test_chi_e_entrato_resta_su_questo_sito(stato, chiesta):  # noqa: F811
    stato.utente = utente("studio")
    risposta = browser("buona").get("/login", params={"next": chiesta})
    if risposta.status_code == 303:
        parti = urlsplit(risposta.headers["location"])
        assert (parti.scheme, parti.netloc) == ("", "") and parti.path.startswith("/app/invite/")
    else:
        assert risposta.status_code == 200 and 'href="/app/start">Vai alla tua area</a>' in risposta.text


# --- uscita -----------------------------------------------------------------------------------


@pytest.fixture
def chiuse(stato, monkeypatch):  # noqa: F811
    monkeypatch.setenv("SHIELD_ENABLED", "1")
    monkeypatch.setenv("SHIELD_ENFORCEMENT_MODE", "ENFORCE")
    elenco = []
    monkeypatch.setattr(auth_routes, "_delete_session", elenco.append)
    return elenco


ORIGINE = (b"origin", SITO.encode())


def manda(metodo, percorso, pezzi, tipo, pausa=0.0, origine=ORIGINE):
    """La richiesta passa da UploadGuard. Restituisce stato, destinazione e quanti byte del corpo sono stati letti."""
    spedite, letti, coda = [], [], list(pezzi)

    async def receive():
        await asyncio.sleep(pausa)
        if not coda:
            return {"type": "http.request", "body": b"", "more_body": False}
        letti.append(len(coda[0]))
        return {"type": "http.request", "body": coda.pop(0), "more_body": True}

    async def send(messaggio):
        spedite.append(messaggio)

    ambito = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": metodo, "scheme": "https", "path": percorso,
              "raw_path": percorso.encode(), "root_path": "", "query_string": b"", "client": ("127.0.0.1", 1), "server": ("testserver", 443),
              "headers": [(b"host", b"testserver"), *([origine] if origine else []), (b"content-type", tipo.encode()), (b"cookie", f"{COOKIE}=buona".encode())]}

    async def prova():
        async with asyncio.timeout(10):
            await UploadGuard(app)(ambito, receive, send)

    asyncio.run(prova())
    return spedite[0]["status"], dict(spedite[0]["headers"]).get(b"location"), sum(letti)


def test_un_corpo_enorme_non_si_conserva(chiuse):
    esito = manda("POST", "/logout", [b"a" * 600] * 1000, "application/x-www-form-urlencoded")
    assert esito == (303, b"/login", 1200) and chiuse == ["buona"]


@pytest.mark.parametrize("metodo, atteso", [("POST", 303), ("PUT", 405), ("PATCH", 405), ("DELETE", 405)])
def test_dall_uscita_nessun_metodo_legge_un_multipart(chiuse, metodo, atteso):
    codice, _, letti = manda(metodo, "/logout", [b"--x\r\n" * 1000] * 50, "multipart/form-data; boundary=x")
    assert (codice, letti, len(chiuse)) == (atteso, 0, int(metodo == "POST"))


def test_il_tempo_vale_per_tutto_il_modulo_e_non_per_ogni_pezzo(chiuse, monkeypatch):
    monkeypatch.setattr(auth_routes, "LOGOUT_BODY_SECONDS", 0.5)
    codice, meta, letti = manda("POST", "/logout", [b"a"] * 1000, "application/x-www-form-urlencoded", pausa=0.1)
    assert (codice, meta, chiuse) == (303, b"/login", ["buona"]) and letti < 10


@pytest.mark.parametrize("percorso", ["/logout/", "//logout", "/LOGOUT", "/logout;a", "/logout ", "/login/../logout", "/logout/../login"])
def test_solo_l_indirizzo_esatto_salta_il_controllo_dei_file(chiuse, percorso):
    codice, _, letti = manda("POST", percorso, [b"--x\r\n"], "multipart/form-data")
    assert (codice, letti, chiuse) == (400, 5, [])


# --- recupero e invito ------------------------------------------------------------------------


@pytest.mark.parametrize("ruolo", ["studio", "winery", "business", "admin"])
def test_l_invito_ritrovato_non_passa_a_un_altro_account(aperto, stato, monkeypatch, ruolo):  # noqa: F811
    client = aperto(sessione="buona")
    stato.utente = utente(ruolo)
    biscotto = client.get("/forgot-password").headers["set-cookie"]
    assert LINK not in biscotto and "HttpOnly" in biscotto and "Secure" in biscotto and "SameSite=lax" in biscotto
    invito = invitations_ui._invite_by_id(7)
    pagina = client.get("/login", params={"next": INVITO})
    assert pagina.headers["location"] == INVITO
    testo = invitations_ui._landing(richiesta_col_riferimento(), invito, None).body.decode()
    assert "Questo invito è destinato a un altro indirizzo email." in testo
    assert "/app/invite/decide" not in testo and str(invito["invitee_email"]) not in testo


def test_un_riferimento_scritto_a_mano_non_viene_allungato(recupero):  # noqa: F811
    client = recupero.apri()
    vero = invitations_ui._resume_value(7)
    for finto in ("8" + vero[1:], vero[:-1], vero + "0", "7", "7."):
        client.cookies.clear()
        client.cookies.set(invitations_ui.RESUME_COOKIE, finto)
        risposta = client.get("/forgot-password")
        assert "set-cookie" not in risposta.headers and INVITO not in risposta.text, finto


# --- verifica dell'email ----------------------------------------------------------------------


@pytest.mark.parametrize("ruolo", AREE)
def test_a_email_confermata_la_pagina_di_verifica_porta_al_menu(stato, ruolo):  # noqa: F811
    stato.utente = utente(ruolo)
    risposta = browser("buona").get("/verify-email-required")
    assert (risposta.status_code, risposta.headers["location"]) == (303, "/app/start")


# --- indirizzi scritti in altri modi, da ogni ingresso ----------------------------------------


ALTRO_MODO = [f"HTTPS://{ALTRO.upper()}{BASE}", f"hTTps:{ALTRO}", f"https:/{ALTRO}", f"///{ALTRO}{BASE}", f"\\\\{ALTRO}{BASE}", f"\\/{ALTRO}", f"/\\/{ALTRO}",
              f" //{ALTRO}", f"\t//{ALTRO}", f"/\t/{ALTRO}", f"/\n/{ALTRO}", f"\u00a0//{ALTRO}", f"/%2F{ALTRO}", f"/%5C{ALTRO}", f"%2F%2F{ALTRO}", f"%2f%2F{ALTRO}",
              f"//{ALTRO}@testserver{BASE}", f"//testserver@{ALTRO}{BASE}", "JavaScript:alert(1)", "data:text/html,x", f"/.//{ALTRO}", f"/..//{ALTRO}",
              f"/%252f{ALTRO}", f"/\uff0f{ALTRO}", BASE.upper(), f"{BASE.upper()}?a=//{ALTRO}"]


def su_questo_sito(indirizzo):
    """Come lo legge un browser: toglie gli spazi in testa e gli a capo, «\\» vale «/», due o più barre aprono un altro sito."""
    pulito = indirizzo.strip("".join(map(chr, range(33)))).translate({9: None, 10: None, 13: None}).replace("\\", "/")
    pulito = re.sub(r"^(https?:)?//+|^https?:/*", lambda m: (m[1] or "https:") + "//", pulito, flags=re.IGNORECASE)
    parti = urlsplit(urljoin(f"{SITO}/login", pulito))
    return (parti.scheme, parti.netloc) == ("https", "testserver")


def test_il_controllo_della_prova_riconosce_gli_indirizzi_esterni():
    esterni = [x for x in ALTRO_MODO + SCARTATE if not su_questo_sito(x)]
    assert {f"/\t/{ALTRO}", f"/\\/{ALTRO}", f"///{ALTRO}{BASE}", f"hTTps:{ALTRO}", f"https:/{ALTRO}", "JavaScript:alert(1)", *SCARTATE[:2]} <= set(esterni)
    assert su_questo_sito(BASE) and su_questo_sito("/app/start") and su_questo_sito(f"/.//{ALTRO}")


@pytest.mark.parametrize("chiesta", ALTRO_MODO + SCARTATE)
def test_nessun_ingresso_porta_fuori_dal_sito(aperto, stato, monkeypatch, chiesta):  # noqa: F811
    client = aperto()
    assert auth_routes.asked_invite(richiesta_col_riferimento(), chiesta) is None
    risposte = [client.get(f"/{pagina}", params={"next": chiesta}) for pagina in ("login", "register-studio", "register-winery", "register-business")]
    stato.utente = utente("studio")
    risposte += [browser("buona").get(p, params={"next": chiesta}) for p in ("/login", "/verify-email-required")]

    # Accesso riuscito, con il database finto.
    riga = {**utente("studio"), "pass_hash": "x", "last_module": None}
    cursore = SimpleNamespace(execute=lambda *_a: None, fetchone=lambda: riga)
    monkeypatch.setattr(auth_routes, "pg", lambda: nullcontext(SimpleNamespace(cursor=lambda **_k: nullcontext(cursore), commit=lambda: None)))
    monkeypatch.setattr(auth_routes, "_login_rate_limited", lambda *_a: False)
    monkeypatch.setattr(auth_routes, "_create_session", lambda _id: "nuova")
    monkeypatch.setattr(auth_routes, "pbkdf2_sha256", SimpleNamespace(verify=lambda *_a: True))
    entrato = browser().post("/login", data={"email": "ada@example.test", "password": "x", "next": chiesta}, headers={"origin": SITO})
    assert entrato.status_code == 303
    for risposta in [*risposte, entrato]:
        assert risposta.status_code in (200, 303)
        assert su_questo_sito(risposta.headers.get("location", "/"))
        for valore in re.findall(r"""name=["']next["'][^>]*value=["']([^"']*)["']""", risposta.text):
            assert su_questo_sito(unescape(valore)), valore
        for indirizzo in re.findall(r"""(?:href|action)=["']([^"']*)["']""", risposta.text):
            for dopo in parse_qs(urlsplit(unescape(indirizzo)).query).get("next", []):
                assert su_questo_sito(dopo), indirizzo


@pytest.mark.parametrize("intestazione", [(b"origin", b"null"), (b"origin", b"https://testserver.example.test"), (b"origin", b"https://testserver:8443"),
                                          (b"referer", b"https://altro.example.test/logout"), (b"referer", b"https://testserver.example.test/"), None])
def test_dall_origine_altrui_non_si_legge_e_non_si_esce(chiuse, intestazione):
    codice, meta, letti = manda("POST", "/logout", [b"a"] * 50, "application/x-www-form-urlencoded", pausa=0.05, origine=intestazione)
    assert (codice, meta, letti, chiuse) == (403, None, 0, [])


# --- il link di verifica, secondo ciò che è scritto nel database ------------------------------


def pagina_del_link(monkeypatch, client, riga):
    comandi = []
    cursore = SimpleNamespace(execute=lambda comando, _v=(): comandi.append(comando), fetchone=lambda: riga)
    monkeypatch.setattr(email_verification, "pg", lambda: nullcontext(SimpleNamespace(cursor=lambda **_k: nullcontext(cursore), commit=lambda: None)))
    risposta = client.get("/verify-email/" + "x" * 43)
    assert len(comandi) == 1  # solo la lettura: nessun account cambia
    return risposta


@pytest.mark.parametrize("sessione, verificato", [("", 1), ("buona", 1), ("buona", 0)])
def test_un_link_che_non_vale_piu_non_dice_di_chi_era(stato, monkeypatch, sessione, verificato):  # noqa: F811
    stato.utente = utente("studio", email_verified=verificato)
    adesso = datetime.now(timezone.utc)

    def link(di, **altro):
        return {"id": 1, "user_id": di, "expires_at": adesso + timedelta(hours=1), "used_at": None, "revoked_at": None, **altro}

    def viste(*righe):
        risposte = [pagina_del_link(monkeypatch, browser(sessione), riga) for riga in righe]
        return {(r.status_code, r.text, tuple(sorted(r.headers.items()))) for r in risposte}

    # Mai esistito, già usato, sostituito: del proprio account (7) o di un altro (8), la pagina è la stessa.
    (mai_o_usato,) = viste(None, *(link(di, **{campo: adesso}) for di in (7, 8) for campo in ("used_at", "revoked_at")))
    (scaduto,) = viste(*(link(di, expires_at=adesso - timedelta(hours=1)) for di in (7, 8)))
    assert (mai_o_usato[0], scaduto[0]) == (404, 410)
    if not sessione:
        assert "ada@example.test" not in mai_o_usato[1] + scaduto[1]
