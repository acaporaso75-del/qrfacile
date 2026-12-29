"""L'invito non si perde e il suo codice non passa in altri indirizzi; l'uscita controlla prima da dove arriva la richiesta."""
import asyncio
import re
from contextlib import nullcontext
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from qrfacile_app import auth_routes, email_verification_ui, invitations_ui
from qrfacile_app.auth_core import COOKIE
from qrfacile_app.main import app
from qrfacile_app.upload_guard import UploadGuard
from tests.test_g6_sito_accesso import SITO, browser, stato, utente  # noqa: F401 - fixture compresa
from tests.test_g6_sito_accesso import AREE
from tests.test_g8_ruoli import rifiuta
from tests.test_g8_accesso import ESTERNI, INVITO, LINK, SERVE, TIPI, aperto, registrazioni  # noqa: F401 - fixture compresa

RITROVA = f"/login?next={INVITO}"
CODE = ["/", "?", "?da=posta", "/?da=posta&x=1", "#inizio"]


def indirizzi(html):
    return re.findall(r"""(?:href|src|action)=["']([^"']*)""", html)


# --- 1. il link dell'invito con qualcosa in coda ----------------------------------------------


@pytest.mark.parametrize("coda", CODE)
@pytest.mark.parametrize("tipo", TIPI)
def test_l_invito_si_riconosce_anche_con_qualcosa_dopo_il_codice(aperto, tipo, coda):  # noqa: F811
    risposta = aperto(tipo).get("/login", params={"next": f"/app/invite/{tipo}/accept/{LINK}{coda}"})
    assert registrazioni(risposta.text) == [f"/register-{TIPI[tipo]}?next={INVITO}"] * 2
    assert SERVE[TIPI[tipo]] in risposta.text
    assert not [x for x in indirizzi(risposta.text) if LINK in x]


@pytest.mark.parametrize("coda", CODE)
def test_la_registrazione_con_qualcosa_dopo_il_codice_non_si_conserva(aperto, coda):  # noqa: F811
    risposta = aperto().get("/register-studio", params={"next": f"/app/invite/studio/accept/{LINK}{coda}"})
    assert risposta.status_code == 200 and risposta.headers["cache-control"] == "no-store"


@pytest.mark.parametrize("chiesta", [f"/app/invite/studio/accept/{LINK}/altro", f"/app/invite/studio/accept/{LINK}//altrove.example.test",
                                     "/app/invite/studio/accept/", *(f"{e}/app/invite/studio/accept/{LINK}/" for e in ESTERNI)])
def test_gli_altri_indirizzi_non_valgono_come_invito(aperto, chiesta):  # noqa: F811
    risposta = aperto().get("/login", params={"next": chiesta})
    assert sorted(registrazioni(risposta.text)) == ["/register-business"] * 2 + ["/register-studio"] * 2 + ["/register-winery"] * 2
    if not chiesta.startswith("/app/"):
        assert 'name="next" value=""' in risposta.text


# --- 2. registrazione dello studio con un'email già usata -------------------------------------


GIA_USATA = {"err": auth_routes.EMAIL_TAKEN, "field": "email"}


def accedi(risposta):
    (indirizzo,) = re.findall(r'<a href="([^"]*)"[^>]*>Accedi</a> oppure', risposta.text)
    return indirizzo


@pytest.mark.parametrize("richiesta", [{"next": f"/app/invite/studio/accept/{LINK}"}, {"next": f"/app/invite/studio/accept/{LINK}/?da=posta"},
                                       {"next": INVITO}, {"invite": LINK}])
def test_con_l_invito_gia_aperto_si_accede_senza_codice(aperto, richiesta):  # noqa: F811
    risposta = aperto().get("/register-studio", params={**GIA_USATA, **richiesta})
    assert accedi(risposta) == RITROVA
    assert not [x for x in indirizzi(risposta.text) if LINK in x]


@pytest.mark.parametrize("richiesta, attesa", [
    ({"next": f"/app/invite/studio/accept/{LINK}"}, f"/login?next=/app/invite/studio/accept/{LINK}"),
    ({"next": "/app/billing"}, "/login?next=/app/billing"), ({}, "/login")])
def test_se_l_invito_non_e_stato_aperto_qui_l_indirizzo_resta_quello_chiesto(stato, richiesta, attesa):  # noqa: F811
    assert accedi(browser().get("/register-studio", params={**GIA_USATA, **richiesta})) == attesa


# --- 3. uscita --------------------------------------------------------------------------------


MODULO = "application/x-www-form-urlencoded"


def invia_piano(monkeypatch, origine, pezzi, tipo=MODULO):
    """Una richiesta che manda ``pezzi`` e poi resta collegata senza finire. (stato, intestazioni, sessioni chiuse, corpo letto)"""
    chiuse, spedite, letti = [], [], []
    monkeypatch.setattr(auth_routes, "_delete_session", chiuse.append)
    monkeypatch.setattr(auth_routes, "LOGOUT_BODY_SECONDS", 0.2, raising=False)
    coda = [{"type": "http.request", "body": p, "more_body": True} for p in pezzi]

    async def receive():
        letti.append(1)
        if coda:
            return coda.pop(0)
        await asyncio.Event().wait()

    async def send(messaggio):
        spedite.append(messaggio)

    ambito = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST", "scheme": "https", "path": "/logout",
              "raw_path": b"/logout", "root_path": "", "query_string": b"", "client": ("127.0.0.1", 1), "server": ("testserver", 443),
              "headers": [(b"host", b"testserver"), (b"origin", origine.encode()), (b"content-type", tipo.encode()),
                          (b"content-length", b"500"), (b"cookie", f"{COOKIE}=buona".encode())]}

    async def prova():
        async with asyncio.timeout(5):
            await app.router(ambito, receive, send)

    try:
        asyncio.run(prova())
    except TimeoutError:
        pytest.fail("/logout non risponde a un modulo che non finisce")
    except Exception as errore:  # il solo router non traduce il rifiuto in una pagina
        return getattr(errore, "status_code", None), {}, chiuse, letti
    return spedite[0]["status"], dict(spedite[0]["headers"]), chiuse, letti


def test_un_modulo_che_non_finisce_chiude_lo_stesso_la_sessione(stato, monkeypatch):  # noqa: F811
    codice, intestazioni, chiuse, _ = invia_piano(monkeypatch, SITO, [b"rit"])
    assert (codice, intestazioni[b"location"], chiuse) == (303, b"/login", ["buona"])
    assert f'{COOKIE}=""'.encode() in intestazioni[b"set-cookie"]


def test_da_un_altro_sito_il_modulo_non_si_legge_nemmeno(stato, monkeypatch):  # noqa: F811
    codice, _, chiuse, letti = invia_piano(monkeypatch, "https://altro.example.test", [b"rit"])
    assert (codice, chiuse, letti) == (403, [], [])


@pytest.mark.parametrize("corpo, tipo", [
    (b"--x\r\nrotto", "multipart/form-data; boundary=x"), (b"--x\r\n", "multipart/form-data"), (b"x", "multipart/altro"),
    (b"--x\r\nContent-Disposition: form-data; name=\"a\"; filename=\"a.txt\"\r\n\r\nciao\r\n--x--\r\n", "multipart/form-data; boundary=x")],
    ids=["rotto", "senza-confine", "altro-tipo", "file"])
def test_con_shield_acceso_si_esce_anche_con_un_modulo_rotto(stato, monkeypatch, corpo, tipo):  # noqa: F811
    monkeypatch.setenv("SHIELD_ENABLED", "1")
    monkeypatch.setenv("SHIELD_ENFORCEMENT_MODE", "ENFORCE")
    chiuse = []
    monkeypatch.setattr(auth_routes, "_delete_session", chiuse.append)
    client = TestClient(UploadGuard(app), base_url=SITO, follow_redirects=False)
    client.cookies.set(COOKIE, "buona")
    altrui = client.post("/logout", content=corpo, headers={"origin": "https://altro.example.test", "content-type": tipo})
    assert altrui.status_code == 403 and chiuse == []
    risposta = client.post("/logout", content=corpo, headers={"origin": SITO, "content-type": tipo})
    assert (risposta.status_code, risposta.headers.get("location"), chiuse) == (303, "/login", ["buona"])


@pytest.mark.parametrize("percorso", ["/login", "/logout/altro", "/app/logout"])
def test_shield_controlla_ancora_ogni_altra_pagina(stato, monkeypatch, percorso):  # noqa: F811
    monkeypatch.setenv("SHIELD_ENABLED", "1")
    monkeypatch.setenv("SHIELD_ENFORCEMENT_MODE", "ENFORCE")
    client = TestClient(UploadGuard(app), base_url=SITO, follow_redirects=False)
    risposta = client.post(percorso, content=b"--x\r\n", headers={"origin": SITO, "content-type": "multipart/form-data"})
    assert risposta.status_code == 400 and "Modulo non valido" in risposta.text


# --- 4. «La tua area» dagli inviti ------------------------------------------------------------


@pytest.mark.parametrize("stato_invito", ["accepted", "rejected", "expired", "revoked"])
@pytest.mark.parametrize("ruolo, acceso, area", [
    ("winery", True, "/app/link"), ("studio", True, "/app/link"), ("business", True, "/app/link"),
    ("winery", False, "/app/dashboard"), ("studio", False, "/app/start")])
def test_da_un_invito_chiuso_si_torna_all_ultimo_modulo(stato, aperto, stato_invito, ruolo, acceso, area):  # noqa: F811
    client = aperto(sessione="buona", status=stato_invito)
    stato.utente, stato.ultimo, stato.accesi = utente(ruolo), "link", {"link"} if acceso else set()
    connessione = SimpleNamespace(cursor=lambda: nullcontext(SimpleNamespace(execute=lambda *_a: None, fetchone=lambda: ("x",))))
    import qrfacile_app.db as db
    originale = db.pg
    db.pg = lambda: nullcontext(connessione)
    try:
        risposta = client.get(INVITO)
    finally:
        db.pg = originale
    assert f'href="{area}">La tua area</a>' in risposta.text


def test_il_centro_inviti_negato_all_azienda_porta_all_ultimo_modulo(stato):  # noqa: F811
    stato.utente, stato.ultimo, stato.accesi = utente("business"), "link", {"link"}
    risposta = browser("buona").get("/app/invitations")
    assert risposta.status_code == 403 and 'href="/app/link">La tua area</a>' in risposta.text


# --- 5. password dimenticata con un invito aperto ---------------------------------------------


NUOVA = "una frase lunga di prova"  # pragma: allowlist secret


@pytest.fixture
def recupero(aperto, monkeypatch):  # noqa: F811
    """Database finto del recupero: un solo indirizzo registrato. Conserva ciò che sarebbe scritto e spedito."""
    fatto = SimpleNamespace(scritti=[], email=[], apri=aperto)

    class Cursore:
        def execute(self, comando, valori=()):
            self.comando, self.valori = " ".join(str(comando).split()), valori
            fatto.scritti.append((self.comando, valori))

        def fetchone(self):
            if "FROM password_reset_tokens prt" in self.comando:
                return {"id": 1, "user_id": 7, "expires_at": auth_routes.now() + 60, "used_at": None, "email": "ada@example.test"}
            if "FROM users WHERE lower(email)" in self.comando:
                return {"id": 7, "email": "ada@example.test"} if self.valori == ("ada@example.test",) else None
            return {"request_count": 0}

    connessione = SimpleNamespace(cursor=lambda **_k: nullcontext(Cursore()), commit=lambda: None, rollback=lambda: None)
    monkeypatch.setattr(auth_routes, "pg", lambda: nullcontext(connessione))
    monkeypatch.setattr(auth_routes, "_send_password_reset_email", lambda **k: fatto.email.append(k) or (True, ""))
    return fatto


def cambia(client):
    return client.post("/reset-password", data={"token": "gettone", "password": NUOVA, "password_confirm": NUOVA}, headers={"origin": SITO})


def test_dopo_la_nuova_password_si_ritrova_l_invito(recupero):
    client = recupero.apri()
    risposta = cambia(client)
    assert (risposta.status_code, risposta.headers["location"]) == (303, f"/login?reset=1&next={INVITO}")
    pagina = client.get(risposta.headers["location"]).text
    assert "Password aggiornata." in pagina and f'name="next" value="{INVITO}"' in pagina


@pytest.mark.parametrize("altro", [{"status": "accepted"}, {"status": "revoked"}, {"status": "expired"}, None])
def test_senza_un_invito_in_attesa_non_cambia_nulla(recupero, altro):
    client = recupero.apri(**(altro or {}))
    if altro is None:
        client.cookies.set(invitations_ui.RESUME_COOKIE, "7.firma-inventata")
    assert cambia(client).headers["location"] == "/login?reset=1"
    risposta = client.get("/forgot-password")
    assert "set-cookie" not in risposta.headers and INVITO not in risposta.text


def test_il_recupero_ricorda_l_invito_quanto_vale_il_link(recupero):
    risposta = recupero.apri().post("/forgot-password", data={"email": "ada@example.test"}, headers={"origin": SITO})
    biscotto = risposta.headers["set-cookie"]
    assert biscotto.startswith(f"{invitations_ui.RESUME_COOKIE}={invitations_ui._resume_value(7)};")
    assert f"Max-Age={auth_routes.PASSWORD_RESET_TTL_SECONDS}" in biscotto and "HttpOnly" in biscotto
    assert indirizzi(risposta.text).count(RITROVA) == 2 and "/login" not in indirizzi(risposta.text)


def test_il_recupero_non_dice_se_l_email_e_registrata(recupero):
    nota, ignota = (recupero.apri().post("/forgot-password", data={"email": e}, headers={"origin": SITO})
                    for e in ("ada@example.test", "nessuno@example.test"))
    assert len(recupero.email) == 1  # solo la prima è registrata
    assert (nota.status_code, nota.text, nota.headers["set-cookie"]) == (ignota.status_code, ignota.text, ignota.headers["set-cookie"])


def test_email_e_registro_non_parlano_dell_invito(recupero, caplog):
    client = recupero.apri()
    client.get("/login", params={"next": f"/app/invite/studio/accept/{LINK}"})
    client.post("/forgot-password", data={"email": "ada@example.test"}, headers={"origin": SITO})
    cambia(client)
    (email,) = recupero.email
    assert "invite" not in str(email) and "next=" not in str(email)
    for testo in (str(recupero.scritti), caplog.text):
        assert LINK not in testo


def test_la_pagina_della_nuova_password_riporta_all_invito(recupero):
    pagina = recupero.apri().get("/reset-password?token=gettone").text
    assert indirizzi(pagina).count(RITROVA) == 2 and "/login" not in indirizzi(pagina)


# --- 6. link di verifica già usato o scaduto --------------------------------------------------


def riquadro(risposta):
    return risposta.text.split("<main", 1)[1].split("</main", 1)[0]


@pytest.mark.parametrize("codice", [404, 410])
@pytest.mark.parametrize("ruolo, area", AREE.items())
def test_dal_link_gia_usato_chi_e_verificato_va_alla_sua_area(stato, monkeypatch, ruolo, area, codice):  # noqa: F811
    monkeypatch.setattr(email_verification_ui, "verify_email", rifiuta(codice))
    stato.utente = utente(ruolo)
    testo = riquadro(browser("buona").get("/verify-email/prova"))
    assert re.findall(r"""<a [^>]*href=["']([^"']*)["'][^>]*>([^<]*)</a>""", testo) == [(area, "Vai alla tua area")]
    assert "Accedi" not in testo and "chiedi una nuova email" not in testo.lower()


@pytest.mark.parametrize("codice", [404, 410])
@pytest.mark.parametrize("ruolo", AREE)
def test_dal_link_gia_usato_chi_deve_verificare_chiede_una_nuova_email(stato, monkeypatch, ruolo, codice):  # noqa: F811
    monkeypatch.setattr(email_verification_ui, "verify_email", rifiuta(codice))
    stato.utente = utente(ruolo, email_verified=0)
    client = browser("buona")
    testo = riquadro(client.get("/verify-email/prova"))
    assert re.findall(r"""<a [^>]*href=["']([^"']*)["'][^>]*>([^<]*)</a>""", testo) == [("/verify-email-required", "Chiedi una nuova email")]
    assert "Accedi" not in testo
    assert "Invia di nuovo l'email" in client.get("/verify-email-required").text


@pytest.mark.parametrize("sessione", ["", "scaduta"])
def test_dal_link_gia_usato_il_visitatore_legge_come_prima(stato, monkeypatch, sessione):  # noqa: F811
    monkeypatch.setattr(email_verification_ui, "verify_email", rifiuta(410))
    testo = riquadro(browser(sessione).get("/verify-email/prova"))
    assert "Il link vale 24 ore. Accedi e chiedi una nuova email." in testo and ">Accedi e chiedi una nuova email</a>" in testo
