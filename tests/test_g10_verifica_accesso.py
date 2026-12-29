"""Verifica indipendente: il link dell'invito si ritrova solo da una pagina d'invito di questo sito, e il resto non cambia."""
import re
from types import SimpleNamespace

import pytest

from qrfacile_app import invitations_ui
from qrfacile_app.auth_core import COOKIE
from qrfacile_app.csrf_core import CSRF_FIELD, csrf_token_for_request
from tests.test_g6_sito_accesso import SITO, browser, stato, utente  # noqa: F401 - fixture compresa
from tests.test_g7_inviti import DESTINATARIO, apri
from tests.test_g8_accesso import INVITO, LINK, aperto  # noqa: F401 - fixture compresa

DECIDI = "/app/invite/decide"
PAGINA = f"/app/invite/studio/accept/{LINK}"
HOST = SITO.removeprefix("https://")
SEGNO = "zz-segno-zz"  # se compare nella risposta, la provenienza è finita nella pagina
ALTRE = [
    # host che assomigliano a questo
    f"https://{HOST}.{SEGNO}.test{PAGINA}", f"https://{SEGNO}{HOST}{PAGINA}", f"https://{HOST}.{PAGINA}", f"https://{HOST}:8443{PAGINA}",
    f"https://{HOST}@{SEGNO}.test{PAGINA}", f"https://{SEGNO}@{HOST}{PAGINA}", f"https://{SEGNO}.test\\@{HOST}{PAGINA}",
    f"https://{SEGNO}.test/{HOST}{PAGINA}", f"https://{SEGNO}.test#@{HOST}{PAGINA}", f"https://{SEGNO}.test?@{HOST}{PAGINA}",
    # senza host, o con uno illeggibile
    PAGINA, f"https://{PAGINA}", f"https:{HOST}{PAGINA}", f"{HOST}{PAGINA}", "https://[", "null", "", " ", f"data:text/html,{PAGINA}",
    # percorsi che non sono la pagina di un invito
    f"{SITO}\\app\\invite\\studio\\accept\\{LINK}", f"{SITO}/{PAGINA}", f"{SITO}/x/..{PAGINA}", f"{SITO}{PAGINA}/../../{SEGNO}",
    f"{SITO}{PAGINA}/..%2f{SEGNO}", f"{SITO}{PAGINA}%2f{SEGNO}", f"{SITO}{PAGINA}%0d%0aSet-Cookie:{SEGNO}", f"{SITO}{PAGINA};{SEGNO}",
    f"{SITO}/app/invite/{SEGNO}/accept/{LINK}", f"{SITO}/app/invite/studio/accept/", f"{SITO}{PAGINA.upper()}",
    f"{SITO}{PAGINA}'><script>{SEGNO}</script>", f"{SITO}{PAGINA}\"onclick=\"{SEGNO}", f"{SITO}{PAGINA}&#x22;{SEGNO}", f"{SITO}{PAGINA}\xe0{SEGNO}",
    f"{SITO}/register-studio?next={PAGINA}", f"{SITO}/login?next={PAGINA}", f"{SITO}/#{PAGINA}",
]
SUE = [f"{SITO}{PAGINA}", f"{SITO}{PAGINA}/", f"{SITO.upper()}{PAGINA}", f"http://{HOST}{PAGINA}",
       f"{SITO}{PAGINA}?x='><script>{SEGNO}</script>", f"{SITO}{PAGINA}#{SEGNO}"]


def manda(client, metodo, indirizzo, provenienza, **altro):
    intestazioni = {b"referer": provenienza.encode("latin-1")}
    if metodo == "POST":
        intestazioni[b"origin"] = SITO.encode()
    return client.request(metodo, indirizzo, headers=intestazioni, **altro)


def gettone(client):
    """Il codice del modulo per questa sessione, come lo scrive la pagina."""
    return csrf_token_for_request(SimpleNamespace(cookies={COOKIE: client.cookies.get(COOKIE)}))


def rispondi(provenienza, decisione="accept", codice_ok=True):
    client = browser("buona")
    return manda(client, "POST", DECIDI, provenienza, data={"decision": decisione, CSRF_FIELD: gettone(client) if codice_ok else "sbagliato"})


@pytest.mark.parametrize("provenienza", ALTRE)
def test_una_provenienza_diversa_non_lascia_traccia(stato, provenienza):  # noqa: F811
    visitatore = manda(browser(), "GET", f"/login?next={INVITO}", provenienza)
    assert visitatore.status_code == 200 and visitatore.text == browser().get(f"/login?next={INVITO}").text
    stato.utente = utente("studio")
    entrato = manda(browser("buona"), "GET", f"/login?next={INVITO}", provenienza)
    assert (entrato.status_code, entrato.headers["location"]) == (303, INVITO)
    risposta = rispondi(provenienza)
    assert risposta.status_code == 404 and "Riapri il link dell’invito" in risposta.text
    for testo in (visitatore.text, risposta.text):
        assert LINK not in testo and SEGNO not in testo


@pytest.mark.parametrize("provenienza", SUE)
def test_dalla_propria_pagina_torna_solo_il_link_pulito(stato, provenienza):  # noqa: F811
    visitatore = manda(browser(), "GET", f"/login?next={INVITO}", provenienza)
    stato.utente = utente("studio")
    entrato = manda(browser("buona"), "GET", f"/login?next={INVITO}", provenienza)
    assert entrato.status_code == 303 and entrato.headers["location"] == PAGINA
    for risposta in (visitatore, rispondi(provenienza), rispondi(provenienza, "reject")):
        assert SEGNO not in risposta.text and "no-store" in risposta.headers["cache-control"]
        assert set(re.findall(r"""["']([^"']*%s[^"']*)["']""" % LINK, risposta.text)) == {PAGINA}
        assert "invite_resume" not in risposta.headers.get("set-cookie", "")  # il riferimento non rinasce e non si allunga


def test_un_codice_lunghissimo_non_rompe_la_pagina(stato):  # noqa: F811
    lungo = f"/app/invite/studio/accept/{'a' * 60_000}"
    assert manda(browser(), "GET", f"/login?next={INVITO}", SITO + lungo).status_code == 200
    stato.utente = utente("studio")
    assert rispondi(SITO + lungo).status_code == 404


def test_l_accesso_non_dice_se_l_invito_esiste(stato, monkeypatch):  # noqa: F811
    """Per rispondere non si cerca nessun invito: uno vero e uno inventato danno la stessa pagina."""
    def vietato(*_a, **_k):
        raise AssertionError("l'invito non va cercato")
    monkeypatch.setattr(invitations_ui, "get_invitation", vietato)
    monkeypatch.setattr(invitations_ui, "_invite_by_id", vietato)
    altro = PAGINA.replace(LINK, "Z" * len(LINK))
    una, altra = (manda(browser(), "GET", f"/login?next={INVITO}", SITO + p).text.replace(p, "") for p in (PAGINA, altro))
    assert una == altra
    stato.utente = utente("studio")
    una, altra = (rispondi(SITO + p).text.replace(p, "") for p in (PAGINA, altro))
    assert una == altra


@pytest.mark.parametrize("decisione", ["accept", "reject"])
def test_senza_il_codice_del_modulo_la_risposta_resta_rifiutata(stato, decisione):  # noqa: F811
    stato.utente = utente("studio")
    risposta = rispondi(SITO + PAGINA, decisione, codice_ok=False)
    assert risposta.status_code == 403 and LINK not in risposta.text


@pytest.mark.parametrize("ruolo", ["business", None])
def test_chi_non_puo_rispondere_e_fermato_come_prima(stato, ruolo):  # noqa: F811
    stato.utente = utente(ruolo) if ruolo else None
    risposta = rispondi(SITO + PAGINA)
    assert risposta.status_code == (403 if ruolo else 303) and LINK not in risposta.text
    assert ruolo or risposta.headers["location"].startswith("/login?")


@pytest.mark.parametrize("ruolo", ["winery", "studio", "collaborator", "admin", "business"])
def test_l_account_sbagliato_non_risponde_e_non_sa_a_chi_era_destinato(stato, monkeypatch, ruolo):  # noqa: F811
    pagina = apri(monkeypatch, ruolo, DESTINATARIO).body.decode()
    assert "destinato a un altro indirizzo" in pagina and DECIDI not in pagina and DESTINATARIO not in pagina


def test_il_riferimento_dura_ancora_trenta_minuti(stato, monkeypatch):  # noqa: F811
    risposta = apri(monkeypatch, "studio", DESTINATARIO)
    assert "Max-Age=1800" in risposta.headers["set-cookie"]
