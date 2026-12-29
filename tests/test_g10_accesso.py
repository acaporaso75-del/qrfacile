"""L'invito non si perde quando si passa dalla registrazione all'accesso, e se il browser non lo ricorda più si spiega come ritrovarlo."""
import re

import pytest

from qrfacile_app import auth_routes, invitations_ui
from tests.test_g8_centro_inviti import centro, riga
from tests.test_g6_sito_accesso import SITO, browser, stato, utente  # noqa: F401 - fixture compresa
from tests.test_g8_accesso import ESTERNI, INVITO, LINK, TIPI, aperto  # noqa: F401 - fixture compresa
from tests.test_g9_accesso import GIA_USATA, RITROVA, accedi, indirizzi

DECIDI, CENTRO = "/app/invite/decide", "/app/invitations"
STUDIO = f"/app/invite/studio/accept/{LINK}"
RUOLI = ["winery", "studio", "collaborator", "admin"]


def riquadro(risposta):
    return risposta.text.split("<main", 1)[1].split("</main", 1)[0]


# --- «Accedi» e «Ho già un account» nella registrazione dello studio ---------------------------


def verso_l_accesso(risposta):
    """Le destinazioni di «Accedi» in testata e di «Ho già un account» nel modulo."""
    return re.findall(r"""<a class=["']btn["'] href=["']([^"']*)["'][^>]*>\s*(?:Accedi|Ho già un account)\s*</a>""", risposta.text)


@pytest.mark.parametrize("richiesta", [{"next": STUDIO}, {"next": f"{STUDIO}/?da=posta"}, {"next": INVITO}, {"invite": LINK}])
def test_dalla_registrazione_studio_si_accede_con_l_invito_e_senza_codice(aperto, richiesta):  # noqa: F811
    risposta = aperto().get("/register-studio", params=richiesta)
    assert verso_l_accesso(risposta) == [RITROVA] * 2
    assert not [x for x in indirizzi(risposta.text) if LINK in x]


@pytest.mark.parametrize("richiesta, attesa", [
    ({"next": STUDIO}, f"/login?next={STUDIO}"), ({"invite": LINK}, f"/login?next={STUDIO}"), ({"next": INVITO}, RITROVA),
    ({"next": "/app/billing"}, "/login?next=/app/billing"), ({}, "/login"), *(({"next": e}, "/login") for e in ESTERNI)])
def test_se_l_invito_non_e_stato_aperto_qui_vale_l_indirizzo_chiesto(stato, richiesta, attesa):  # noqa: F811
    risposta = browser().get("/register-studio", params=richiesta)
    assert verso_l_accesso(risposta) == [attesa] * 2
    if LINK not in str(richiesta):
        assert LINK not in risposta.text


@pytest.mark.parametrize("chi, tipo", [("studio", "studio"), ("winery", "winery")])
def test_cantina_e_studio_seguono_la_stessa_regola(aperto, chi, tipo):  # noqa: F811
    chiesta = f"/app/invite/{tipo}/accept/{LINK}"
    for client, attesa in ((aperto(tipo), RITROVA), (browser(), f"/login?next={chiesta}")):
        testo = client.get(f"/register-{chi}", params={"next": chiesta}).text
        assert [x for x in indirizzi(testo) if x.startswith("/login")] == [attesa] * 2
        errore = client.get(f"/register-{chi}", params={**GIA_USATA, "next": chiesta})
        assert accedi(errore) == attesa  # con l'email già usata resta un solo «Accedi», accanto al campo
        assert [x for x in indirizzi(errore.text) if x.startswith("/login")] == [attesa]


# --- invito che questo browser non ricorda più ------------------------------------------------


def controlla_guida(risposta):
    assert risposta.status_code == 404 and risposta.headers["cache-control"] == "private, no-store"
    testo = riquadro(risposta)
    assert "Riapri il link dell’invito" in testo and "chiedi a chi ti ha invitato" in testo
    assert "chi.invita@example.invalid" not in risposta.text and "Cantina Prova" not in risposta.text
    return testo


def test_il_visitatore_sa_che_cosa_fare_e_puo_accedere(stato):  # noqa: F811
    testo = controlla_guida(browser().get(INVITO))
    assert indirizzi(testo) == [f"/login?next={CENTRO}", "/support"]


@pytest.mark.parametrize("ruolo", [*RUOLI, "business"])
def test_chi_e_entrato_va_al_centro_inviti(stato, ruolo):  # noqa: F811
    stato.utente = utente(ruolo)
    testo = controlla_guida(browser("buona").get(INVITO))
    assert indirizzi(testo) == ([] if ruolo == "business" else [CENTRO]) + ["/support"]  # all'azienda il Centro inviti è negato


def test_un_riferimento_falso_vale_come_nessuno(aperto):  # noqa: F811
    falso = aperto()
    falso.cookies.set(invitations_ui.RESUME_COOKIE, "7.firma-inventata")
    con, senza = falso.get(INVITO), browser().get(INVITO)
    assert (con.status_code, con.text) == (senza.status_code, senza.text)
    assert "set-cookie" not in con.headers  # nessun invito si allunga


def test_i_programmi_ricevono_ancora_un_errore(stato):  # noqa: F811
    risposta = browser().get(INVITO, headers={"accept": "application/json"})
    assert risposta.status_code == 404 and "riapri il link ricevuto" in risposta.json()["detail"]


@pytest.fixture
def risponde(stato, monkeypatch):  # noqa: F811
    monkeypatch.setattr(invitations_ui, "require_csrf", lambda *_a: None)

    def fai(provenienza=None, ruolo="studio"):
        stato.utente = utente(ruolo)
        intestazioni = {"origin": SITO, **({"referer": provenienza} if provenienza else {})}
        return browser("buona").post(DECIDI, data={"decision": "accept"}, headers=intestazioni)
    return fai


@pytest.mark.parametrize("tipo", TIPI)
def test_se_la_risposta_arriva_tardi_si_riapre_il_link_da_cui_si_viene(risponde, tipo):
    link = f"/app/invite/{tipo}/accept/{LINK}"
    testo = riquadro(risponde(f"{SITO}{link}?da=posta"))
    assert "La tua risposta non è stata registrata" in testo
    assert re.findall(r"""href=["']([^"']*)["'][^>]*>Riapri l’invito</a>""", testo) == [link]


@pytest.mark.parametrize("provenienza", [None, f"{SITO}{INVITO}", "https://altro.example.test/", f"https://altro.example.test{STUDIO}", "https://[rotto",
                                         f"{SITO}/app/invite/studio/accept/a/../../x", f"{SITO}//altro.example.test{STUDIO}"])
def test_senza_il_link_si_spiega_come_ritrovarlo(risponde, provenienza):
    risposta = risponde(provenienza)
    testo = controlla_guida(risposta)
    assert "La tua risposta non è stata registrata" in testo and "Riapri l’invito</a>" not in testo
    assert LINK not in risposta.text and "altro.example.test" not in risposta.text


# --- pagina di accesso ------------------------------------------------------------------------


def apri_l_invito(risposta):
    return re.findall(r"""<a [^>]*href=["']([^"']*)["'][^>]*>Apri l’invito</a>""", risposta.text)


@pytest.mark.parametrize("coda", ["", "/", "?da=posta"])
@pytest.mark.parametrize("tipo", TIPI)
def test_con_il_link_nell_indirizzo_l_accesso_apre_l_invito(stato, tipo, coda):  # noqa: F811
    link = f"/app/invite/{tipo}/accept/{LINK}"
    risposta = browser().get("/login", params={"next": link + coda})
    assert apri_l_invito(risposta) == [link] and "Prima di registrarti apri l’invito" in risposta.text
    assert [x for x in indirizzi(risposta.text) if LINK in x] == [link]  # solo il link stesso, mai dentro un altro indirizzo


def test_dalla_pagina_dell_invito_rimasta_aperta_l_accesso_ritrova_il_link(stato):  # noqa: F811
    risposta = browser().get("/login", params={"next": INVITO}, headers={"referer": f"{SITO}{STUDIO}"})
    assert apri_l_invito(risposta) == [STUDIO] and f'name="next" value="{STUDIO}"' in risposta.text
    assert [x for x in indirizzi(risposta.text) if LINK in x] == [STUDIO]


@pytest.mark.parametrize("chiesta, provenienza", [
    (INVITO, None), (INVITO, f"https://altro.example.test{STUDIO}"), (INVITO, "https://[rotto"), (INVITO, f"{SITO}/register-studio?next={STUDIO}"),
    ("/app/billing", f"{SITO}{STUDIO}"), ("", f"{SITO}{STUDIO}")])
def test_ogni_altra_provenienza_non_cambia_l_accesso(stato, chiesta, provenienza):  # noqa: F811
    risposta = browser().get("/login", params={"next": chiesta}, headers={"referer": provenienza} if provenienza else {})
    assert apri_l_invito(risposta) == [] and f'name="next" value="{chiesta}"' in risposta.text
    assert LINK not in risposta.text and "altro.example.test" not in risposta.text


def test_se_il_browser_ricorda_l_invito_non_serve_il_link(aperto):  # noqa: F811
    risposta = aperto().get("/login", params={"next": INVITO}, headers={"referer": f"{SITO}{STUDIO}"})
    assert apri_l_invito(risposta) == [] and f'name="next" value="{INVITO}"' in risposta.text and LINK not in risposta.text


def test_chi_e_gia_entrato_torna_al_link_da_cui_viene(stato):  # noqa: F811
    stato.utente = utente("studio")
    risposta = browser("buona").get("/login", params={"next": INVITO}, headers={"referer": f"{SITO}{STUDIO}"})
    assert (risposta.status_code, risposta.headers["location"]) == (303, STUDIO)


def test_l_accesso_non_guarda_se_l_email_esiste(stato, monkeypatch):  # noqa: F811
    """Un accesso rifiutato conserva l'invito e risponde allo stesso modo per ogni indirizzo."""
    monkeypatch.setattr(auth_routes, "_login_rate_limited", lambda *_a: True)
    una, altra = (browser().post("/login", data={"email": e, "password": "x", "next": STUDIO}, headers={"origin": SITO})
                  for e in ("ada@example.test", "nessuno@example.test"))
    assert (una.status_code, una.text) == (altra.status_code, altra.text)
    assert apri_l_invito(una) == [STUDIO]


# --- testi che promettono solo ciò che si trova nella pagina ----------------------------------


AZIENDE = "Azienda o professionista: biglietti da visita, QR Link e altri moduli."


@pytest.mark.parametrize("aperta", [True, False])
def test_l_accesso_parla_delle_aziende_solo_se_possono_registrarsi(stato, aperta):  # noqa: F811
    stato.accesi = {"link"} if aperta else set()
    testo = browser().get("/login").text
    assert "Cantina o studio grafico: etichette digitali vino." in testo
    assert (AZIENDE in testo) is aperta and ("/register-business" in testo) is aperta


INVITA = "<a class='btn btn-primary' href='/studio#studio-invite-form'>Invita una cantina</a>"


@pytest.mark.parametrize("ruolo", ["studio", "winery", "admin"])
def test_il_centro_inviti_vuoto_spiega_che_cosa_comparira(monkeypatch, ruolo):
    """Il collaboratore passa dal controllo dei permessi come studio, e come studio può invitare: vedi prova_g10_accesso.py."""
    pagina = centro(monkeypatch, ruolo)
    assert "Nessun invito." in pagina and "Qui troverai gli inviti" in pagina
    assert (INVITA in pagina) is (ruolo == "studio")  # la cantina ha il modulo qui sopra, l'admin non può invitare


@pytest.mark.parametrize("ruolo", ["studio", "winery", "admin"])
def test_con_un_invito_la_spiegazione_non_c_e(monkeypatch, ruolo):
    pagina = centro(monkeypatch, ruolo, riga())
    assert "Nessun invito." not in pagina and "Qui troverai gli inviti" not in pagina and INVITA not in pagina
