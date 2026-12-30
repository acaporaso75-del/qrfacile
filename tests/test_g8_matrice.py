"""Matrice dei pulsanti: indirizzi composti da piu' dizionari, rimandi dichiarati, un solo motore e chi vede il modulo di uscita."""
from __future__ import annotations

import ast
import json
import sys

import pytest
from fastapi import FastAPI

from tests.test_button_matrix import GIRO, SCRIPT, SHA_PROVA, TUTTI_DENTRO, matrice, vera  # noqa: F401 - fixture comprese

APP = '''
from fastapi import APIRouter, Request

router = APIRouter()


def require_any_role(request, ruoli): ...
def leggi(n): ...


def indirizzi(n):
    base = f"/app/cosa/{n}"
    return {"a": f"{base}/dati#primo", "b": f"{base}/dati#secondo", "nome": base}


def righe(n):
    vie = {**indirizzi(n), "nome": "/aiuto"}
    return '<div class="righe">' + "".join(
        f'<a href="{vie[r["passo"]]}"><b>{r["nome"]}</b>{" — " + r["perche"] if r["perche"] else ""}</a>' for r in leggi(n)) + "</div>"


@router.get("/app/cosa/{n}/controllo")
def controllo(request: Request, n: int):
    require_any_role(request, ("winery",))
    return righe(n)


@router.get("/app/cosa/{n}/altro")
def altro(request: Request, n: int):
    require_any_role(request, ("winery", "studio"))
    return "niente"


@router.get("/app/cosa/{n}/dati")
def dati(request: Request, n: int): require_any_role(request, ("winery", "studio"))


@router.get("/app/cosa/{n}")
def cosa(request: Request, n: int): require_any_role(request, ("winery",))


@router.get("/aiuto")
def aiuto(): ...


@router.get("/prezzi")
def prezzi(): return '<div class="listino"><form class="paga" method="post" action="/paga"><button class="compra">Compra</button></form></div>'


@router.get("/offerte")
def offerte(): return '<div class="offerta"><form class="sconto" method="post" action="/paga"><button class="subito">Compra</button></form></div>'


@router.post("/paga")
def paga(): ...


@router.get("/login")
def login(): ...


def scritta_dopo(n):
    vie = indirizzi(n)
    vie["a"] = leggi(n)
    return f'<a href="{vie[leggi(n)]}">Scritta dopo</a>'


def aggiornata(n):
    vie = {**indirizzi(n)}
    vie.update(leggi(n))
    return f'<a href="{vie[leggi(n)]}">Aggiornata</a>'


def ignota(n):
    vie = {**indirizzi(n), **leggi(n)}
    return f'<a href="{vie[leggi(n)]}">Ignota</a>'


def ricevuta(vie, n): return f'<a href="{vie[leggi(n)]}">Ricevuta</a>'
def chiave_ignota(n): return f'<a href="{ {**indirizzi(n), leggi(n): "/aiuto"}[leggi(n)]}">Chiave ignota</a>'
def diretta(n): return f'<a href="{ {**indirizzi(n), "b": "/aiuto"}[leggi(n)]}">Diretta</a>'


@router.get("/app/dubbi/{n}")
def dubbi(request: Request, n: int):
    require_any_role(request, ("winery",))
    return scritta_dopo(n) + aggiornata(n) + ignota(n) + ricevuta(leggi(n), n) + chiave_ignota(n) + diretta(n)
'''
PROVE = '''
def prova_premi(nav, page, pagina, nome, atteso):
    with nav.controllo(pagina, nome, atteso):
        page.get_by_role("link", name=nome).click()
        expect(page).to_have_url("x")

def prova_scaduta(nav, page, db, pagina, nome, atteso):
    with nav.controllo(pagina, nome, atteso):
        page.get_by_role("button", name=nome).click()
        expect(page).to_have_url("x")
        assert ordini(db) == []

def prova_scaduta_senza_ordini(nav, page, db, pagina, nome, atteso):
    with nav.controllo(pagina, nome, atteso):
        page.get_by_role("button", name=nome).click()
        assert ordini(db) == []

def prova_senza_controllo(nav, page, db, pagina, nome, atteso):
    with nav.controllo(pagina, nome, atteso):
        assert ordini(db) == []
        page.get_by_role("button", name=nome).click()
        expect(page).to_have_url("x")

def prova_solo_a_volte(nav, page, db, pagina, nome, atteso):
    with nav.controllo(pagina, nome, atteso):
        page.get_by_role("button", name=nome).click()
        expect(page).to_have_url("x")
        if nome == "altro":
            assert ordini(db) == []
'''
COLONNE = ("file", "funzione", "testo", "destinazione", "pagina", "ruolo", "verso", "prova", "controllo", "motivo")
RIGA = dict(zip(COLONNE, ("finta_g8/pagine.py", "prezzi", "Compra", "/paga", "/prezzi", "visitatore", "/login?next&expired",
                          "prova_scaduta", "ordini(db) == []", "Con la sessione scaduta si torna all'accesso")))


@pytest.fixture(scope="module")
def costruita(matrice, tmp_path_factory):  # noqa: F811
    """Costruisce la matrice dell'app inventata, con le righe dei rimandi attesi che si vogliono provare."""
    radice = tmp_path_factory.mktemp("g8")
    (radice / "finta_g8").mkdir()
    (radice / "tests").mkdir()
    (radice / "finta_g8/__init__.py").write_text("", encoding="utf-8")
    (radice / "finta_g8/pagine.py").write_text(APP, encoding="utf-8")
    sys.path.insert(0, str(radice))
    from finta_g8.pagine import router

    app = FastAPI()
    app.include_router(router)

    def fai(*righe):
        testo = "\n".join("\t".join(r[c] for c in COLONNE) for r in (dict(zip(COLONNE, COLONNE)), *righe)) + "\n"
        (radice / "tests/g8_effetti_attesi.tsv").write_text(testo, encoding="utf-8")
        progetto = matrice.Progetto.da_cartella(radice, "finta_g8")
        return matrice.costruisci(radice, progetto, matrice.rotte_app(app), sha=SHA_PROVA)

    yield fai
    sys.path.remove(str(radice))


def registro(clic, risposte):
    vie = {clic["pagina"].replace("…", "7"), *(r[0].partition(" ")[2].replace("…", "7") for r in risposte)}
    return "\n".join(f'INFO: "{m} {v} HTTP/1.1" 200 OK' for v in vie for m in ("GET", "POST"))


def premi(matrice, dati, clic, risposte, *, ruolo="cantina", prova="prova_premi", atteso="arrivo", esito="riuscita", altri=()):  # noqa: F811
    riga = {"pagina": clic["pagina"], "elemento": clic["pulsante"], "ruolo": ruolo, "vista": "desktop", "prova": f"{prova}-desktop", "atteso": atteso,
            "esito": esito, "ottenuto": "come atteso" if esito == "riuscita" else "ordini: 1", "destinazione": "", "premuti": [*altri, clic],
            "risposte": [dict(zip(("richiesta", "stato", "verso"), r)) for r in risposte]}
    log = registro(clic, risposte)
    esiti, scarti = matrice.abbina(dati, {"commit": SHA_PROVA, "controlli": [riga]}, matrice.Prove({"p": PROVE}), matrice.richieste_da_log(log), GIRO, matrice.errori_da_log(log))
    voci = {e["id"]: e for e in dati["elementi"]}
    return [(voci[i]["testo"], voci[i]["funzione"], v["ruoli"][ruolo][SHA_PROVA]) for i, v in esiti.items()], [s["motivo"] for s in scarti]


def clic(pagina, pulsante, destinazione, posizione, ancora=""):
    return {"pagina": pagina, "pulsante": pulsante, "destinazione": destinazione, "schema": "http", "dominio": "", "sito": "", "query": [], "ancora": ancora,
            "posizione": [{"tag": t, "id": "", "classi": c} for t, c in posizione]}


# --- indirizzi scelti con una chiave ------------------------------------------------------------

RIGHE, CONTROLLO = (("div", ["righe"]), ("a", [])), "/app/cosa/…/controllo"


def test_un_dizionario_che_ne_allarga_un_altro_si_legge_tutto(costruita):
    voci = {e["testo"]: e["_indirizzi"] for e in costruita()["elementi"] if e["funzione"] in ("righe", "scritta_dopo", "aggiornata", "ignota", "ricevuta", "chiave_ignota", "diretta")}
    vie = {t: [x.split("}")[-1] if "}" in x else x.split("\ue011")[-1] for x in v] for t, v in voci.items()}
    for testo in [t for t in vie if t.startswith("{")]:
        assert sorted(vie[testo]) == ["/aiuto", "/dati#primo", "/dati#secondo"]  # "nome" e' riscritto: la sua prima via non c'e' piu'
    assert sorted(vie["Diretta"]) == ["", "/aiuto", "/dati#primo"]
    # se una parte non si legge, o cambia dopo, non si sa quali indirizzi ci sono
    assert all(vie[t] == [] for t in ("Scritta dopo", "Aggiornata", "Ignota", "Ricevuta", "Chiave ignota"))


def test_le_righe_con_testo_e_destinazione_dinamici_si_abbinano(matrice, costruita):  # noqa: F811
    dati = costruita()
    for testo, via, ancora in (("Energia", "/app/cosa/…/dati", "primo"), ("Energia — Verifica il valore", "/app/cosa/…/dati", "secondo"), ("Nome — Chiedi", "/aiuto", "")):
        voci, scarti = premi(matrice, dati, clic(CONTROLLO, testo, f"GET {via}", RIGHE, ancora), [(f"GET {via}", 200, "")])
        assert not scarti, (testo, scarti)
        (voce,) = voci
        assert voce[1] == "righe" and (" — " in voce[0]) is (" — " in testo)


@pytest.mark.parametrize("pagina, via, ancora, posto, ruolo", [
    ("/app/cosa/…/altro", "/app/cosa/…/dati", "primo", RIGHE, "cantina"),  # stesso testo su un'altra pagina
    (CONTROLLO, "/app/cosa/…/dati", "terzo", RIGHE, "cantina"),  # altra sezione
    (CONTROLLO, "/app/cosa/…/dati", "", RIGHE, "cantina"),
    (CONTROLLO, "/app/cosa/…", "", RIGHE, "cantina"),  # l'indirizzo che la seconda scrittura ha tolto
    (CONTROLLO, "/app/cosa/…/altro", "", RIGHE, "cantina"),  # altra destinazione
    (CONTROLLO, "/app/cosa/…/dati", "primo", (("div", ["altre"]), ("a", [])), "cantina"),  # altro posto della pagina
    (CONTROLLO, "/app/cosa/…/dati", "primo", RIGHE, "studio"),  # ruolo che non apre la pagina
])
def test_le_righe_dinamiche_non_si_abbinano_ad_altro(matrice, costruita, pagina, via, ancora, posto, ruolo):  # noqa: F811
    voci, scarti = premi(matrice, costruita(), clic(pagina, "Energia", f"GET {via}", posto, ancora), [(f"GET {via}", 200, "")], ruolo=ruolo)
    assert not voci and len(scarti) == 1


def test_fra_due_varianti_vale_la_piu_lunga_solo_se_allarga_l_altra(matrice):  # noqa: F811
    """"{base}/d/{x}" e "{schema}://{host}/d/{x}" somigliano allo stesso indirizzo: quale delle due l'abbia scritto non si sa."""
    def candidate(*testi):
        return [({"_testo": t, "_nome": "", "_destinazione": "", "testo_dinamico": True, "dinamica": True}, matrice.POSSIBILE, matrice.CERTO) for t in testi]

    a, b, c = (matrice.din(x) for x in "abc")
    scelte = matrice._variante(candidate(a, f"{a} — {b}"), {"destinazione": "GET /x"})
    assert [e["_testo"] for e, *_ in scelte] == [f"{a} — {b}"]
    for testi in ((f"{a}/d/{b}", f"{c}://{a}/d/{b}"), (a, b), (a, f"{a}{b}")):
        assert len(matrice._variante(candidate(*testi), {"destinazione": "GET /x"})) == 2


# --- rimandi dichiarati --------------------------------------------------------------------------

COMPRA = clic("/prezzi", "Compra", "POST /paga", (("div", ["listino"]), ("form", ["paga"]), ("button", ["compra"])))
RIMANDO = [("POST /paga", 303, "/login?next&expired"), ("GET /login", 200, "")]
RIFIUTO = "la prova verifica un rifiuto, non l'azione riuscita"


def test_un_rimando_dichiarato_vale_per_il_ruolo_della_riga(matrice, costruita):  # noqa: F811
    dati = costruita(RIGA)
    assert dati["avvisi"] == []
    voci, scarti = premi(matrice, dati, COMPRA, RIMANDO, ruolo="visitatore", prova="prova_scaduta", atteso="chiede di entrare, senza creare ordini")
    assert not scarti and {v[1] for v in voci} == {"prezzi"} and {v[0] for v in voci} == {"Compra", ""}  # il pulsante e il suo modulo
    assert all(v[2]["esito"] == "provato" and v[2]["controlli"][0]["effetto_dichiarato"] == RIGA["motivo"] for v in voci)


@pytest.mark.parametrize("righe, cambia, risposte", [
    ((), {}, RIMANDO),  # nessuna riga: un rifiuto resta un rifiuto
    ((RIGA,), {"ruolo": "cantina"}, RIMANDO),
    ((RIGA,), {"prova": "prova_senza_controllo"}, RIMANDO),
    ((RIGA,), {"prova": "prova_scaduta_senza_ordini"}, RIMANDO),  # il nome comincia uguale, ma e' un'altra prova
    (({**RIGA, "prova": "prova_senza_controllo"},), {"prova": "prova_senza_controllo"}, RIMANDO),  # controlla prima di premere
    (({**RIGA, "prova": "prova_solo_a_volte"},), {"prova": "prova_solo_a_volte"}, RIMANDO),
    (({**RIGA, "controllo": "ordini(db) == [1]"},), {}, RIMANDO),
    ((RIGA,), {}, [("POST /paga", 303, "/login?err")]),  # un altro rimando
    ((RIGA,), {}, [("POST /paga", 403, "")]),
    ((RIGA,), {}, [*RIMANDO, ("POST /paga", 303, "/login?next&expired")]),  # inviato due volte
    ((RIGA,), {}, [*RIMANDO, ("POST /login", 303, "/prezzi")]),  # e' successo anche altro
])
def test_senza_la_riga_giusta_un_rimando_non_prova_nulla(matrice, costruita, righe, cambia, risposte):  # noqa: F811
    come = {"ruolo": "visitatore", "prova": "prova_scaduta", **cambia}
    voci, scarti = premi(matrice, costruita(*righe), COMPRA, risposte, atteso="chiede di entrare", **come)
    assert (voci, scarti) == ([], [RIFIUTO])


def test_un_rimando_dichiarato_non_copre_altro(matrice, costruita):  # noqa: F811
    dati = costruita(RIGA)
    come = {"ruolo": "visitatore", "prova": "prova_scaduta", "atteso": "chiede di entrare"}
    # lo stesso pulsante di un'altra pagina e' un'altra voce
    altra = clic("/offerte", "Compra", "POST /paga", (("div", ["offerta"]), ("form", ["sconto"]), ("button", ["subito"])))
    assert premi(matrice, dati, altra, RIMANDO, **come) == ([], [RIFIUTO])
    # un altro clic nello stesso controllo
    prima = clic("/aiuto", "Altro", "GET /prezzi", (("a", []),))
    assert premi(matrice, dati, COMPRA, RIMANDO, altri=[prima], **come) == ([], [RIFIUTO])
    # se il controllo non riesce la voce e' fallita
    voci, _ = premi(matrice, dati, COMPRA, RIMANDO, esito="fallita", **come)
    assert {v[2]["esito"] for v in voci} == {"fallito"}


@pytest.mark.parametrize("cambia, motivo", [
    ({"motivo": " "}, "manca motivo"), ({"controllo": ""}, "manca controllo"), ({"testo": "Vendi"}, "corrisponde a 0 voci"), ({"pagina": "/offerte"}, "non sta in quella pagina"),
    ({"ruolo": "fornitore"}, "non vede la voce")])
def test_una_riga_sbagliata_non_vale_e_si_segnala(costruita, cambia, motivo):
    dati = costruita({**RIGA, **cambia})
    assert dati["_effetti"] == [] and len(dati["avvisi"]) == 1 and motivo in dati["avvisi"][0]


def test_le_righe_del_progetto_valgono(vera):  # noqa: F811
    assert not [a for a in vera["avvisi"] if "effetto atteso" in a]


# --- risposte scritte dalla prova ----------------------------------------------------------------


@pytest.mark.parametrize("risponde, servita", [("rotta.fulfill(body='finta')", True), ("rotta.fulfill(response=rotta.fetch())", False), ("rotta.continue_()", False)])
def test_una_risposta_messa_da_parte_e_scritta_dopo_e_della_prova(matrice, risponde, servita):  # noqa: F811
    prove = matrice.Prove({"p": f'''
def due_invii(page, pulsante):
    arrivate = []
    page.route(BASE + "/paga", lambda r: arrivate.append(r))
    pulsante.click()
    rotta = arrivate[-1]
    {risponde}

def prova_doppia(nav, page):
    with nav.controllo("/prezzi", "Compra", "una volta sola"):
        due_invii(page, page.get_by_role("button", name="Compra"))
        expect(page).to_have_url("x")
'''})
    (blocco,) = [x for x in ast.walk(prove.funzioni["prova_doppia"][0]) if isinstance(x, ast.With)]
    assert prove.servita_dalla_prova(blocco) is servita


# --- un solo motore ------------------------------------------------------------------------------


@pytest.fixture
def leggi(matrice, monkeypatch, tmp_path):  # noqa: F811
    """Le aree che main() legge davvero, senza costruire la matrice."""
    lette = []
    monkeypatch.setattr(matrice, "carica_rotte", lambda *_a: ([], []))
    monkeypatch.setattr(matrice, "costruisci", lambda *_a: {"elementi": [], "sha_codice": "x", "conteggi": {}})
    monkeypatch.setattr(matrice.Progetto, "da_cartella", lambda *_a: None)
    monkeypatch.setattr(matrice, "prove_da_git", lambda *_a: None)
    monkeypatch.setattr(matrice, "abbina", lambda _d, letti, *_a: (lette.append(letti["area"]), ({}, []))[1])
    for nome in ("applica_esiti",):
        monkeypatch.setattr(matrice, nome, lambda *_a: None)
    monkeypatch.setattr(matrice, "scrivi", lambda *_a: ())

    def scrivi(percorso, area, **altro):
        file = tmp_path / "esiti" / percorso
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps({"commit": "", "controlli": [], "area": area, **altro}), encoding="utf-8")
        return file

    def main(*quali):
        lette.clear()
        try:
            matrice.main([str(tmp_path / "MATRICE"), "--esiti", *map(str, quali or [tmp_path / "esiti"]), "--giro", "https://github.com/a/b/actions/runs/1"])
        except KeyError:  # la matrice finta non ha i conteggi da stampare: qui contano solo i file letti
            pass
        return sorted(lette)

    main.scrivi, main.cartella = scrivi, tmp_path / "esiti"
    return main


def test_la_matrice_legge_solo_chromium(leggi):
    leggi.scrivi("prove-vecchia/results.json", "senza motore: i giri vecchi")
    leggi.scrivi("prove-ruoli/results.json", "chromium", motore="chromium")
    leggi.scrivi("prove-altra/results.json", "firefox dichiarato", motore="firefox")
    leggi.scrivi("motore-webkit-ruoli/results.json", "webkit nella cartella")
    altri = [leggi.scrivi(f"motore-{m}-ruoli/results-{m}.json", m, motore=m) for m in ("firefox", "webkit")]
    muto = leggi.scrivi("motore-firefox-studio/results-firefox.json", "firefox nel nome")
    buoni = ["chromium", "senza motore: i giri vecchi"]
    assert leggi() == buoni
    assert leggi(leggi.cartella, *altri, muto) == buoni  # nemmeno se il file e' scritto per nome


def test_gli_stessi_file_non_contano_due_volte(leggi):
    file = leggi.scrivi("prove-ruoli/results.json", "ruoli", motore="chromium")
    assert leggi(leggi.cartella, leggi.cartella / "prove-ruoli", file, leggi.cartella) == ["ruoli"]


def test_soltanto_altri_motori_e_un_errore(leggi, capsys):
    leggi.scrivi("motore-webkit-ruoli/results.json", "webkit", motore="webkit")
    with pytest.raises(SystemExit):
        leggi()
    assert "nessun results.json trovato" in capsys.readouterr().err


# --- ruoli ---------------------------------------------------------------------------------------


def test_il_modulo_di_uscita_lo_vede_chi_vede_un_suo_pulsante(vera):  # noqa: F811
    (modulo,) = [e for e in vera["elementi"] if (e["funzione"], e["tipo"], e["in_uso"]) == ("logout_form", "modulo", "si")]
    assert modulo["ruoli"] == TUTTI_DENTRO and "visitatore" in modulo["fonte_ruoli"]


def test_se_un_pulsante_di_uscita_non_si_legge_i_ruoli_restano(matrice):  # noqa: F811
    def voci(ruoli):
        comune = {"in_uso": "si", "destinazione": "/logout", "_modulo": None, "fonte_ruoli": "pagine"}
        return [{**comune, "tipo": "modulo", "funzione": "logout_form", "ruoli": ["visitatore", "cantina"]}, {**comune, "tipo": "pulsante di invio", "funzione": "pagina", "ruoli": ruoli}]

    for ruoli, irrisolti, restano in ((["cantina"], [], ["cantina"]), (matrice.SCONOSCIUTO, [], ["visitatore", "cantina"]), (["cantina", "visitatore"], [], ["visitatore", "cantina"]),
                                      (["cantina"], [{"motivo": "top_actions con argomento non letterale"}], ["visitatore", "cantina"])):
        elementi = voci(ruoli)
        matrice.ruoli_del_modulo_di_uscita(elementi, irrisolti)
        assert elementi[0]["ruoli"] == restano


def test_le_condizioni_di_acquisto_solo_a_chi_compra(vera):  # noqa: F811
    """Che le pagine vere le mostrino soltanto a loro lo prova test_g8_vetrine.py."""
    ruoli = {e["testo"]: e["ruoli"] for e in vera["elementi"] if e["funzione"] == "paypal_checkout_form" and e["testo"] in ("condizioni di acquisto", "richiedi preventivo", "Acquista")
             and e["in_uso"] == "si" and e["destinazione"] != "/login"}
    assert ruoli == {"condizioni di acquisto": ["visitatore", "cantina"], "richiedi preventivo": ["visitatore", "cantina"], "Acquista": ["visitatore", "cantina"]}


# --- pulsanti predefiniti della testata ----------------------------------------------------------

TESTATA = '''
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse

router = APIRouter()
ENTRA = '<a class="btn" href="/login">Entra</a>'


def get_current_user(request): raise HTTPException(303)


def chi_e(request):
    try:
        return get_current_user(request)
    except HTTPException:
        return None


def esc(x): return x


def predefiniti(area):
    if area:
        return f'<a class="btn" href="{esc(area)}">Mia area</a>'
    return '<a class="btn" href="/login">Entra</a><a class="btn" href="/registrati">Registrati</a>'


def cornice(corpo, azioni="", area=""):
    if not azioni:
        azioni = predefiniti(area)
    return f'<div class="barra">{azioni}</div>{corpo}'


def cambia(request, html):
    utente = chi_e(request)
    if utente:
        html = html.replace(ENTRA, f'<a class="btn" href="/mia">Mia area</a>')
    return HTMLResponse(html)


@router.get("/login")
def login(): return cornice("", azioni='<a class="btn" href="/registrati">Registrati</a>')


@router.get("/vetrina")
def vetrina(request: Request): return cambia(request, cornice(""))


@router.get("/listino")
def listino(request: Request):
    utente = chi_e(request)
    return cambia(request, cornice("", area="/mia" if utente else ""))


@router.get("/dubbio")
def dubbio(request: Request): return cornice("", azioni=request.query_params.get("azioni", ""))


@router.get("/registrati")
def registrati(): ...


@router.get("/mia")
def mia(): ...
'''


@pytest.fixture(scope="module")
def testata(matrice, tmp_path_factory):  # noqa: F811
    def fai(nome, testo=TESTATA):
        radice = tmp_path_factory.mktemp(nome)
        (radice / nome).mkdir()
        (radice / "tests").mkdir()
        (radice / nome / "__init__.py").write_text("", encoding="utf-8")
        (radice / nome / "pagine.py").write_text(testo, encoding="utf-8")
        sys.path.insert(0, str(radice))
        try:
            app = FastAPI()
            app.include_router(__import__(f"{nome}.pagine", fromlist=["router"]).router)
        finally:
            sys.path.remove(str(radice))
        return matrice.costruisci(radice, matrice.Progetto.da_cartella(radice, nome), matrice.rotte_app(app), sha=SHA_PROVA)
    return fai


def dove(dati, testo, funzione):
    return [p for e in dati["elementi"] if (e["testo"], e["funzione"], e["in_uso"]) == (testo, funzione, "si") for p in e["_pagine"]]


BARRA = (("div", ["barra"]), ("a", ["btn"]))


def test_i_pulsanti_predefiniti_stanno_solo_dove_la_pagina_non_ne_passa(matrice, testata):  # noqa: F811
    """Stesso testo, stessa destinazione e stesso posto: le distingue la pagina, letta nel codice e vista dal browser."""
    dati = testata("finta_testata")
    assert dove(dati, "Registrati", "predefiniti") == ["/dubbio", "/listino", "/vetrina"] and dove(dati, "Registrati", "login") == ["/login"]
    for pagina, funzione in (("/login", "login"), ("/vetrina", "predefiniti")):
        (voce,), _ = premi(matrice, dati, clic(pagina, "Registrati", "GET /registrati", BARRA), [("GET /registrati", 200, "")], ruolo="visitatore")
        assert voce[1] == funzione
    # altra destinazione, altro testo, altra pagina
    for pagina, testo, via in (("/login", "Registrati", "/login"), ("/login", "Entra", "/login"), ("/mia", "Registrati", "/registrati")):
        assert not premi(matrice, dati, clic(pagina, testo, f"GET {via}", BARRA), [(f"GET {via}", 200, "")], ruolo="visitatore")[0]


@pytest.mark.parametrize("vecchio, nuovo", [
    ("""azioni='<a class="btn" href="/registrati">Registrati</a>')""", """azioni=leggi('<a class="btn" href="/registrati">Registrati</a>'))\n\n\ndef leggi(x): return x if x else \"\""""),  # forse vuote
    ("    if not azioni:\n", "    azioni = esc(azioni)\n    if not azioni:\n"),  # il parametro cambia prima della scelta
    ("    if not azioni:\n        azioni = predefiniti(area)\n", "    if not azioni:\n        azioni = predefiniti(area)\n    corpo += predefiniti(area)\n"),  # li scrive anche altrove
])
def test_se_non_e_certo_le_due_voci_restano_ambigue(matrice, testata, vecchio, nuovo):  # noqa: F811
    assert vecchio in TESTATA
    dati = testata(f"finta_dubbia_{abs(hash(nuovo))}", TESTATA.replace(vecchio, nuovo))
    assert "/login" in dove(dati, "Registrati", "predefiniti")
    voci, (motivo,) = premi(matrice, dati, clic("/login", "Registrati", "GET /registrati", BARRA), [("GET /registrati", 200, "")], ruolo="visitatore")
    assert not voci and "ambiguo: 2 voci" in motivo


def test_la_mia_area_la_scrive_un_posto_solo(matrice, testata):  # noqa: F811
    dati = testata("finta_area")
    # in /listino chi e' entrato non trova «Entra», quindi li' non c'e' nulla da sostituire; in /vetrina si'
    assert dove(dati, "Mia area", "cambia") == ["/vetrina"] and dove(dati, "Mia area", "predefiniti") == ["/listino"]
    ruoli = {e["funzione"]: e["ruoli"] for e in dati["elementi"] if e["testo"] == "Mia area" and e["in_uso"] == "si"}
    assert all("visitatore" not in r for r in ruoli.values()) and len(ruoli) == 2
    for pagina, funzione in (("/vetrina", "cambia"), ("/listino", "predefiniti")):
        (voce,), _ = premi(matrice, dati, clic(pagina, "Mia area", "GET /mia", BARRA), [("GET /mia", 200, "")])
        assert voce[1] == funzione
        assert not premi(matrice, dati, clic(pagina, "Mia area", "GET /mia", BARRA), [("GET /mia", 200, "")], ruolo="visitatore")[0]


def test_se_l_area_puo_mancare_a_chi_e_entrato_la_sostituzione_resta(testata):
    dati = testata("finta_area_dubbia", TESTATA.replace('area="/mia" if utente else ""', 'area=request.query_params.get("area", "")'))
    assert dove(dati, "Mia area", "cambia") == ["/listino", "/vetrina"]


def test_registrati_come_cantina_nella_testata_dell_accesso(vera):  # noqa: F811
    voci = [e for e in vera["elementi"] if (e["testo"], e["destinazione"], e["in_uso"]) == ("Registrati come Cantina", "/register-winery", "si") and "/login" in e["pagine"]]
    assert sorted((e["funzione"], e["id"][-2:] == "-2") for e in voci) == [("_login_page", False), ("_login_page", True)]
    predefinita = [e for e in vera["elementi"] if e["funzione"] == "_public_actions" and e["testo"] == "Registrati come Cantina"]
    assert len(predefinita) == 1 and "/login" not in predefinita[0]["pagine"]


# --- voci irraggiungibili e varianti -------------------------------------------------------------


@pytest.mark.parametrize("dichiarate, restano", [
    ((), ["/verifica?dopo={x}"]),  # varianti della stessa voce: si uniscono
    (("/verifica?dopo={x}",), ["/verifica?dopo=/a", "/verifica?dopo={x}"]),  # quella dichiarata non porta via le altre
    (("/verifica?dopo={x}", "/verifica?dopo="), ["/verifica?dopo=", "/verifica?dopo=/a", "/verifica?dopo={x}"]),  # una riga, una voce
])
def test_una_voce_irraggiungibile_non_assorbe_le_varianti_vere(matrice, dichiarate, restano):  # noqa: F811
    def voce(n, via):
        return {"id": f"E-{n}", "file": "a.py", "riga": 1, "funzione": "f", "tipo": "link", "testo": "Area", "_testo": "Area", "_nome": "", "metodo": "GET", "destinazione": via,
                "in_uso": "si", "_pagine": ["/p"], "_posti": [], "ruoli": ["cantina"], "doppioni": [], "_dichiarata": dichiarate.index(via) if via in dichiarate else None}

    unite = matrice.unisci_doppioni([voce(n, via) for n, via in enumerate(("/verifica?dopo={x}", "/verifica?dopo=", "/verifica?dopo=/a", "/verifica?dopo=/b"))])
    vive = sorted(e["destinazione"] for e in unite)
    # senza la voce generica restano una per ogni indirizzo scritto
    assert set(restano) <= set(vive) and len(vive) == (1 if not dichiarate else 4)


def test_la_mia_area_verso_la_verifica_resta_provabile(vera):  # noqa: F811
    voci = {e["destinazione"]: (e["in_uso"] == "si", e["id"]) for e in vera["elementi"] if (e["funzione"], e["testo"]) == ("_public_actions", "La tua area")}
    vive = {via for via, (uso, _) in voci.items() if uso}
    case = {"/app/start", "/app/dashboard", "/app/link"}
    assert vive == case | {f"/verify-email-required?next={via}" for via in case} and voci["/app/link"][1] == "E-1de85c6c"
    assert not [a for a in vera["avvisi"] if "irraggiungibile" in a]
