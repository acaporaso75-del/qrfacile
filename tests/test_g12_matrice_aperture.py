"""Matrice dei pulsanti, giro 12: con piu' richieste uguali nello stesso controllo non ci si ferma alla prima."""
from __future__ import annotations

import pytest

from tests.test_button_matrix import (  # noqa: F401 - fixture compresa
    DUE_PAGINE,
    GIRO,
    PROVE_VETRINA,
    SHA_PROVA,
    _clic,
    _progetto_finto,
    _riga,
    matrice,
)
from tests.test_g8_matrice import (  # noqa: F401 - fixture compresa
    BARRA,
    clic,
    premi,
    testata,
)
from tests.test_g11_voci import DUE

BUONA, ERRORE, CASA = ("GET /invito", 200, ""), ("GET /invito", 404, ""), ("GET /casa", 200, "")


@pytest.fixture(scope="module")
def due_codici(testata):  # noqa: F811
    return testata("finta_g12_due", DUE)


@pytest.mark.parametrize("risposte, altri, funzione", [
    ([BUONA, CASA, ERRORE, CASA], 0, None),  # il clic puo' essere l'una o l'altra richiesta: non si sceglie
    ([ERRORE, CASA, BUONA, CASA], 0, None),
    ([ERRORE, CASA, ERRORE, CASA], 0, "manca"),  # qualunque sia, la pagina era la stessa
    ([BUONA, CASA, CASA], 0, "scritta"),
    ([BUONA, CASA, ERRORE, CASA], 1, "manca"),  # la prima richiesta e' del clic precedente
    ([ERRORE, CASA, BUONA, CASA], 1, "scritta"),
    ([BUONA, CASA, ERRORE], 1, None),  # due clic, una sola richiesta registrata
])
def test_due_aperture_con_codici_diversi(matrice, due_codici, risposte, altri, funzione):  # noqa: F811
    altro = clic("/invito", "Altro", "GET /casa", BARRA)
    voci, motivi = premi(matrice, due_codici, clic("/invito", "Casa", "GET /casa", BARRA), risposte, ruolo="visitatore", altri=[altro] * altri)
    assert [v[1] for v in voci] == ([funzione] if funzione else [])
    assert funzione or "ambiguo: 2 voci" in motivi[0]


@pytest.mark.parametrize("stati, funzione", [((200, 409), None), ((409, 200), None), ((409, 409), "pagina_del_problema"), ((200, 200), "pagina_del_link")])
def test_due_azioni_con_esiti_diversi(matrice, tmp_path_factory, stati, funzione):  # noqa: F811
    dati = _progetto_finto(matrice, tmp_path_factory, "g12_" + "_".join(map(str, stati)), DUE_PAGINE)
    via, posto = "/app/inviti/…/rimanda", (("div", ["card"]), ("a", ["btn"]))
    premuti = [_clic("/app/inviti", "Reinvia", f"POST {via}", (("form", []), ("button", [])))] * 2 + [_clic(via, "Centro inviti", "GET /app/inviti", posto)]
    risposte = [{"richiesta": r, "stato": s, "verso": ""} for stato in stati for r, s in ((f"POST {via}", stato), ("GET /app/inviti", 200))]
    riga = {**_riga("prova_premi", "Centro inviti", "arrivo", pagina=via), "destinazione": "", "premuti": premuti, "risposte": risposte}
    registro = 'INFO: "POST /app/inviti/7/rimanda HTTP/1.1" 200 OK\nINFO: "GET /app/inviti HTTP/1.1" 200 OK'
    esiti, _ = matrice.abbina(dati, {"commit": SHA_PROVA, "controlli": [riga]}, matrice.Prove({"p": PROVE_VETRINA}), matrice.richieste_da_log(registro), GIRO)
    voci = {e["id"]: e["funzione"] for e in dati["elementi"]}
    assert [voci[i] for i in esiti] == ([funzione] if funzione else [])


@pytest.mark.parametrize("aperture, quale, atteso", [
    ((200, 404), 0, False), ((200, 404), 1, True), ((404, 200), 0, True), ((404, 200), 1, False),
    ((404,), 0, None), ((200, 404, 404), 1, True), ((200, 404, 404), 0, None), ((), 0, None),
])
def test_ogni_clic_ha_la_sua_richiesta(matrice, aperture, quale, atteso):  # noqa: F811
    """Due clic uguali: quello indicato vale per il suo posto, non per il primo che gli somiglia."""
    premuti = [clic("/invito", "Casa", "GET /casa", BARRA) for _ in range(2)]
    risposte = [{"richiesta": r, "stato": s, "verso": ""} for stato in aperture for r, s in (("GET /invito", stato), ("GET /casa", 200))]
    if aperture == (404,):  # aperta prima del controllo, poi riaperta: la richiesta del primo clic non e' registrata
        risposte = risposte[:0:-1] + risposte[:1]
    assert matrice._aperta_con_errore({"premuti": premuti, "risposte": risposte}, premuti[quale]) is atteso
