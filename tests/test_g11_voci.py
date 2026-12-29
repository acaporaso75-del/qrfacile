"""Matrice dei pulsanti, giro 11: testata lasciata vuota solo a chi e' entrato, stesso indirizzo con due codici, ruoli dell'invito non ricordato."""
from __future__ import annotations

import re

import pytest

from qrfacile_app import invitations_ui
from tests.test_button_matrix import CON_ACCESSO, TUTTI_DENTRO, matrice, vera  # noqa: F401 - fixture comprese
from tests.test_g6_sito_accesso import SITO, browser, stato, utente  # noqa: F401 - fixture compresa
from tests.test_g8_accesso import INVITO, LINK
from tests.test_g8_matrice import BARRA, TESTATA, clic, dove, premi, testata  # noqa: F401 - fixture compresa

CENTRO, DECIDI = "/app/invitations", "/app/invite/decide"
STUDIO = f"/app/invite/studio/accept/{LINK}"

# --- testata che la pagina lascia vuota soltanto a chi e' entrato --------------------------------

SCELTA = """azioni="" if utente else '<a class="btn" href="/login">Entra</a>'"""
APP = TESTATA + f'''

@router.get("/prezzi")
def prezzi(request: Request):
    utente = chi_e(request)
    return cornice("", {SCELTA}, area="/mia" if utente else "")
'''


def premuto(matrice, dati, pagina, ruolo="visitatore"):  # noqa: F811
    return premi(matrice, dati, clic(pagina, "Entra", "GET /login", BARRA), [("GET /login", 200, "")], ruolo=ruolo)


@pytest.fixture
def costruita(matrice, testata, monkeypatch):  # noqa: F811
    """La matrice dell'app inventata, dove «Entra» dei predefiniti e' solo per il visitatore, come nell'app vera (TOLTE_A)."""
    def fai(nome, testo):
        monkeypatch.setitem(matrice.TOLTE_A, (f"{nome}/pagine.py", "/login", "predefiniti"), tuple(TUTTI_DENTRO))
        return testata(nome, testo)
    return fai


def test_i_predefiniti_non_stanno_dove_il_visitatore_trova_quelli_della_pagina(matrice, costruita):  # noqa: F811
    dati = costruita("finta_g11", APP)
    assert dove(dati, "Entra", "prezzi") == ["/prezzi"]
    assert dove(dati, "Entra", "predefiniti") == ["/dubbio", "/listino", "/vetrina"]
    for pagina, funzione in (("/prezzi", "prezzi"), ("/listino", "predefiniti")):
        assert [v[1] for v in premuto(matrice, dati, pagina)[0]] == [funzione]
    assert premuto(matrice, dati, "/prezzi", "cantina")[0] == []  # chi e' entrato trova la sua area
    assert "/prezzi" in dove(dati, "Mia area", "predefiniti")


@pytest.mark.parametrize("scelta", [
    SCELTA.replace("if utente", "if leggi(request)"),  # non si sa per chi e' vuota
    SCELTA.replace("if utente", "if not utente"),  # vuota proprio per il visitatore
    SCELTA.replace("else ", "else leggi(request) or "),  # forse vuota anche per il visitatore
])
def test_nel_dubbio_le_due_voci_restano(costruita, scelta):
    testo = APP.replace(SCELTA, scelta) + "\n\ndef leggi(x): return x.query_params.get('a', '')\n"
    assert "/prezzi" in dove(costruita(f"finta_g11_{abs(hash(scelta))}", testo), "Entra", "predefiniti")


# --- lo stesso indirizzo risponde 200 o 404 ------------------------------------------------------

DUE = '''
from fastapi import APIRouter
from fastapi.responses import HTMLResponse

router = APIRouter()


def barra(x): return f'<div class="barra">{x}</div>'
def scritta(): return HTMLResponse(barra('<a class="btn" href="/casa">Casa</a>'))
def manca(): return HTMLResponse(barra('<a class="btn" href="/casa">Casa</a>'), status_code=404)


@router.get("/invito")
def invito(n: int = 0): return scritta() if n else manca()


@router.get("/solo")
def solo(): return scritta()


@router.get("/casa")
def casa(): ...
'''


def casa(matrice, dati, *aperta):  # noqa: F811
    risposte = [*(("GET /invito", stato, "") for stato in aperta), ("GET /casa", 200, "")]
    voci, motivi = premi(matrice, dati, clic("/invito", "Casa", "GET /casa", BARRA), risposte, ruolo="visitatore")
    return [v[1] for v in voci] or motivi


IN_ELENCO = DUE.replace("""'<a class="btn" href="/casa">Casa</a>'""", 'top_actions(("/casa", "Casa"))') + '''

def top_actions(*voci): return "".join(f'<a class="btn" href="{h}">{t}</a>' for h, t in voci)
'''


@pytest.mark.parametrize("nome, app", [("finta_g11_due", DUE), ("finta_g11_elenco", IN_ELENCO)])  # le pagine vere usano top_actions
def test_il_codice_visto_dal_browser_dice_quale_pagina_era(matrice, testata, nome, app):  # noqa: F811
    dati = testata(nome, app)
    assert casa(matrice, dati, 404) == ["manca"] and casa(matrice, dati, 200) == ["scritta"]
    assert casa(matrice, dati, 200, 404) == ["manca"]  # conta l'ultima apertura
    assert "ambiguo: 2 voci" in casa(matrice, dati)[0]  # apertura non registrata


@pytest.mark.parametrize("vecchio, nuovo", [
    ("status_code=404", "status_code=codice()"),
    ("def manca(): return HTMLResponse(", "def manca():\n    r = cambia()\n    r.status_code = 200\n    return HTMLResponse("),
])
def test_se_il_codice_non_si_legge_non_si_sceglie(matrice, testata, vecchio, nuovo):  # noqa: F811
    assert vecchio in DUE
    dati = testata(f"finta_g11_due_{abs(hash(nuovo))}", DUE.replace(vecchio, nuovo) + "\n\ndef codice(): return 404\ndef cambia(): ...\n")
    assert "ambiguo: 2 voci" in casa(matrice, dati, 404)[0]


# --- le voci vere --------------------------------------------------------------------------------


@pytest.mark.parametrize("file, funzione, testo, ruoli", [
    ("pricing_ui.py", "pricing_page", "Accedi", ["visitatore"]),
    ("invitations_ui.py", "_not_remembered_page", "Riapri l’invito", CON_ACCESSO),
    ("invitations_ui.py", "_not_remembered_page", "Centro inviti", CON_ACCESSO),
    ("invitations_ui.py", "_not_remembered_page", "Home", ["visitatore", *CON_ACCESSO, "business"]),
    ("studio_register_routes.py", "register_studio_get", "Accedi", ["visitatore", *CON_ACCESSO, "business"]),
    ("studio_register_routes.py", "register_studio_get", "Ho già un account", ["visitatore", *CON_ACCESSO, "business"]),
])
def test_i_ruoli_delle_voci_vere(vera, file, funzione, testo, ruoli):  # noqa: F811
    voci = [e for e in vera["elementi"] if (e["file"], e["funzione"], e["testo"], e["in_uso"]) == (f"qrfacile_app/{file}", funzione, testo, "si")]
    assert voci and all(e["ruoli"] == ruoli for e in voci)


@pytest.fixture(scope="module")
def codice(matrice):  # noqa: F811
    progetto = matrice.Progetto.da_cartella(matrice.Path(invitations_ui.__file__).parents[1], "qrfacile_app")
    return progetto, {f.nome: f for f in progetto.funzioni if f.nome in ("page_public", "pricing_page", "_landing", "_not_remembered_page")}


def test_i_prezzi_lasciano_vuota_la_testata_solo_a_chi_e_entrato(codice):
    progetto, f = codice
    tutti, visitatore = (progetto.con_parametro_vuoto(f["page_public"], "actions_html", visitatore=x) for x in (False, True))
    assert tutti - visitatore == {f["pricing_page"]}


def test_le_due_pagine_dell_invito_si_distinguono_dal_codice(matrice, codice):  # noqa: F811
    progetto, f = codice
    codici = {nome: {matrice.risposta_di_errore(progetto, x) for x in f[nome].nodi if getattr(x, "value", None) == "Home"} for nome in ("_landing", "_not_remembered_page")}
    assert codici == {"_landing": {False}, "_not_remembered_page": {True}}


# --- le pagine vere: chi non vede «Riapri l'invito» e «Centro inviti» (righe di TOLTE_A) ---------

RIAPRI, AL_CENTRO = "Riapri l’invito</a>", f"href='{CENTRO}'>Centro inviti</a>"


@pytest.fixture
def pagine(stato, monkeypatch):  # noqa: F811
    """(ripresa dell'invito, risposta arrivata tardi) per un ruolo, arrivando ogni volta dalla pagina dell'invito."""
    monkeypatch.setattr(invitations_ui, "require_csrf", lambda *_a: None)

    def fai(ruolo):
        stato.utente = utente(ruolo) if ruolo else None
        client, da = browser("buona" if ruolo else ""), {"origin": SITO, "referer": f"{SITO}{STUDIO}"}
        return client.get(INVITO, headers=da), client.post(DECIDI, data={"decision": "accept"}, headers=da)
    return fai


@pytest.mark.parametrize("ruolo", ["winery", "studio", "collaborator", "admin"])
def test_chi_puo_rispondere_vede_i_due_pulsanti(pagine, ruolo):
    ripresa, tardi = pagine(ruolo)
    assert (ripresa.status_code, tardi.status_code) == (404, 404)
    assert AL_CENTRO in ripresa.text and RIAPRI not in ripresa.text
    assert re.findall(r"href='([^']*)'>Riapri l’invito</a>", tardi.text) == [STUDIO]


@pytest.mark.parametrize("ruolo, codice", [("", 303), ("business", 403)])
def test_visitatore_e_azienda_non_li_vedono_mai(pagine, ruolo, codice):
    ripresa, tardi = pagine(ruolo)
    assert (ripresa.status_code, tardi.status_code) == (404, codice)  # la risposta e' respinta prima della pagina
    for risposta in (ripresa, tardi):
        assert RIAPRI not in risposta.text and AL_CENTRO not in risposta.text
    if not ruolo:
        assert tardi.headers["location"].startswith("/login")
