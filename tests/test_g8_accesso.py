"""Uscita da un invito aperto con l'account sbagliato e registrazione dalla pagina di accesso: l'invito non si perde.

Si torna solo a pagine scritte nell'elenco del server: nulla di ciò che arriva dalla richiesta diventa un indirizzo.
"""
import re

import pytest

from qrfacile_app import auth_routes, invitations_ui
from qrfacile_app.auth_core import COOKIE
from qrfacile_app.services.invitations import token_hash
from tests.test_g6_ruoli_ai_inviti import invite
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


@pytest.mark.parametrize("corpo, tipo", [
    (b"--x\r\nContent-Disposition: form-data; name=\"ritorno\"; filename=\"a.txt\"\r\n\r\ninvito\r\n--x--\r\n", "multipart/form-data; boundary=x"),
    (b"--x\r\nrotto", "multipart/form-data; boundary=x"), (b"--x\r\n", "multipart/form-data"),
    (b"ritorno=invito&" + b"a=1&" * 5000, "application/x-www-form-urlencoded"), (b"x" * 3_000_000, "application/x-www-form-urlencoded"),
    (b"ritorno=%ff%00&\xff\xfe", "application/x-www-form-urlencoded"), (b"{", "application/json"), (b"ritorno=invito", "")],
    ids=["file", "rotto", "senza-confine", "molti-campi", "enorme", "illeggibile", "json", "senza-tipo"])
def test_si_esce_anche_con_un_modulo_illeggibile(stato, monkeypatch, corpo, tipo):  # noqa: F811
    chiuse = []
    monkeypatch.setattr(auth_routes, "_delete_session", chiuse.append)
    intestazioni = {"origin": SITO, **({"content-type": tipo} if tipo else {})}
    risposta = browser("buona").post("/logout", content=corpo, headers=intestazioni)
    assert (risposta.status_code, risposta.headers["location"]) == (303, "/login")
    assert chiuse == ["buona"] and f'{COOKIE}=""' in risposta.headers["set-cookie"]
    chiuse.clear()
    altrui = browser("buona").post("/logout", content=corpo, headers={**intestazioni, "origin": "https://altro.example.test"})
    assert altrui.status_code == 403 and chiuse == [] and "set-cookie" not in altrui.headers


# --- registrazione dalla pagina di accesso ----------------------------------------------------


LINK = "abc_DEF-" * 5  # il codice di un link ricevuto, inventato
TIPI = {"studio": "studio", "collaborator": "studio", "label": "studio", "wine": "studio", "winery": "winery"}
SERVE = {"studio": "Per rispondere all’invito serve un account Studio Grafico.", "winery": "Per rispondere all’invito serve un account Cantina."}
SCEGLI = "Se ti ha invitato una cantina scegli Studio Grafico; se ti ha invitato uno studio scegli Cantina."


def registrazioni(html):
    return re.findall(r"""href=["'](/register-[^"']*)["']""", html)


@pytest.fixture
def aperto(stato, monkeypatch):  # noqa: F811
    """Un browser che ha aperto il link di un invito: ne resta il riferimento firmato, valido per 30 minuti."""
    stato.accesi = {"link"}

    def fai(tipo="studio", sessione="", **altro):
        riga = {**invite(tipo), "token_hash": token_hash(LINK), **altro}
        monkeypatch.setattr(invitations_ui, "_invite_by_id", lambda numero: riga if numero == 7 else {})
        client = browser(sessione)
        client.cookies.set(invitations_ui.RESUME_COOKIE, invitations_ui._resume_value(7))
        return client
    return fai


@pytest.mark.parametrize("tipo", TIPI)
@pytest.mark.parametrize("sessione, prima", [("", ""), ("", "expired=1&"), ("buona", "created=1&")])
@pytest.mark.parametrize("chiesta", [INVITO, "/app/invite/{tipo}/accept/" + LINK])
def test_l_accesso_propone_solo_la_registrazione_dell_invito(stato, aperto, tipo, sessione, prima, chiesta):  # noqa: F811
    stato.utente = utente()
    risposta = aperto(tipo, sessione).get(f"/login?{prima}next={chiesta.format(tipo=tipo)}")
    assert risposta.status_code == 200
    # in testata e nella pagina, sempre senza il codice del link
    assert registrazioni(risposta.text) == [f"/register-{TIPI[tipo]}?next={INVITO}"] * 2
    assert SERVE[TIPI[tipo]] in risposta.text and SCEGLI not in risposta.text
    assert not [x for x in re.findall(r"""(?:href|src)=["']([^"']*)""", risposta.text) if LINK in x]
    for privato in ("chi@example.invalid", "chi.invita@example.invalid", "Cantina Prova"):
        assert privato not in risposta.text


@pytest.mark.parametrize("altro", [{"status": "accepted"}, {"status": "revoked"}, {"status": "expired"}, {"token_hash": "di un altro invito"}, None])
def test_se_l_invito_non_si_conosce_si_spiega_quale_scegliere(aperto, altro):
    """Senza riferimento, con uno falso o per un invito chiuso non si dice nulla dell'invito e non si promette di ritrovarlo."""
    client = aperto(**(altro or {}))
    if altro is None:
        client.cookies.set(invitations_ui.RESUME_COOKIE, "7.firma-inventata")
    risposta = client.get("/login", params={"next": f"/app/invite/studio/accept/{LINK}" if "token_hash" in (altro or {}) else INVITO})
    if "token_hash" in (altro or {}):  # il tipo è scritto nel link che chi guarda ha già
        assert registrazioni(risposta.text) == ["/register-studio"] * 2 and SERVE["studio"] in risposta.text
    else:
        assert sorted(registrazioni(risposta.text)) == ["/register-studio"] * 2 + ["/register-winery"] * 2
        assert SCEGLI in risposta.text


def test_se_il_database_non_risponde_si_spiega_quale_scegliere(aperto, monkeypatch):
    client = aperto()
    monkeypatch.setattr(invitations_ui, "_invite_by_id", lambda _numero: 1 / 0)
    risposta = client.get(f"/login?next={INVITO}")
    assert risposta.status_code == 200 and SCEGLI in risposta.text


def test_l_invito_resta_anche_dopo_un_accesso_rifiutato(aperto, monkeypatch):
    monkeypatch.setattr(auth_routes, "_login_rate_limited", lambda *_a: True)
    risposta = aperto("winery").post("/login", data={"email": "altra@example.test", "password": "x", "next": INVITO}, headers={"origin": SITO})
    assert registrazioni(risposta.text) == [f"/register-winery?next={INVITO}"] * 2


@pytest.mark.parametrize("chiesta", ["", "/app/billing", "/app/invitations", "/app/invite/altro/accept/abc", f"{INVITO}/altro", f"{INVITO}?x=1",
                                     '/app/invite/studio/accept/"><b>x', "/app/invite/studio/accept/a/../../x", *ESTERNI])
def test_ogni_altra_pagina_non_passa_alla_registrazione(aperto, chiesta):
    risposta = aperto().get("/login", params={"next": chiesta})
    assert risposta.status_code == 200
    assert sorted(registrazioni(risposta.text)) == ["/register-business"] * 2 + ["/register-studio"] * 2 + ["/register-winery"] * 2
    assert SCEGLI not in risposta.text and "Per rispondere all’invito" not in risposta.text


# --- pagine di registrazione ------------------------------------------------------------------


@pytest.mark.parametrize("tipo", TIPI)
def test_la_registrazione_sbagliata_porta_a_quella_giusta(aperto, tipo):
    giusta, sbagliata = ("studio", "winery") if TIPI[tipo] == "studio" else ("winery", "studio")
    client = aperto(tipo)
    risposta = client.get(f"/register-{sbagliata}?next={INVITO}")
    assert (risposta.status_code, risposta.headers["location"]) == (303, f"/register-{giusta}?next={INVITO}")
    pagina = client.get(risposta.headers["location"])
    assert pagina.status_code == 200 and f'name="next" value="{INVITO}"' in pagina.text
    assert registrazioni(pagina.text) == []  # nessun collegamento verso l'altro tipo di account


@pytest.mark.parametrize("chi", ["studio", "winery"])
def test_le_registrazioni_con_un_invito_non_si_conservano(aperto, chi):
    client = aperto("studio" if chi == "studio" else "winery")
    for richiesta in (f"next={INVITO}", f"next=/app/invite/{chi}/accept/{LINK}", f"invite={LINK}"):
        assert client.get(f"/register-{chi}?{richiesta}").headers["cache-control"] == "no-store", richiesta
    libera = client.get(f"/register-{chi}")
    assert libera.status_code == 200 and "no-store" not in libera.headers.get("cache-control", "")
    assert len(registrazioni(libera.text)) == 1


@pytest.mark.parametrize("chi", ["studio", "winery"])
def test_la_password_dice_quanti_caratteri_servono(chi):
    pagina = browser().get(f"/register-{chi}").text
    assert ">Password (almeno 12 caratteri)</label>" in pagina and "(min " not in pagina
