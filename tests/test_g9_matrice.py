"""Matrice dei pulsanti, giro 9: valori cambiati prima di essere letti, funzioni chiamate da un solo ramo, utente riletto in un ramo che finisce."""
from __future__ import annotations

import pytest

from tests.test_button_matrix import CON_ACCESSO, TUTTI_DENTRO, matrice, vera  # noqa: F401 - fixture comprese
from tests.test_g8_matrice import clic, premi, testata  # noqa: F401

APP = '''
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse

router = APIRouter()


def get_current_user(request): raise HTTPException(303)
def require_any_role(request, ruoli): ...
def leggi(x): ...


def chi_e(request):
    try:
        return get_current_user(request)
    except HTTPException:
        return None


@router.get("/scelta")
def scelta(request: Request):
    utente = chi_e(request)
    cambiato = '<a href="/aiuto">Solo fuori</a>'
    if utente and utente["nuovo"]:
        cambiato = '<a href="/aiuto">Nuovo</a>'
    elif utente:
        cambiato = '<a href="/aiuto">Vecchio</a>'
    a_meta = '<a href="/aiuto">Resta a qualcuno</a>'
    if utente and utente["nuovo"]:
        a_meta = ""
    letto = '<a href="/aiuto">Letto prima</a>'
    testata = letto
    if utente:
        letto = ""
    allungato = '<a href="/aiuto">Allungato</a>'
    if utente:
        allungato += "ciao"
    dentro_il_ramo = '<a href="/aiuto">Riusato nel ramo</a>'
    if utente:
        dentro_il_ramo = dentro_il_ramo + "ciao"
    try:
        fragile = '<a href="/aiuto">Forse saltato</a>'
        if utente:
            leggi(utente)
            fragile = ""
    except ValueError:
        pass
    return HTMLResponse(cambiato + a_meta + testata + letto + allungato + dentro_il_ramo + fragile)


def bottone(n): return f'<a href="/aiuto?n={n}">Solo del lotto</a>'
def comune(n): return f'<a href="/aiuto?c={n}">Da tutti e due</a>'
def passata(n): return f'<a href="/aiuto?p={n}">Passata ad altri</a>'
def usa(f): return f(1)


def scheda(numero=None):
    if numero is None:
        pezzo = comune(0)
    else:
        pezzo = bottone(numero) + comune(numero) + passata(numero)
    return pezzo


@router.get("/guida")
def guida(): return HTMLResponse(scheda() + usa(passata))


@router.get("/app/lotto/{n}")
def lotto(request: Request, n: int):
    require_any_role(request, ("winery",))
    return HTMLResponse(scheda(n))


def centro(request, nome):
    pass


@router.get("/app/centro")
def centro_inviti(request: Request):
    try: utente = require_any_role(request, ("winery", "studio"))
    except HTTPException as errore:
        if errore.status_code != 403: raise
        utente = chi_e(request)
        return HTMLResponse(utente["nome"], status_code=403)
    invito = ""
    if str(utente.get("role")) == "winery":
        invito = '<a href="/aiuto">Invita</a>'
    return HTMLResponse(invito)


@router.get("/app/dubbio")
def dubbio(request: Request):
    try: altro = require_any_role(request, ("winery", "studio"))
    except HTTPException:
        altro = chi_e(request)
    invito = ""
    if str(altro.get("role")) == "winery":
        invito = '<a href="/aiuto">Invita nel dubbio</a>'
    return HTMLResponse(invito)


@router.get("/app/raccolto")
def raccolto(request: Request):
    altro = require_any_role(request, ("winery", "studio"))
    try:
        if altro["strano"]:
            altro = chi_e(request)
            return leggi(altro)
    except ValueError:
        pass
    invito = ""
    if str(altro.get("role")) == "winery":
        invito = '<a href="/aiuto">Invita dopo un errore</a>'
    return HTMLResponse(invito)


class Manca(HTTPException):
    def __init__(self, via, detto):
        super().__init__(409, "Manca")
        self.via, self.detto = via, detto


class Sbagliato(HTTPException):
    def __init__(self):
        super().__init__(409, "Sbagliato")
        self.via, self.detto = "/aiuto", "Chiedi aiuto"


class Incerto(HTTPException):
    def __init__(self, dove, detto):
        super().__init__(409, "Incerto")
        self.dove, self.detto = dove, detto


def pronto(n):
    if leggi(n): raise Manca("/guida", "Apri la guida")
    if leggi(n): raise Manca(f"/app/lotto/{n}", "Apri il lotto")
    if leggi(n): raise Sbagliato()
    if leggi(n): raise Incerto(leggi(n), "Apri qualcosa")


def rimedio(errore): return HTMLResponse(f'<div class="rimedio"><a class="via" href="{errore.via}">{errore.detto}</a></div>')
def incerto(errore): return HTMLResponse(f'<div class="incerto"><a class="via" href="{errore.dove}">{errore.detto}</a></div>')


@router.get("/app/pronto/{n}")
def pagina_pronto(request: Request, n: int):
    require_any_role(request, ("winery",))
    try: return pronto(n)
    except (Manca, Sbagliato) as errore: return rimedio(errore)


@router.get("/app/incerto/{n}")
def pagina_incerta(request: Request, n: int):
    require_any_role(request, ("winery",))
    try: return pronto(n)
    except Incerto as errore: return incerto(errore)


@router.get("/aiuto")
def aiuto(): ...
'''


@pytest.fixture(scope="module")
def dati(testata):  # noqa: F811
    return testata("finta_g9", APP)


@pytest.fixture(scope="module")
def voci(dati):
    return {e["testo"]: e for e in dati["elementi"] if e["in_uso"] == "si"}


@pytest.mark.parametrize("testo, ruoli", [
    ("Solo fuori", ["visitatore"]), ("Nuovo", TUTTI_DENTRO), ("Vecchio", TUTTI_DENTRO),
    # nel dubbio la voce resta a tutti
    *((t, ["visitatore", *TUTTI_DENTRO]) for t in ("Resta a qualcuno", "Letto prima", "Allungato", "Riusato nel ramo", "Forse saltato")),
])
def test_un_valore_cambiato_prima_di_essere_letto(voci, testo, ruoli):
    assert voci[testo]["ruoli"] == ruoli


@pytest.mark.parametrize("testo, pagine", [
    ("Solo del lotto", ["/app/lotto/{n}"]),
    ("Da tutti e due", ["/app/lotto/{n}", "/guida"]),
    ("Passata ad altri", ["/app/lotto/{n}", "/guida"]),  # la funzione e' anche passata a un'altra: non si sa chi la chiama
])
def test_una_funzione_chiamata_da_un_solo_ramo_sta_solo_in_quelle_pagine(voci, testo, pagine):
    assert sorted(voci[testo]["_pagine"]) == pagine
    assert ("visitatore" in voci[testo]["ruoli"]) is ("/guida" in pagine)


@pytest.mark.parametrize("testo, ruoli", [
    ("Invita", ["cantina"]),  # il ramo che rilegge l'utente finisce con return
    ("Invita nel dubbio", ["cantina", "studio", "collaboratore"]),  # qui prosegue
    ("Invita dopo un errore", ["cantina", "studio", "collaboratore"]),  # l'errore salta il return
])
def test_l_utente_riletto_in_un_ramo_che_finisce_non_conta_dopo(voci, testo, ruoli):
    assert voci[testo]["ruoli"] == ruoli


def _rimedio(matrice, dati, pagina, testo, via, query=(), classe="rimedio"):  # noqa: F811
    visto = {**clic(pagina, testo, f"GET {via}", (("div", [classe]), ("a", ["via"]))), "query": list(query)}
    return [(funzione, esito["esito"]) for _, funzione, esito in premi(matrice, dati, visto, [(f"GET {via}", 200, "")])[0]]


@pytest.mark.parametrize("testo, via, query, trovata", [
    ("Apri la guida", "/guida", (), True), ("Apri il lotto", "/app/lotto/…", (), True), ("Chiedi aiuto", "/aiuto", (), True),
    ("Apri la guida", "/guida", (("n", "…"),), False),  # l'errore scrive l'indirizzo senza query
    ("Apri la guida", "/app/pronto/…", (), False), ("Parole mai scritte", "/altro", (), False),
])
def test_il_pulsante_scritto_da_un_errore(matrice, dati, testo, via, query, trovata):  # noqa: F811
    assert _rimedio(matrice, dati, "/app/pronto/…", testo, via, query) == ([("rimedio", "provato")] if trovata else [])


def test_se_un_errore_non_dice_l_indirizzo_non_si_indovina(dati):
    indirizzi = {e["funzione"]: e["_indirizzi"] for e in dati["elementi"] if e["funzione"] in ("rimedio", "incerto")}
    assert indirizzi["incerto"] == [] and len(indirizzi["rimedio"]) == 3


@pytest.mark.parametrize("vecchio, nuovo", [
    ("def pronto(n):", "def cambia(errore): errore.via = leggi(1)\n\n\ndef pronto(n):"),  # il campo cambia altrove
    ("def pronto(n):", "class Peggio(Manca): ...\n\n\ndef pronto(n):"),  # una classe derivata
    ("def pronto(n):", "ALTRO = [Manca]\n\n\ndef pronto(n):"),  # la classe passa di mano
    ("except (Manca, Sbagliato) as errore: return rimedio(errore)", "except (Manca, Sbagliato) as errore: return rimedio(errore)\n    return rimedio(leggi(n))"),
])
def test_un_errore_usato_in_altro_modo_lascia_il_dubbio(testata, vecchio, nuovo):  # noqa: F811
    assert vecchio in APP
    nome = f"finta_g9_{abs(hash(nuovo))}"
    (voce,) = [e for e in testata(nome, APP.replace(vecchio, nuovo))["elementi"] if e["funzione"] == "rimedio"]
    assert voce["_indirizzi"] == []


@pytest.mark.parametrize("file, testo, pagine, ruoli", [
    ("email_verification_ui.py", "Accedi e chiedi una nuova email", ["/verify-email/{token}"], ["visitatore"]),
    ("email_verification_ui.py", "Chiedi una nuova email", ["/verify-email/{token}"], TUTTI_DENTRO),
    ("gs1_ui.py", "Apri Formati ed EAN", ["/app/wine/{wine_id}/retro", "/app/wine/{wine_id}/stampa"], CON_ACCESSO),
    ("invitations_ui.py", "Crea invito", ["/app/invitations"], ["cantina"]),
    ("invitations_ui.py", "Apri la cantina", ["/app/invitations"], ["studio", "collaboratore", "admin"]),
    ("invitations_ui.py", "Revoca accesso", ["/app/invitations"], ["cantina", "studio", "collaboratore"]),
])
def test_le_voci_vere_dei_rami_del_giro_9(vera, file, testo, pagine, ruoli):  # noqa: F811
    (voce,) = [e for e in vera["elementi"] if e["file"] == f"qrfacile_app/{file}" and e["testo"] == testo and e["in_uso"] == "si"]
    assert (voce["pagine"], voce["ruoli"]) == (pagine, ruoli)
