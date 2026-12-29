"""La matrice dei pulsanti su un piccolo progetto inventato, senza database ne' rete."""

import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "build_button_matrix.py"

SITO = '''
from fastapi import APIRouter, Request

router = APIRouter()
ROOT = "/cose"
VOCI = [("/cose", "Elenco"), ("/rotto/qui", "Rotto")]


def require_any_role(request, ruoli): ...
def require_csrf(request, token): ...
def csrf_input(request): return '<input type="hidden" name="csrf_token" value="x">'
def esc(x): return x


def menu():
    return "".join(f'<a href="{esc(h)}">{t}</a>' for h, t in VOCI)


@router.get("/cose")
def elenco(request: Request):
    require_any_role(request, ("winery", "studio"))
    return menu() + '<a href="https://example.org/">Fuori</a><a href="/anche/rotto">Perso</a>'


@router.get("/cose/{cosa_id}")
def dettaglio(request: Request, cosa_id: int):
    azione = f"{ROOT}/{cosa_id}"
    token = csrf_input(request)
    indirizzo = carica(cosa_id)
    return f"""<h1>Cosa</h1>
      <form method="post" action="{azione}/salva">{token}<button>Salva <b>ora</b></button></form>
      <form method="post" action="{azione}/elimina"><button type="submit">Elimina</button></form>
      <form method="post" action="{azione}"><button>Metodo errato</button></form>
      <a href="/cose/testo">Non numerico</a><a href="{indirizzo}">Dinamico</a>
      <button type="button" onclick="fetch('/cose/1/salva', {{method: 'POST'}})">Script</button>"""


@router.post("/cose/{cosa_id}/salva")
def salva(request: Request, cosa_id: int):
    require_any_role(request, ("winery",))
    require_csrf(request, "x")


@router.post("/cose/{cosa_id}/elimina")
def elimina(cosa_id: int): ...


def conta(cur):
    cur.execute("UPDATE visite SET n=n+1")


@router.get("/visita", include_in_schema=False)
def visita(cur=None):
    conta(cur)


@router.get("/visita")
def doppia(): ...


@router.get("/file/{nome:path}")
def file(nome: str): ...


@router.post("/app/muta")
def muta(request: Request):
    require_any_role(request, ("winery", "business"))


@router.post("/app/link/{qr_id}/muta")
def muta_link(request: Request, qr_id: int):
    require_any_role(request, ("winery", "business"))


@router.get("/app/ignota")
def ignota(): ...


@router.get("/{pagina}")
def vecchia(pagina: str): ...


def mai_usata():
    return '<a href="/morto">Codice morto</a>'
'''


@pytest.fixture(scope="module")
def matrice():
    spec = importlib.util.spec_from_file_location("build_button_matrix", SCRIPT)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


@pytest.fixture(scope="module")
def dati(matrice, tmp_path_factory):
    radice = tmp_path_factory.mktemp("sito")
    for cartella in ("finto_sito", "tests", "templates", "static/guida"):
        (radice / cartella).mkdir(parents=True)
    (radice / "finto_sito/__init__.py").write_text("", encoding="utf-8")
    (radice / "finto_sito/pagine.py").write_text(SITO, encoding="utf-8")
    (radice / "static/guida/index.html").write_text('<a href="altra.html">Altra</a>\n<a href="index.html">Qui</a>', encoding="utf-8")
    (radice / "templates/vecchio.html").write_text('<form method="post" action="/x/{{ id }}"></form>', encoding="utf-8")
    (radice / "tests/test_cose.py").write_text('def test_x(client):\n    client.get("/cose/7")\n', encoding="utf-8")
    (radice / "tests/tenant_permissions.tsv").write_text(
        "method\tpath\tpolicy\tallowed\nPOST\t/cose/{cosa_id}/elimina\trole\tAD-\nGET\t/file/{nome}\trole\tD\nPOST\t/app/muta\trole\tA\nPOST\t/app/link/{qr_id}/muta\tlink\tA\n", encoding="utf-8")
    sys.path.insert(0, str(radice))
    try:
        from finto_sito.pagine import router

        app = FastAPI()
        app.include_router(router)
        progetto = matrice.Progetto.da_cartella(radice, "finto_sito")
        yield matrice.costruisci(radice, progetto, matrice.rotte_app(app), sha="abc")
    finally:
        sys.path.remove(str(radice))


def elementi(dati, testo):
    return [e for e in dati["elementi"] if e["testo"] == testo]


def rotta(dati, metodo, percorso):
    return next(r for r in dati["rotte"] if (r["metodo"], r["percorso"]) == (metodo, percorso))


def nel_controllo(dati, nome):
    voci = {x["id"]: x for x in dati["rotte"] + dati["elementi"]}
    return [voci[i] for i in dati["controlli"][nome]]


def test_rotte_con_file_funzione_e_nascoste(dati):
    r = rotta(dati, "GET", "/cose/{cosa_id}")
    assert (r["file"], r["funzione"]) == ("finto_sito/pagine.py", "dettaglio")
    assert SITO.splitlines()[r["riga"] - 1].startswith("def dettaglio")
    assert not rotta(dati, "GET", "/visita")["in_openapi"]
    coperta = nel_controllo(dati, "rotte_coperte")
    assert [r["funzione"] for r in coperta] == ["doppia"] and "visita" in coperta[0]["coperta_da"]


def test_variabili_e_cicli_risolti_con_il_proprio_testo(dati):
    assert [e["destinazione"] for e in elementi(dati, "Elenco")] == ["/cose"]
    assert [e["destinazione"] for e in elementi(dati, "Rotto")] == ["/rotto/qui"]
    (salva,) = elementi(dati, "Salva ora")
    assert (salva["tipo"], salva["metodo"], salva["rotta"]) == ("pulsante di invio", "POST", "POST /cose/{cosa_id}/salva")
    assert "<button>Salva" in SITO.splitlines()[salva["riga"] - 1]
    (script,) = [e for e in dati["elementi"] if e["tipo"] == "chiamata JavaScript"]
    assert (script["metodo"], script["rotta"]) == ("POST", "POST /cose/{cosa_id}/salva")


def test_link_rotti_metodo_errato_e_rotta_generica(dati):
    rotti = {(e["testo"], e["stato_destinazione"]) for e in nel_controllo(dati, "link_rotti_probabili") if e["tipo"] != "modulo"}
    assert rotti == {("Rotto", "assente"), ("Perso", "assente"), ("Metodo errato", "metodo errato"),
                     ("Non numerico", "assente"), ("Altra", "file statico assente")}
    morti = {(e["file"], e["stato_destinazione"]) for e in nel_controllo(dati, "link_rotti_codice_non_in_uso")}
    assert morti == {("finto_sito/pagine.py", "solo rotta generica"), ("templates/vecchio.html", "assente")}


def test_dinamico_segnalato_e_mai_indovinato(dati):
    (e,) = elementi(dati, "Dinamico")
    assert e["stato_destinazione"] == "dinamica" and e["rotta"] == "" and "carica" in e["destinazione"]
    assert e in nel_controllo(dati, "destinazioni_dinamiche_non_risolte")
    assert elementi(dati, "Fuori")[0]["stato_destinazione"] == "esterna"


def test_ruoli_dai_permessi_dal_codice_o_da_determinare(dati, matrice):
    assert rotta(dati, "POST", "/cose/{cosa_id}/elimina")["ruoli"] == ["visitatore", "cantina", "admin"]
    assert rotta(dati, "GET", "/file/{nome}")["ruoli"] == ["admin"]
    assert rotta(dati, "POST", "/app/muta")["ruoli_in_piu_nel_codice"] == ["business"]
    assert rotta(dati, "POST", "/app/muta")["ruoli"] == ["cantina"]
    assert rotta(dati, "POST", "/app/link/{qr_id}/muta")["ruoli"] == ["cantina", "business"]
    assert rotta(dati, "GET", "/app/ignota")["ruoli"] == matrice.SCONOSCIUTO
    assert rotta(dati, "GET", "/cose")["ruoli"] == ["cantina", "studio", "collaboratore"]
    assert elementi(dati, "Elenco")[0]["ruoli"] == ["cantina", "studio", "collaboratore"]
    assert elementi(dati, "Codice morto")[0]["ruoli"] == matrice.SCONOSCIUTO


def test_csrf_get_che_scrivono_e_rotte_senza_link(dati):
    senza = {e["destinazione"]: e["csrf_server"] for e in nel_controllo(dati, "moduli_post_senza_token")}
    assert senza == {"/cose/{cosa_id}/elimina": "nessun controllo trovato", "/cose/{cosa_id}": ""}
    (get,) = nel_controllo(dati, "get_che_modificano_dati")
    assert get["percorso"] == "/visita" and get["scritture"][0]["catena"] == ["visita", "conta"]
    orfane = {r["percorso"] for r in nel_controllo(dati, "rotte_senza_link")}
    assert "/visita" in orfane and "/cose" not in orfane


def test_nessun_esito_dichiarato_ma_test_esistente_nominato(dati, matrice):
    assert {x["esito"] for x in dati["rotte"] + dati["elementi"]} == {matrice.ESITO} == {"da provare"}
    assert not any(x["sha_provato"] or x["prova"] for x in dati["rotte"] + dati["elementi"])
    assert rotta(dati, "GET", "/cose/{cosa_id}")["test_esistente"] == ["test_cose.py"]
    assert rotta(dati, "GET", "/cose")["test_esistente"] == []


def test_json_e_markdown_hanno_gli_stessi_numeri(dati, matrice, tmp_path):
    json_, md = matrice.scrivi(dati, tmp_path / "MATRICE.md")
    letti, testo = json.loads(json_.read_text(encoding="utf-8")), md.read_text(encoding="utf-8")
    assert matrice.TESTATA.startswith(
        "| pagina | elemento | ruolo | risultato atteso | esito | SHA provato | prova | test esistente |")
    righe = [r for r in testo.splitlines() if re.search(r"\| [RE]-[0-9a-f]{8}(-\d+)? ·", r)]
    assert len(righe) == len(letti["rotte"]) + len(letti["elementi"]) == letti["conteggi"]["rotte"] + letti["conteggi"]["elementi"]
    assert all(len(re.split(r"(?<!\\)\|", r)) == 10 and "| da provare | — | — |" in r for r in righe)
    for nome, numero in letti["conteggi"].items():
        assert f"| {nome.replace('_', ' ')} | {numero} |" in testo
    for nome, ids in letti["controlli"].items():
        blocco = testo.split(f"### {nome.replace('_', ' ')} ({len(ids)})\n")[1].split("\n#")[0]
        assert len(re.findall(r"^- [RE]-", blocco, re.M)) == len(ids) == letti["conteggi"][nome]
    identificativi = [x["id"] for x in letti["rotte"] + letti["elementi"]]
    assert len(identificativi) == len(set(identificativi))


SHA_PROVA, GIRO = "a" * 40, "https://github.com/x/y/actions/runs/7"
PROVE = '''
def registra(page):
    page.get_by_role("button", name="Salva ora").click()

def scarica(elemento):
    elemento.click()

def prova_salva(nav, page):
    with nav.controllo("/cose/…", "Salva ora", "salvato"):
        registra(page)
        expect(page).to_have_url("x")

def prova_solo_aperta(nav, page):
    with nav.controllo("/cose/…", "Salva ora", "pagina aperta"):
        page.get_by_role("button", name="Salva ora").click()
        assert risposta.status == 200

def prova_non_premuta(nav, page):
    with nav.controllo("/cose/…", "Elimina", "visibile"):
        expect(page.get_by_role("button", name="Elimina")).to_be_visible()

def prova_doppia(nav, page):
    with nav.controllo("/cose", "Doppio", "aperto"):
        scarica(page.get_by_role("link", name="Doppio"))
        assert page.url == "x"
'''


def _riga(prova, elemento, atteso, esito="riuscita", ottenuto="come atteso", ruolo="cantina", pagina="/cose/…"):
    return {"pagina": pagina, "elemento": elemento, "ruolo": ruolo, "vista": "desktop", "prova": prova + "-desktop",
            "atteso": atteso, "esito": esito, "ottenuto": ottenuto}


@pytest.fixture
def con_esiti(dati, matrice):
    """La matrice inventata, con /cose/{cosa_id} riservata alla cantina e un testo doppio."""
    copia = json.loads(json.dumps(dati))
    for e in copia["elementi"]:
        if e["testo"] in ("Salva ora", "Elimina"):
            e["ruoli"] = ["cantina", "studio"]
    copia["elementi"] += [{**elementi(copia, "Elenco")[0], "id": f"E-doppio-{n}", "testo": "Doppio", "_testo": "Doppio"} for n in (1, 2)]

    def abbina(*righe, richieste=(("POST", "/cose/1/salva"), ("GET", "/cose"))):
        return matrice.abbina(copia, {"commit": SHA_PROVA, "controlli": list(righe)}, matrice.Prove({"p": PROVE}), set(richieste), GIRO)

    return copia, abbina


def test_esito_solo_se_premuto_e_controllato(con_esiti):
    copia, abbina = con_esiti
    esiti, scarti = abbina(
        _riga("prova_salva", "Salva ora", "salvato"),
        _riga("prova_solo_aperta", "Salva ora", "pagina aperta"),
        _riga("prova_non_premuta", "Elimina", "visibile"),
        _riga("prova_doppia", "Doppio", "aperto", pagina="/cose"),
        _riga("prova_salva", "Salva ora", "salvato", ruolo="admin"),
        _riga("prova_salva", "Salva ora", "salvato", "fallita", "Locator.click: Timeout 30000ms exceeded."),
    )
    (salva,) = elementi(copia, "Salva ora")
    assert list(esiti) == [salva["id"]] and list(esiti[salva["id"]]["ruoli"]) == ["cantina"]
    record = esiti[salva["id"]]["ruoli"]["cantina"][SHA_PROVA]
    assert (record["esito"], record["giro"], len(record["controlli"])) == ("provato", GIRO, 1)
    motivi = [s["motivo"] for s in scarti]
    assert motivi[0] == "premuto ma senza un controllo dell'effetto"
    assert motivi[1] == "la prova non preme un elemento con questo nome"
    assert motivi[2].startswith("ambiguo: 2 voci")
    assert motivi[3] == "ruolo non previsto per la voce"
    assert motivi[4] == "la prova si e' interrotta prima del controllo"


def test_destinazione_mai_chiesta_o_controllo_fallito(con_esiti):
    copia, abbina = con_esiti
    esiti, (scarto,) = abbina(_riga("prova_salva", "Salva ora", "salvato"), richieste=[("GET", "/cose/1/salva")])
    assert not esiti and scarto["motivo"] == "destinazione mai chiesta nel registro dell'app"
    esiti, _ = abbina(_riga("prova_salva", "Salva ora", "salvato"), _riga("prova_salva", "Salva ora", "salvato", "fallita", "assert 1 == 2"))
    assert next(iter(esiti.values()))["ruoli"]["cantina"][SHA_PROVA]["esito"] == "fallito"


def test_esiti_conservati_e_mai_spacciati_per_attuali(con_esiti, matrice, tmp_path):
    copia, abbina = con_esiti
    esiti, scarti = abbina(_riga("prova_salva", "Salva ora", "salvato"), _riga("prova_non_premuta", "Elimina", "visibile"))
    archivio = matrice.leggi_archivio(tmp_path / "ESITI.json")
    matrice.unisci_archivio(archivio, {**esiti, "E-sparita": next(iter(esiti.values()))}, scarti, GIRO, set())
    (tmp_path / "ESITI.json").write_text(json.dumps(archivio), encoding="utf-8")
    archivio = matrice.leggi_archivio(tmp_path / "ESITI.json")

    copia["sha_codice"] = "b" * 40
    matrice.applica_esiti(copia, archivio)
    (salva,) = elementi(copia, "Salva ora")
    assert (salva["esito"], salva["esito_altro_sha"], salva["sha_provato"], salva["prova"]) == ("da provare", "provato", SHA_PROVA, GIRO)
    assert [v["id"] for v in copia["esiti_senza_voce"]] == ["E-sparita"]
    assert [v["elemento"] for v in copia["non_abbinati"]] == ["Elimina"]
    assert copia["conteggi_esiti"]["provati sul codice attuale"] == 0
    assert "da provare sul codice attuale; provato (cantina) su altro SHA" in matrice.in_markdown(copia)

    copia["sha_codice"] = SHA_PROVA
    matrice.applica_esiti(copia, archivio)
    conteggi = copia["conteggi_esiti"]
    assert salva["esito"] == "provato" and "provato (cantina); da provare per studio" in matrice.in_markdown(copia)
    assert conteggi["provati sul codice attuale"] == 1 and conteggi["provati per tutti i ruoli previsti"] == 0
    assert (conteggi["provati sul codice attuale"] + conteggi["falliti sul codice attuale"] + conteggi["da provare sul codice attuale"]
            == conteggi["elementi in uso"] == len([e for e in copia["elementi"] if e["in_uso"] == "si"]))


def _osservata(prova, elemento, atteso, *clic, pagina="/cose/…", **altro):
    premuti = [dict(zip(("pagina", "pulsante", "destinazione"), c)) for c in clic]
    return {**_riga(prova, elemento, atteso, pagina=pagina, **altro), "destinazione": "", "premuti": premuti}


SALVA = ("/cose/…", "Salva ora", "POST /cose/…/salva")


def test_clic_osservato_abbinato_per_pagina_testo_e_destinazione(con_esiti):
    copia, abbina = con_esiti
    (salva,) = elementi(copia, "Salva ora")
    esiti, scarti = abbina(_osservata("prova_salva", "Salva ora", "salvato", SALVA),
                           _osservata("prova_salva", "Salva ora", "salvato", ("/login", "Entra", "POST /login"), SALVA))
    assert not scarti and list(esiti) == [salva["id"]]
    assert [c["pulsante"] for c in esiti[salva["id"]]["ruoli"]["cantina"][SHA_PROVA]["controlli"]] == ["Salva ora"] * 2


@pytest.mark.parametrize("riga, motivo", [
    (_osservata("prova_salva", "Salva ora", "salvato"), "non preme nulla"),
    (_osservata("prova_salva", "Salva ora", "salvato", ("/cose/…", "Salva ora", "POST /cose/…/elimina")), "destinazione vista dal browser e' diversa"),
    (_osservata("prova_salva", "Salva ora", "salvato", ("/cose/…", "Salva ora", "GET /cose/…/salva")), "destinazione vista dal browser e' diversa"),
    (_osservata("prova_salva", "Salva ora", "salvato", ("/cose/…", "Salva", "POST /cose/…/salva")), "nessuna voce in uso"),
    (_osservata("prova_salva", "Salva ora", "salvato", ("/cose", "Entra", "POST /cose/…/salva")), "nessun clic nella pagina"),
    (_osservata("prova_salva", "Salva ora", "salvato", ("/cose/…", "Uno", ""), ("/cose/…", "Due", "")), "ambiguo: piu' clic e nessuno"),
    (_osservata("prova_salva", "Salva ora", "salvato", SALVA, ("/cose/…", "Salva ora", "POST /cose/…/elimina")), "ambiguo: piu' clic con lo stesso testo"),
    (_osservata("prova_solo_aperta", "Salva ora", "pagina aperta", SALVA), "senza un controllo"),
    (_osservata("prova_doppia", "Doppio", "aperto", ("/cose", "Doppio", "GET /cose"), pagina="/cose"), "ambiguo: 2 voci"),
    (_osservata("prova_salva", "Salva ora", "salvato", SALVA, ruolo="business"), "ruolo non previsto"),
    (_osservata("prova_salva", "Salva ora", "salvato", SALVA, esito="fallita", ottenuto="Page.goto: net::ERR"), "interrotta"),
])
def test_nel_dubbio_resta_da_provare(con_esiti, riga, motivo):
    _, abbina = con_esiti
    esiti, (scarto,) = abbina(riga)
    assert not esiti and motivo in scarto["motivo"], scarto["motivo"]


def test_testo_dinamico_solo_con_una_parte_fissa_e_solo_per_la_variante(con_esiti, matrice):
    def voce(testo, nome=""):
        return {"_testo": testo, "_nome": nome}

    assert matrice.testo_corrisponde(voce("Usa " + matrice.din("x") + " e salva"), "Usa Link\ne salva")
    assert not matrice.testo_corrisponde(voce("Usa " + matrice.din("x") + " e salva"), "Usa Link e pubblica")
    assert not matrice.testo_corrisponde(voce(matrice.din("titolo")), "Qualunque cosa")
    assert not matrice.testo_corrisponde(voce(matrice.din("n") + " ml"), "750 ml")
    assert matrice.testo_corrisponde(voce("↑", "Sposta su " + matrice.din("nome")), "Sposta su Uva")
    assert not matrice.testo_corrisponde(voce("↑", "Sposta su " + matrice.din("nome")), "↑")

    copia, abbina = con_esiti
    (salva,) = elementi(copia, "Salva ora")
    salva.update(_testo="Salva " + matrice.din("quando"), testo_dinamico=True)
    esiti, _ = abbina(_osservata("prova_salva", "Salva ora", "salvato", SALVA))
    copia["sha_codice"] = SHA_PROVA
    archivio = {"voci": {}, "non_abbinati": {}}
    matrice.unisci_archivio(archivio, esiti, [], GIRO, set())
    matrice.applica_esiti(copia, archivio)
    assert "provato (cantina) solo per «Salva ora»" in matrice.esito_md(salva)


def test_percorso_osservato_segue_l_ordine_dell_app(matrice):
    rotte = ["/a/{tipo}/b/{id}", "/a/studio/b/{id}", "/x/{n}/un-percorso-fisso-molto-lungo", "/x/{n}/{altro}", "/q/{n}/qr.{fmt}"]
    assert matrice.percorsi_osservati("/a/studio/b/…", rotte) == {"/a/{tipo}/b/{id}"}
    assert matrice.percorsi_osservati("/x/…/…", rotte) == {"/x/{n}/un-percorso-fisso-molto-lungo", "/x/{n}/{altro}"}
    assert matrice.percorsi_osservati("/x/…/breve", rotte) == {"/x/{n}/{altro}"}
    assert matrice.percorsi_osservati("/q/…/qr.png", rotte) == {"/q/{n}/qr.{fmt}"}
    assert matrice.percorsi_osservati("/q/…/altro.png", rotte) == set()


def test_doppioni_uniti_solo_se_davvero_uguali(dati, matrice):
    base = {**elementi(dati, "Elenco")[0], "doppioni": []}

    def unite(**diverso):
        return len(matrice.unisci_doppioni([{**base, "doppioni": []}, {**base, "id": "E-2", "riga": 99, "doppioni": [], **diverso}])) == 1

    assert unite()
    assert not unite(_pagine=["/cose", "/altra"])
    assert not unite(_testo="Altro")
    assert not unite(destinazione="/cose?tipo=2")
    assert not unite(metodo="POST")
    assert not unite(_testo="", testo="")
    dinamica = {**base, "destinazione": "{a}"}
    assert len(matrice.unisci_doppioni([dinamica, {**dinamica, "id": "E-2", "destinazione": "{b}"}])) == 2
    stesso_tag = [{**base, "id": f"E-{n}", "doppioni": [], "destinazione": f"/cose?tipo=1&nome={v}"} for n, v in enumerate(("{nome}", "prova"))]
    assert [d["id"] for d in matrice.unisci_doppioni(stesso_tag)[0]["doppioni"]] == ["E-1"]


def test_un_fallimento_non_sparisce_unendo_le_aree_e_rileggendo_il_giro(con_esiti, matrice):
    copia, abbina = con_esiti
    (salva,) = elementi(copia, "Salva ora")
    male, _ = abbina(_osservata("prova_salva", "Salva ora", "salvato", SALVA, esito="fallita", ottenuto="assert 1 == 2"))
    bene, _ = abbina(_osservata("prova_salva", "Salva ora", "salvato", SALVA))
    totale = {}
    matrice.somma_esiti(totale, male)
    matrice.somma_esiti(totale, bene)
    record = totale[salva["id"]]["ruoli"]["cantina"][SHA_PROVA]
    assert (record["esito"], len(record["controlli"])) == ("fallito", 2)
    archivio = {"voci": {}, "non_abbinati": {}}
    matrice.unisci_archivio(archivio, {**totale, "E-sparita": json.loads(json.dumps(totale[salva["id"]]))}, [], GIRO, set())
    matrice.unisci_archivio(archivio, {}, [], GIRO, {salva["id"]})
    assert list(archivio["voci"]) == ["E-sparita"], "l'esito di una voce sparita dal codice non va perso"


def test_da_provare_elenca_ogni_voce_una_volta_sola(con_esiti, matrice):
    copia, abbina = con_esiti
    (salva,) = elementi(copia, "Salva ora")
    esiti, _ = abbina(_osservata("prova_salva", "Salva ora", "salvato", SALVA))
    archivio = {"voci": {}, "non_abbinati": {}}
    matrice.unisci_archivio(archivio, esiti, [], GIRO, set())
    copia["sha_codice"] = "b" * 40
    matrice.applica_esiti(copia, archivio, lambda sha: False)
    assert f"| {salva['id']} |" in matrice.in_da_provare(copia), "un altro codice non chiude la voce"
    matrice.applica_esiti(copia, archivio, lambda sha: True)
    testo = matrice.in_da_provare(copia)
    assert salva["esito"] == "da provare" and f"| {salva['id']} |" not in testo
    righe = re.findall(r"^\| (E-\S+) \|", testo, re.M)
    numeri = [int(n) for n in re.findall(r"^\| [^|]+ \| (\d+) \|$", testo, re.M)]
    assert len(righe) == len(set(righe)) == numeri[4] and numeri[0] == sum(numeri[1:5])


def test_l_uscita_dei_componenti_comuni_e_un_invio(matrice, tmp_path):
    (tmp_path / "sito_uscita").mkdir()
    (tmp_path / "sito_uscita/__init__.py").write_text("", encoding="utf-8")
    (tmp_path / "sito_uscita/parti.py").write_text('''
def logout_form(testo): return f'<form method="post" action="/logout"><button>{testo}</button></form>'
def top_actions(*voci): return "".join(logout_form(t) if h == "/logout" else f'<a href="{h}">{t}</a>' for h, t in voci)
def pagina(): return top_actions(("/cose", "Cose"), ("/logout", "Logout")) + logout_form("Esci")
''', encoding="utf-8")
    voci, irrisolti = matrice.elementi_python(matrice.Progetto.da_cartella(tmp_path, "sito_uscita"))
    trovate = {(v["tipo"], v["metodo"], v["testo"], v["destinazione"]) for v in voci if v["funzione"].nome == "pagina"}
    assert trovate == {("link", "GET", "Cose", "/cose"), ("pulsante di invio", "POST", "Logout", "/logout"),
                       ("pulsante di invio", "POST", "Esci", "/logout")}
    assert irrisolti == []


# --- pagine statiche, siti esterni, ancore, testi dinamici e ruoli noti solo per pagina -------------------------
VETRINA = '''
from fastapi import APIRouter, Request

router = APIRouter()
TESTI = {"it": {"nome": "Italiano", "tutte": "Tutte le guide"}, "en": {"nome": "English", "tutte": "All guides"}}
STILI = {"a": "Avorio", "b": "Notte"}


def require_any_role(request, ruoli): ...


class Etichette:
    def __init__(self, *, crea): ...


class Elenco:
    def __init__(self, *, radice, etichette):
        self.radice, self.etichette = radice, etichette

    def pagina(self):
        return f'<a href="{self.radice}/nuovo">{self.etichette.crea}</a>'


VINI = Elenco(radice="/vini", etichette=Etichette(crea="Crea un vino"))
MENU = Elenco(radice="/carte", etichette=Etichette(crea="Crea una carta"))


def piede():
    return '<a href="/note">Note legali</a><a href="/"><img src="/logo.svg" alt="Logo"></a>'


@router.get("/")
def casa(): return piede()


@router.get("/note")
def note(): ...


@router.get("/guide/{lingua}")
def guide(lingua: str):
    lingue = " ".join(f'<a href="/guide/{l}">{d["nome"]}</a>' for l, d in TESTI.items())
    dati = TESTI[lingua]
    return lingue + f'<a href="/guide/{lingua}">{dati["tutte"]}</a>' + piede()


@router.get("/vetrina")
def vetrina(sito: str = ""):
    d = carica(sito)
    if sito:
        voce, dove = scegli(sito)
    return f"""<a href="#fondo">Vai in fondo</a><a href="https://enti.example.org/scheda">Ente</a>
      <a href="mailto:aiuto@example.org?subject=Aiuto">Scrivici</a><a href="{d['mappa']}">Come arrivare</a>
      <a href="/static/guida.pdf">Scarica PDF</a><a href="/static/altra.pdf">Scarica PDF</a>
      <a class="grande" href="/note">Leggi le note</a><a href="{dove}">{voce}</a><a href="{d['dove']}">Doppio</a><a href="/note">Doppio</a>"""


@router.get("/stili")
def stili():
    return "".join(f'<a href="?stile={k}">{v}</a>' for k, v in STILI.items())


def scegli(sito):
    return ("Continua il lavoro", "/note") if sito == "x" else ("Fine", "/")


@router.get("/cose/{slug}")
def cosa(slug: str):
    return modulo(slug)


@router.get("/nuova")
def nuova():
    return modulo("nuova")


def modulo(slug):
    return f'<form method="post" action="/cose/{slug}"><button>Salva</button></form>'


@router.post("/cose/nuova")
def crea(): ...


@router.post("/cose/{slug}")
def cambia(slug: str): ...


@router.get("/riservata")
def riservata(request: Request, ruoli=None):
    require_any_role(request, ruoli)
    return piede()


@router.get("/vini")
def vini(): return VINI.pagina()


@router.get("/vini/nuovo")
def nuovo_vino(): ...


@router.get("/carte")
def carte(): return MENU.pagina()


@router.get("/carte/nuovo")
def nuova_carta(): ...


def lato():
    return """<aside class="lato"><div class="latoPulsanti"><a class="btn" href="/note">Esci</a></div></aside>"""


@router.get("/doppia")
def doppia():
    azioni = '<a class="btn" href="/note">Esci</a>'
    return f'<div class="barra">{azioni}</div>' + lato()


@router.get("/semplice")
def semplice(): return lato()
'''
PROVE_VETRINA = '''
SITI = re.compile("^https://enti")

def prova_premi(nav, page, pagina, nome, atteso):
    page.route(SITI, lambda r: r.fulfill(status=200, body="sito altrui finto"))
    with nav.controllo(pagina, nome, atteso):
        page.get_by_role("link", name=nome).click()
        expect(page).to_have_url("x")

def prova_finta(nav, page, nome, atteso):
    page.route(f"{BASE}/vetrina", lambda r: r.fulfill(status=200, body=html))
    with nav.controllo("/vetrina", nome, atteso):
        page.get_by_role("link", name=nome).click()
        expect(page).to_have_url("x")

def prova_inoltrata(nav, page, nome, atteso):
    page.route(f"{BASE}/vetrina", lambda r: r.fulfill(response=r.fetch()))
    with nav.controllo("/vetrina", nome, atteso):
        page.get_by_role("link", name=nome).click()
        expect(page).to_have_url("x")

def prova_scritta(nav, page, nome, atteso):
    page.set_content("<a>finto</a>")
    with nav.controllo("/vetrina", nome, atteso):
        page.get_by_role("link", name=nome).click()
        expect(page).to_have_url("x")
'''


@pytest.fixture(scope="module")
def vetrina(matrice, tmp_path_factory):
    radice = tmp_path_factory.mktemp("vetrina")
    for cartella in ("finta_vetrina", "tests", "static/scopri"):
        (radice / cartella).mkdir(parents=True)
    (radice / "finta_vetrina/__init__.py").write_text("", encoding="utf-8")
    (radice / "finta_vetrina/pagine.py").write_text(VETRINA, encoding="utf-8")
    for nome in ("guida.pdf", "altra.pdf"):
        (radice / "static" / nome).write_text("", encoding="utf-8")
    (radice / "static/scopri/vini.html").write_text(
        '<a href="menu.html"><small class="alto">Esempio</small> Menù del giorno</a><a href="/note">Note</a>', encoding="utf-8")
    (radice / "static/scopri/menu.html").write_text("", encoding="utf-8")
    sys.path.insert(0, str(radice))
    try:
        from finta_vetrina.pagine import router

        app = FastAPI()
        app.include_router(router)
        progetto = matrice.Progetto.da_cartella(radice, "finta_vetrina")
        yield matrice.costruisci(radice, progetto, matrice.rotte_app(app), sha="abc")
    finally:
        sys.path.remove(str(radice))


REGISTRO_VETRINA = "\n".join(f'INFO: "{r} HTTP/1.1" 200 OK' for r in (
    "GET /", "GET /note", "GET /vetrina", "GET /stili?stile=a", "GET /guide/it", "GET /guide/en", "GET /riservata", "GET /nuova", "GET /cose/7", "GET /vini",
    "GET /vini/nuovo", "GET /carte/nuovo", "POST /cose/7", "POST /cose/nuova", "GET /static/scopri/vini.html", "GET /static/scopri/menu.html",
    "GET /static/guida.pdf"))


def _premi(matrice, dati, pagina, pulsante, destinazione, atteso="arrivo", prova="prova_premi", ruolo="visitatore", registro=REGISTRO_VETRINA, dopo=()):
    clic = [dict(zip(("pagina", "pulsante", "destinazione"), c)) for c in ((pagina, pulsante, destinazione), *dopo)]
    riga = {**_riga(prova, pulsante or "Logo", atteso, ruolo=ruolo, pagina=pagina), "destinazione": "", "premuti": clic}
    esiti, scarti = matrice.abbina(dati, {"commit": SHA_PROVA, "controlli": [riga]}, matrice.Prove({"p": PROVE_VETRINA}),
                                   matrice.richieste_da_log(registro), GIRO, matrice.errori_da_log(registro))
    voci = {e["id"]: e for e in dati["elementi"]}
    return [(voci[i]["testo"], voci[i]["destinazione"]) for i in esiti], [s["motivo"] for s in scarti]


@pytest.mark.parametrize("clic, atteso, voce", [
    # pagina statica, con la prima parola resa maiuscola dal foglio di stile e un indirizzo relativo
    (("/static/scopri/vini.html", "ESEMPIO Menù del giorno", "GET /static/scopri/menu.html"), "si apre", ("Esempio Menù del giorno", "menu.html")),
    (("/static/scopri/vini.html", "Note", "GET /note"), "si apre", ("Note", "/note")),
    (("/vetrina", "Vai in fondo", "GET /vetrina"), "scorre", ("Vai in fondo", "#fondo")),
    (("/vetrina", "Ente", "GET /scheda"), "apre https://enti.example.org/scheda", ("Ente", "https://enti.example.org/scheda")),
    (("/vetrina", "Scrivici", "GET aiuto@example.org"), "apre la posta", ("Scrivici", "mailto:aiuto@example.org?subject=Aiuto")),
    (("/vetrina", "Come arrivare", "GET /mappa"), "apre https://mappe.example.org/mappa", ("Come arrivare", "{d['mappa']}")),
    (("/vetrina", "Scarica PDF", "GET /static/guida.pdf"), "PDF valido", ("Scarica PDF", "/static/guida.pdf")),
    # testi che il codice prende da un dizionario o dagli argomenti di una classe
    (("/guide/it", "English", "GET /guide/en"), "si apre", ("{d['nome']}", "/guide/en")),
    (("/guide/it", "Tutte le guide", "GET /guide/it"), "si apre", ("{dati['tutte']}", "/guide/{lingua}")),
    (("/stili", "Avorio", "GET /stili"), "stile scelto", ("Avorio", "?stile=a")),
    (("/vini", "Crea un vino", "GET /vini/nuovo"), "si apre", ("{self.etichette.crea}", "/vini/nuovo")),
    # la destinazione distingue le varianti dello stesso tag
    (("/cose/…", "Salva", "POST /cose/…"), "salvato", ("Salva", "/cose/{slug}")),
    (("/nuova", "Salva", "POST /cose/nuova"), "salvato", ("Salva", "/cose/nuova")),
    # un'immagine non ha testo; il piede compare anche in una pagina di ruolo ignoto, ma non in quella premuta
    (("/", "", "GET /"), "si apre", ("", "/")),
    (("/guide/it", "Note legali", "GET /note"), "si apre", ("Note legali", "/note")),
])
def test_abbinamenti_per_pagina_elemento_e_destinazione(matrice, vetrina, clic, atteso, voce):
    assert _premi(matrice, vetrina, *clic, atteso) == ([voce], [])


@pytest.mark.parametrize("clic, altro, motivo", [
    (("/static/scopri/vini.html", "esempio Menù del giorno", "GET /static/scopri/menu.html"), {}, "nessuna voce in uso"),
    (("/static/scopri/menu.html", "Note", "GET /note"), {}, "nessuna voce in uso"),
    (("/static/scopri/vini.html", "Note", "GET /static/scopri/menu.html"), {}, "e' diversa"),
    (("/vetrina", "Vai in fondo", "GET /note"), {}, "e' diversa"),
    (("/vetrina", "Vai in fondo", "GET /vetrina"), {"dopo": [("/vetrina", "Altro", "GET /note")]}, "clic successivo"),
    # il browser annota solo il percorso: senza l'indirizzo completo nella prova un sito esterno non si riconosce
    (("/vetrina", "Ente", "GET /scheda"), {}, "e' diversa o non risolta"),
    (("/vetrina", "Ente", "GET /scheda"), {"atteso": "apre https://altri.example.org/scheda"}, "e' diversa o non risolta"),
    (("/vetrina", "Come arrivare", "GET /mappa"), {}, "e' diversa o non risolta"),
    (("/vetrina", "Come arrivare", "GET /mappa"), {"atteso": "apre https://mappe.example.org/altrove"}, "e' diversa o non risolta"),
    (("/vetrina", "Scarica PDF", "GET /static/altra.pdf"), {}, "mai chiesta"),
    (("/guide/it", "Deutsch", "GET /guide/en"), {}, "nessuna voce in uso"),
    # una destinazione ignota con lo stesso testo potrebbe essere quella premuta
    (("/vetrina", "Doppio", "GET /note"), {}, "ambiguo: 2 voci"),
    (("/riservata", "Note legali", "GET /note"), {}, "ruoli della voce da determinare"),
    (("/vetrina", "Leggi le note", "GET /note"), {"prova": "prova_finta"}, "servita dalla prova"),
    (("/vetrina", "Leggi le note", "GET /note"), {"prova": "prova_scritta"}, "servita dalla prova"),
])
def test_nessun_abbinamento_se_resta_un_dubbio(matrice, vetrina, clic, altro, motivo):
    voci, (scarto,) = _premi(matrice, vetrina, *clic, **altro)
    assert not voci and motivo in scarto, scarto


def test_risposta_solo_inoltrata_e_testo_tutto_dinamico(matrice, vetrina):
    leggi = [("Leggi le note", "/note")]
    assert _premi(matrice, vetrina, "/vetrina", "Leggi le note", "GET /note", prova="prova_inoltrata") == (leggi, [])
    # {voce} vale solo i testi scritti in scegli(): esclude "Leggi le note" ma non "Continua il lavoro"
    copia = json.loads(json.dumps(vetrina))
    next(e for e in copia["elementi"] if e["testo"] == "Leggi le note").update(_testo="Continua il lavoro", testo="Continua il lavoro")
    voci, (scarto,) = _premi(matrice, copia, "/vetrina", "Continua il lavoro", "GET /note")
    assert not voci and "ambiguo: 2 voci" in scarto


def test_ruoli_da_determinare_mai_dichiarati_completi(matrice, vetrina):
    copia = json.loads(json.dumps(vetrina))
    nota = next(e for e in copia["elementi"] if e["testo"] == "Note legali")
    assert nota["ruoli"] == matrice.SCONOSCIUTO
    riga = {**_riga("prova_premi", "Note legali", "arrivo", ruolo="visitatore", pagina="/"), "destinazione": "",
            "premuti": [{"pagina": "/", "pulsante": "Note legali", "destinazione": "GET /note"}]}
    esiti, _ = matrice.abbina(copia, {"commit": SHA_PROVA, "controlli": [riga]}, matrice.Prove({"p": PROVE_VETRINA}),
                              matrice.richieste_da_log(REGISTRO_VETRINA), GIRO)
    archivio = {"voci": {}, "non_abbinati": {}}
    matrice.unisci_archivio(archivio, esiti, [], GIRO, set())
    copia["sha_codice"] = SHA_PROVA
    matrice.applica_esiti(copia, archivio)
    assert copia["conteggi_esiti"]["provati sul codice attuale"] == 1 and copia["conteggi_esiti"]["provati per tutti i ruoli previsti"] == 0
    assert matrice.esito_md(nota) == "provato (visitatore); da provare per gli altri ruoli, da determinare"
    assert "mancano: gli altri ruoli, da determinare" in matrice.in_da_provare(copia)


def test_pagina_di_errore_possibile_solo_dove_il_registro_mostra_un_errore(matrice, vetrina):
    copia = json.loads(json.dumps(vetrina))
    leggi = next(e for e in copia["elementi"] if e["testo"] == "Leggi le note")
    copia["elementi"].append({**leggi, "id": "E-errore", "file": matrice.PAGINE_DI_ERRORE, "_pagine": [], "_tag": None})
    clic = ("/vetrina", "Leggi le note", "GET /note")
    assert _premi(matrice, copia, *clic)[0] == [("Leggi le note", "/note")]
    guasto = REGISTRO_VETRINA + '\nINFO: "GET /vetrina HTTP/1.1" 404 Not Found'
    assert "ambiguo: 2 voci" in _premi(matrice, copia, *clic, registro=guasto)[1][0]


# --- dominio, query, ancora e posizione annotati dal browser, e prove che verificano soltanto un rifiuto ---------
def _posto(*tag):
    """"div.barra a.btn": i tag dal piu' esterno, come li annota la spia dei clic."""
    pezzi = [re.fullmatch(r"([a-z]+)(?:#([\w-]+))?((?:\.[\w-]+)*)", t) for t in tag]
    return [{"tag": p[1], "id": p[2] or "", "classi": p[3].split(".")[1:]} for p in pezzi]


BARRA, LATO = ("main.pagina", "div.barra", "a.btn"), ("aside.lato", "div.latoPulsanti", "a.btn")


def _visto(matrice, dati, clic, atteso="arrivo", risposte=None, esito="riuscita", ruolo="visitatore", **visti):
    nuovi = {"schema": "http", "dominio": "", "query": [], "ancora": "", "posizione": [], **visti}
    pagina, pulsante, destinazione = clic
    riga = {**_riga("prova_premi", pulsante, atteso, esito, "assert 1 == 2" if esito == "fallita" else "come atteso", ruolo, pagina),
            "destinazione": "", "premuti": [{"pagina": pagina, "pulsante": pulsante, "destinazione": destinazione, **nuovi}]}
    riga["risposte"] = [{"richiesta": destinazione, "stato": 200, "verso": ""}] if risposte is None else risposte
    registro = REGISTRO_VETRINA + '\nINFO: "GET /doppia HTTP/1.1" 200 OK\nINFO: "GET /semplice HTTP/1.1" 200 OK'
    esiti, scarti = matrice.abbina(dati, {"commit": SHA_PROVA, "controlli": [riga]}, matrice.Prove({"p": PROVE_VETRINA}),
                                   matrice.richieste_da_log(registro), GIRO, matrice.errori_da_log(registro))
    voci = {e["id"]: e for e in dati["elementi"]}
    return [voci[i] for i in esiti], [s["motivo"] for s in scarti]


ESCI = ("/doppia", "Esci", "GET /note")


@pytest.mark.parametrize("posizione, funzione", [(BARRA, "doppia"), (LATO, "lato"), (("body.x", *LATO), "lato")])
def test_la_posizione_distingue_due_pulsanti_uguali(matrice, vetrina, posizione, funzione):
    (voce,), scarti = _visto(matrice, vetrina, ESCI, posizione=_posto(*posizione))
    assert voce["funzione"] == funzione and not scarti


@pytest.mark.parametrize("posizione, motivo", [
    ((), "ambiguo: 2 voci"),
    (("main.pagina", "div.barra", "a.btn.altro"), "la posizione non basta"),  # una classe che il codice non spiega
    (("main.pagina", "details", "summary"), "non e' quella di nessuna voce"),
    (("aside.lato", "div.latoPulsanti", "a.altro"), "non e' quella di nessuna voce"),
])
def test_posizione_dubbia_lascia_la_riga_non_abbinata(matrice, vetrina, posizione, motivo):
    voci, (scarto,) = _visto(matrice, vetrina, ESCI, posizione=_posto(*posizione))
    assert not voci and motivo in scarto, scarto


def _senza_contenitori(voce):
    """Come se il codice non dicesse dove finisce il pezzo di HTML scritto da doppia(), per esempio dopo un replace()."""
    return voce if voce["funzione"] != "doppia" else {**voce, "_posti": [{**p, "sopra": []} for p in voce["_posti"]]}


def test_un_contenitore_con_parti_dinamiche_o_citato_altrove_non_esclude_nulla(matrice, vetrina):
    assert {"lato", "latoPulsanti"} & set(vetrina["_chiusi"]) == {"latoPulsanti"}, "\"lato\" e' anche il nome di una funzione"
    assert "barra" not in vetrina["_chiusi"]
    copia = {**vetrina, "_chiusi": [], "elementi": [_senza_contenitori(e) for e in vetrina["elementi"]]}
    voci, (scarto,) = _visto(matrice, copia, ESCI, posizione=_posto(*LATO))
    assert not voci and "ambiguo: 2 voci" in scarto


def test_un_contenitore_chiuso_non_toglie_l_unica_voce(matrice, vetrina):
    sola = _senza_contenitori(next(e for e in vetrina["elementi"] if e["funzione"] == "doppia" and e["testo"] == "Esci"))
    candidate = [(sola, matrice.CERTO, matrice.CERTO)]
    assert matrice._per_posto(candidate, {"posizione": _posto(*LATO)}, {"latoPulsanti"}) == candidate


def test_due_pulsanti_uguali_premuti_nello_stesso_controllo(matrice, vetrina):
    clic = {"pagina": "/doppia", "pulsante": "Esci", "destinazione": "GET /note", "dominio": "", "query": [], "ancora": ""}
    riga = {"pagina": "/doppia", "elemento": "Esci", "premuti": [{**clic, "posizione": _posto(*p)} for p in (BARRA, LATO)]}
    with pytest.raises(LookupError, match="piu' clic con lo stesso testo"):
        matrice._clic_della_prova(riga)
    riga["premuti"] = [{**clic, "posizione": _posto(*BARRA)}] * 2
    assert matrice._clic_della_prova(riga)["pagina"] == "/doppia"


@pytest.mark.parametrize("clic, visti, testo", [
    (("/vetrina", "Ente", "GET /scheda"), {"schema": "https", "dominio": "enti.example.org"}, "Ente"),
    (("/vetrina", "Ente", "GET /scheda"), {"schema": "https", "dominio": "altri.example.org"}, None),
    (("/vetrina", "Vai in fondo", "GET /vetrina"), {"ancora": "fondo"}, "Vai in fondo"),
    (("/vetrina", "Vai in fondo", "GET /vetrina"), {"ancora": "cima"}, None),
    (("/vetrina", "Scrivici", "GET aiuto@example.org"), {"schema": "mailto", "query": [["subject", "Aiuto"]]}, "Scrivici"),
    (("/vetrina", "Scrivici", "GET aiuto@example.org"), {"schema": "mailto", "query": [["subject", "Altro"]]}, None),
    (("/stili", "Avorio", "GET /stili"), {"query": [["stile", "a"]]}, "Avorio"),
    (("/stili", "Avorio", "GET /stili"), {"query": [["stile", "b"]]}, None),
    (("/vetrina", "Leggi le note", "GET /note"), {}, "Leggi le note"),
    (("/vetrina", "Leggi le note", "GET /note"), {"dominio": "altri.example.org"}, None),
    (("/vetrina", "Leggi le note", "GET /note"), {"query": [["voce", "1"]]}, None),
    (("/vetrina", "Come arrivare", "GET /mappa"), {"dominio": "mappe.example.org"}, None),
])
def test_dominio_query_e_ancora_devono_coincidere(matrice, vetrina, clic, visti, testo):
    voci, _ = _visto(matrice, vetrina, clic, **visti)
    assert [v["testo"] for v in voci] == ([testo] if testo else [])


def test_indirizzo_dichiarato_ma_dominio_visto_diverso(matrice, vetrina):
    clic, atteso = ("/vetrina", "Come arrivare", "GET /mappa"), "apre https://mappe.example.org/mappa"
    assert _visto(matrice, vetrina, clic, atteso, dominio="mappe.example.org")[0]
    assert not _visto(matrice, vetrina, clic, atteso, dominio="altri.example.org")[0]
    assert not _visto(matrice, vetrina, clic, atteso)[0], "una pagina dell'app non e' un altro sito"
    assert _visto(matrice, vetrina, clic, "apre http://127.0.0.1:8000/mappa")[0]


SALVA_NUOVA = ("/nuova", "Salva", "POST /cose/nuova")


@pytest.mark.parametrize("atteso, risposta, motivo", [
    ("salvato", (303, "/cose/…"), None),
    ("salvato", (200, ""), None),
    ("salvato", None, "non ha ricevuto la richiesta"),  # il browser ha fermato l'invio
    ("salvato", (422, ""), "verifica un rifiuto"),
    ("salvato", (303, "/nuova?err"), "verifica un rifiuto"),
    ("salvato", (303, "/login?next&expired"), "verifica un rifiuto"),
    ("volume sbagliato: lo spiega, tiene i dati e non usa QR", (200, ""), "verifica un rifiuto"),
    ("QR finiti: lo spiega e non crea", (303, "/altra"), "verifica un rifiuto"),
])
def test_un_rifiuto_non_prova_l_azione_riuscita(matrice, vetrina, atteso, risposta, motivo):
    risposte = [{"richiesta": SALVA_NUOVA[2], "stato": risposta[0], "verso": risposta[1]}] if risposta else []
    voci, scarti = _visto(matrice, vetrina, SALVA_NUOVA, atteso, risposte)
    assert (len(voci), len(scarti)) == ((0, 1) if motivo else (1, 0)) and (not motivo or motivo in scarti[0])


def test_un_link_con_la_sessione_scaduta_non_si_e_aperto(matrice, vetrina):
    copia = json.loads(json.dumps(vetrina))
    for e in copia["elementi"]:
        e["ruoli"] = ["visitatore", "cantina"]
    clic, accesso = ("/vetrina", "Leggi le note", "GET /note"), [{"richiesta": "GET /note", "stato": 303, "verso": "/login?expired&next"}]
    assert _visto(matrice, copia, clic, risposte=accesso)[0], "il visitatore viene invitato a entrare"
    for atteso, risposte in (("si apre", accesso), ("a sessione scaduta chiede di accedere", None)):
        voci, (scarto,) = _visto(matrice, copia, clic, atteso, risposte, ruolo="cantina")
        assert not voci and "verifica un rifiuto" in scarto


def test_rifiuto_negli_esiti_vecchi_e_controllo_del_rifiuto_fallito(matrice, vetrina):
    voci, (scarto,) = _premi(matrice, vetrina, *SALVA_NUOVA, "sessione scaduta: si torna al login")
    assert not voci and "verifica un rifiuto" in scarto
    assert _visto(matrice, vetrina, SALVA_NUOVA, "volume sbagliato: non salva", [], "fallita")[0], "un controllo fallito resta un segnale"


@pytest.mark.parametrize("atteso", [
    "lotto salvato, QR assegnato, un credito usato e passo successivo aperto", "doppio clic con la rete lenta: salvato, nessuna pagina d'errore",
    "una prova di 90 giorni e nessun ordine", "invito revocato e collegamento non più valido", "studio e cantina collegati in sola vista"])
def test_un_azione_riuscita_non_sembra_un_rifiuto(matrice, atteso):
    assert not matrice.RIFIUTO.search(atteso)


# --- voci riconosciute dal posto, moduli inviati, metodi per interfaccia, combinazioni impossibili ----------------
BOTTEGA = '''
from fastapi import APIRouter, Request

router = APIRouter()


def require_any_role(request, ruoli): ...
def clienti(): ...


def guscio(corpo, azioni=""):
    if not azioni:
        azioni = '<a class="btn" href="/entra">Accedi</a>'
    testata = f'<div class="testata"><h1>Bottega</h1><a href="/">Inizio</a>{azioni}</div>'
    return f'<html><body><main class="corpo">{testata}{corpo}</main></body></html>'


def riga(prima, x):
    return f'<a class="voce{" scelta" if prima else ""}" href="/articolo/{x["id"]}">{x["titolo"]}</a>'


def consiglio(x):
    return ("Completa la scheda", f"/articolo/{x}") if x else ("Tutto pronto", "/elenco")


@router.get("/elenco")
def elenco(request: Request):
    require_any_role(request, ("winery",))
    righe = "".join(f"<li>{riga(i == 0, x)}</li>" for i, x in enumerate(leggi()))
    testo, dove = consiglio(1)
    corpo = f'<ul class="lista">{righe}</ul><div class="aiuto"><a class="btn" href="{dove}">{testo}</a></div>'
    return guscio(corpo, '<a class="btn" href="/entra">Accedi</a>')


@router.get("/articolo/{id}")
def articolo(request: Request, id: int):
    require_any_role(request, ("winery",))
    html = f'<form class="scheda" method="post" action="/articolo/{id}">'
    html += '<button class="btn" name="che" value="bozza">Salva</button><button class="btn" name="che" value="via">Pubblica</button>'
    html += "</form>"
    html += f'<form class="via" method="post" action="/articolo/{id}/togli"><button class="btn">Togli</button></form>'
    html += f'<form class="cerca" action="/elenco"><button {extra(id)}>Cerca</button></form>'
    return guscio(html)


@router.post("/articolo/{id}")
def salva(request: Request, id: int):
    require_any_role(request, ("winery",))


@router.post("/articolo/{id}/togli")
def togli(id: int): ...


@router.get("/entra")
def entra(): ...


@router.get("/scelta")
def scelta(request: Request):
    ruoli = ("admin", "winery") if clienti() else ("admin",)
    require_any_role(request, ruoli)
    return ""


def collega(url, testo):
    return f'<a href="{url}">{testo}</a>' if url else ""


@router.get("/scheda/{slug}")
def scheda(slug: str = ""):
    base = "/scheda/" + (slug or "nuova")
    indirizzo = "https://uno.example" if clienti() else "https://due.example"
    html = f'<a href="{indirizzo}">{indirizzo}</a>' + collega("tel:" + carica() if carica() else "", "Chiama")
    if slug:
        html += collega(base + "/stampa", "Stampa")
    return html


@router.get("/scheda/{slug}/stampa")
def stampa(slug: str): ...


class Uno:
    def mostra(self):
        return '<a href="/elenco">Dal primo</a>'

    def dimenticato(self):
        return '<a href="/elenco">Mai</a>'


class Due:
    def mostra(self):
        return '<a href="/elenco">Dal secondo</a>'


TIPI = {"uno": Uno(), "due": Due()}


@router.get("/tipo/{quale}")
def tipo(quale: str):
    return TIPI[quale].mostra()


@router.get("/tipo/speciale")
def coperta():
    return '<a href="/elenco">Coperto</a>'


@router.post("/tipo/speciale")
def aperta(righe=None):
    testo, dove = "Gestisci" if righe else "Invita", "#gestisci" if righe else "#invita"
    if righe:
        return '<a href="/elenco">Con righe</a>'
    return f'<a href="/elenco">Aperto</a><a href="{dove}">{testo}</a>'
    return '<a href="/elenco">Dopo la fine</a>'
'''
PROVE_BOTTEGA = '''
def prova_clic(nav, page, pagina, nome, atteso):
    with nav.controllo(pagina, nome, atteso):
        page.get_by_role("button", name=nome).click()
        expect(page).to_have_url("x")

def prova_stato(nav, page, pagina, nome, atteso):
    with nav.controllo(pagina, nome, atteso):
        page.get_by_role("button", name=nome).click()
        assert risposta.status == 200
'''
REGISTRO_BOTTEGA = "\n".join(f'INFO: "{r} HTTP/1.1" 200 OK' for r in (
    "GET /elenco", "GET /articolo/7", "POST /articolo/7", "POST /articolo/7/togli", "GET /tipo/uno", "GET /entra"))


@pytest.fixture(scope="module")
def bottega(matrice, tmp_path_factory):
    radice = tmp_path_factory.mktemp("bottega")
    for cartella in ("finta_bottega", "tests"):
        (radice / cartella).mkdir()
    (radice / "finta_bottega/__init__.py").write_text("", encoding="utf-8")
    (radice / "finta_bottega/pagine.py").write_text(BOTTEGA, encoding="utf-8")
    sys.path.insert(0, str(radice))
    try:
        from finta_bottega.pagine import router

        app = FastAPI()
        app.include_router(router)
        yield matrice.costruisci(radice, matrice.Progetto.da_cartella(radice, "finta_bottega"), matrice.rotte_app(app), sha="abc")
    finally:
        sys.path.remove(str(radice))


def _bottega(matrice, dati, clic, posizione, ruolo="cantina", prova="prova_clic", risposte=None, dopo=(), registro=REGISTRO_BOTTEGA):
    """(voci provate, motivi degli scarti) per un clic visto dal browser in quel posto."""
    pagina, pulsante, destinazione = clic
    visto = {"schema": "http", "dominio": "", "sito": "", "query": [], "ancora": ""}
    premuti = [{**visto, "pagina": p, "pulsante": t, "destinazione": d, "posizione": _posto(*x)} for p, t, d, x in ((*clic, posizione), *dopo)]
    riga = {**_riga(prova, pulsante, "fatto", ruolo=ruolo, pagina=pagina), "destinazione": "", "premuti": premuti,
            "risposte": [{"richiesta": destinazione, "stato": 200, "verso": ""}] if risposte is None else risposte}
    esiti, scarti = matrice.abbina(dati, {"commit": SHA_PROVA, "controlli": [riga]}, matrice.Prove({"p": PROVE_BOTTEGA}),
                                   matrice.richieste_da_log(registro), GIRO, matrice.errori_da_log(registro))
    voci = {e["id"]: e for e in dati["elementi"]}
    assert all(list(e["ruoli"]) == [ruolo] for e in esiti.values()), "vale solo per il ruolo che ha premuto"
    return sorted((voci[i]["tipo"], voci[i]["testo"]) for i in esiti), [s["motivo"] for s in scarti]


LISTA = ("main.corpo", "ul.lista", "li")
SCHEDA = ("main.corpo", "form.scheda", "button.btn")
TITOLO = ("/elenco", "Un titolo dal database", "GET /articolo/…")
PUBBLICA = ("/articolo/…", "Pubblica", "POST /articolo/…")


@pytest.mark.parametrize("clic, posizione, voci", [
    # il titolo arriva dal database: bastano pagina, destinazione e posto, con la classe scelta da una condizione
    (TITOLO, (*LISTA, "a.voce"), [("link", '{x["titolo"]}')]),
    (TITOLO, (*LISTA, "a.voce.scelta"), [("link", '{x["titolo"]}')]),
    # testo e destinazione vengono da una funzione
    (("/elenco", "Completa la scheda", "GET /articolo/…"), ("main.corpo", "div.aiuto", "a.btn"), [("link", "{testo}")]),
    # il modulo e' aperto in un'altra stringa: si provano insieme il pulsante e il modulo
    (PUBBLICA, SCHEDA, [("modulo", ""), ("pulsante di invio", "Pubblica")]),
    (("/articolo/…", "Togli", "POST /articolo/…/togli"), ("main.corpo", "form.via", "button.btn"), [("modulo", ""), ("pulsante di invio", "Togli")]),
])
def test_voci_riconosciute_dal_posto(matrice, bottega, clic, posizione, voci):
    trovate, scarti = _bottega(matrice, bottega, clic, posizione)
    assert not scarti and [(t, x.replace("'", '"')) for t, x in trovate] == voci


@pytest.mark.parametrize("clic, posizione, altro, motivo", [
    (TITOLO, (*LISTA, "a.altra"), {}, "nessuna voce"),  # posto diverso
    (TITOLO, ("main.corpo", "div.aiuto", "a.voce"), {}, "nessuna voce"),  # contenitore diverso
    (TITOLO, (), {}, "nessuna voce"),  # posto non annotato
    (("/elenco", "Un titolo dal database", "GET /elenco"), (*LISTA, "a.voce"), {}, "nessuna voce"),  # destinazione diversa
    (("/articolo/…", "Un titolo dal database", "GET /articolo/…"), (*LISTA, "a.voce"), {}, "nessuna voce"),  # pagina diversa
    (TITOLO, (*LISTA, "a.voce"), {"ruolo": "studio"}, "ruolo non previsto"),
    (TITOLO, (*LISTA, "a.voce"), {"prova": "prova_stato"}, "senza un controllo"),  # sola risposta 200
    (TITOLO, (*LISTA, "a.voce"), {"dopo": [("/articolo/…", "Altro", "", ("main.corpo", "button"))]}, "clic successivo"),
    (TITOLO, (*LISTA, "a.voce"), {"registro": 'INFO: "GET /elenco HTTP/1.1" 200 OK'}, "mai chiesta"),
    (PUBBLICA, SCHEDA, {"ruolo": "studio"}, "ruolo non previsto"),
    (PUBBLICA, SCHEDA, {"prova": "prova_stato"}, "senza un controllo"),
    (PUBBLICA, SCHEDA, {"risposte": []}, "non ha ricevuto la richiesta"),
    (PUBBLICA, SCHEDA, {"risposte": [{"richiesta": "POST /articolo/…", "stato": 422, "verso": ""}]}, "verifica un rifiuto"),
    (("/elenco", "Pubblica", "POST /articolo/…"), SCHEDA, {}, "nessuna voce"),
    # il pulsante puo' avere un aria-label che il codice non mostra: non si dice mai che e' lui
    (("/articolo/…", "Altro nome", "GET /elenco"), ("main.corpo", "form.cerca", "button"), {}, "nessuna voce"),
])
def test_dal_posto_nessun_abbinamento_se_resta_un_dubbio(matrice, bottega, clic, posizione, altro, motivo):
    voci, (scarto,) = _bottega(matrice, bottega, clic, posizione, **altro)
    assert not voci and motivo in scarto, scarto


def test_due_voci_nello_stesso_posto_restano_ambigue(matrice, bottega):
    copia = json.loads(json.dumps(bottega))
    titolo = next(e for e in copia["elementi"] if "titolo" in e["testo"])
    copia["elementi"].append({**titolo, "id": "E-gemella", "_testo": matrice.din("altro"), "_tag": None})
    voci, (scarto,) = _bottega(matrice, copia, TITOLO, (*LISTA, "a.voce"))
    assert not voci and "nessuna voce" in scarto


def test_il_modulo_si_prova_solo_se_e_uno_solo(matrice, bottega):
    pulsante = [("pulsante di invio", "Pubblica")]
    # il browser non vede alcun modulo intorno, o ne vede un altro: resta provato il solo pulsante
    assert _bottega(matrice, bottega, PUBBLICA, ("main.corpo", "button.btn"))[0] == pulsante
    copia = json.loads(json.dumps(bottega))
    modulo = next(e for e in copia["elementi"] if e["tipo"] == "modulo" and e["destinazione"] == "/articolo/{id}")
    copia["elementi"].append({**modulo, "id": "E-gemello", "_tag": None})
    assert _bottega(matrice, copia, PUBBLICA, SCHEDA)[0] == pulsante


def test_il_codice_dice_dove_finisce_un_pezzo_di_html(bottega):
    (accedi,) = [e for e in bottega["elementi"] if e["testo"] == "Accedi" and e["funzione"] == "guscio"]
    assert accedi["pagine"] == ["/articolo/{id}"], "/elenco passa sempre le sue azioni"
    (proprio,) = [e for e in bottega["elementi"] if e["testo"] == "Accedi" and e["funzione"] == "elenco"]
    for voce in (accedi, proprio):
        assert [[c for n in p["sopra"] for c in n["classi"]] for p in voce["_posti"]] == [["corpo", "testata"]]


def test_ruoli_scelti_da_un_opzione(bottega):
    (scelta,) = [r for r in bottega["rotte"] if r["percorso"] == "/scelta"]
    assert scelta["ruoli"] == ["cantina", "admin"]


def test_combinazioni_che_il_codice_non_puo_mostrare(bottega):
    voci = {(e["testo"], e["destinazione"]) for e in bottega["elementi"] if e["funzione"] in ("scheda", "collega")}
    # lo stesso valore per testo e indirizzo; nessun link vuoto; "nuova" non ha la stampa, che serve solo con uno slug
    assert voci == {("https://uno.example", "https://uno.example"), ("https://due.example", "https://due.example"),
                    ("Chiama", "tel:{carica()}"), ("Stampa", "/scheda/{slug}/stampa")}


def test_due_scelte_con_la_stessa_condizione_vanno_insieme(bottega):
    voci = {(e["testo"], e["destinazione"]) for e in bottega["elementi"] if e["funzione"] == "aperta" and "#" in e["destinazione"]}
    assert voci == {("Invita", "#invita"), ("Gestisci", "#gestisci")}


def test_codice_non_raggiunto_solo_con_la_prova(bottega):
    voci = {e["testo"]: e for e in bottega["elementi"] if e["funzione"].startswith(("Uno", "Due"))}
    assert voci["Dal primo"]["in_uso"] == voci["Dal secondo"]["in_uso"] == "si", "un metodo chiamato per interfaccia e' vivo"
    assert voci["Dal primo"]["pagine"] == ["/tipo/{quale}"] and voci["Dal primo"]["ruoli"] != "da determinare"
    altre = {e["testo"]: e for e in bottega["elementi"] if e["funzione"] in ("coperta", "aperta")}
    assert altre["Con righe"]["in_uso"] == "si", "un return dentro un if non chiude la funzione"
    assert altre["Dopo la fine"]["in_uso"].startswith("no") and "esce sempre prima" in altre["Dopo la fine"]["prova_non_uso"]
    assert altre["Aperto"]["in_uso"] == "si", "un altro metodo non e' coperto"
    assert altre["Coperto"]["in_uso"].startswith("no") and "GET /tipo/speciale non risponde mai: prima risponde" in altre["Coperto"]["prova_non_uso"]
    assert voci["Mai"]["in_uso"].startswith("no") and voci["Mai"]["prova_non_uso"] == "nessun punto del codice la nomina"


def test_pagina_di_errore_provata_solo_se_la_risposta_era_un_errore(matrice, bottega):
    copia = json.loads(json.dumps(bottega))
    entra = next(e for e in copia["elementi"] if e["testo"] == "Accedi" and e["funzione"] == "guscio")
    copia["elementi"].append({**entra, "id": "E-errore", "file": matrice.PAGINE_DI_ERRORE, "_pagine": [], "_possibili": [], "_tag": None,
                              "_testo": "Torna", "testo": "Torna", "ruoli": list(matrice.RUOLI)})
    clic, posto = ("/elenco", "Torna", "GET /entra"), ("main.corpo", "div.testata", "a.btn")
    guasto = REGISTRO_BOTTEGA + '\nINFO: "GET /elenco HTTP/1.1" 403 Forbidden'
    for stato, voci in ((403, [("link", "Torna")]), (200, [])):
        risposte = [{"richiesta": "GET /elenco", "stato": stato, "verso": ""}, {"richiesta": "GET /entra", "stato": 200, "verso": ""}]
        assert _bottega(matrice, copia, clic, posto, ruolo="studio", risposte=risposte, registro=guasto)[0] == voci


def test_un_ruolo_ammesso_dal_codice_sulla_propria_risorsa(matrice, bottega):
    copia = json.loads(json.dumps(bottega))
    rotta = next(r for r in copia["rotte"] if r["percorso"] == "/elenco")
    rotta["ruoli_in_piu_nel_codice"] = ["studio"]
    assert _bottega(matrice, copia, TITOLO, (*LISTA, "a.voce"), ruolo="studio")[0]
    voci, (scarto,) = _bottega(matrice, copia, TITOLO, (*LISTA, "a.voce"), ruolo="business")
    assert not voci and "ruolo non previsto" in scarto


# --- tutte le etichette di un pulsante e combinazioni escluse dal valore di una variabile -------------------------
LETTERE = "abcdefgh"
NEGOZIO = '''
def compra(chi, testo="Compra", spento=False):
    scritta = "Non in vendita" if spento else testo
    if chi:
        scritta = "Paga " + prezzo(chi)
    return f'<form method="post" action="/paga"><button>{scritta}</button></form>'
def prezzo(n): return f"{n} euro"
def utente(): ...

def pagina():
    return ''' + " + ".join(f'compra(utente(), "Compra {c}")' for c in LETTERE) + '''


def scopri(i, tema):
    testo = ""
    if tema == "sole":
        testo = ("Uno", "Due", "Tre")[i]
    elif tema:
        testo = ("Quattro", "Cinque")[i]
    if testo:
        testo = f'<a href="/scopri">Vai · {testo}</a>'
    return testo


def percorso(tipo, n):
    if tipo in ("carta", "buono"):
        radice = "carte" if tipo == "carta" else "buoni"
        return f"/{radice}/{n}/qr"
    if tipo == "vino":
        return f"/vini/{n}/file"
    return f"/altro/{n}/qr"


def file(tipo, n):
    dove = percorso(tipo, n)
    testo = "Apri il vino" if tipo == "vino" else "Scarica QR " + ("interno" if tipo == "magazzino" else "pubblico")
    return f'<a href="{dove}">{testo}</a>'


def file_riscritto(tipo, n):
    dove = percorso(tipo, n)
    tipo = leggi(n)
    testo = "Apri il vino" if tipo == "vino" else "Scarica QR"
    return f'<a href="{dove}">{testo}</a>'


def in_un_ciclo(righe):
    fuori, testo = "", "Primo"
    for r in righe:
        fuori += f'<a href="/ciclo">{testo}</a>'
        testo = "Secondo"
    return fuori
'''


@pytest.fixture(scope="module")
def negozio(matrice, tmp_path_factory):
    radice = tmp_path_factory.mktemp("negozio")
    (radice / "finto_negozio").mkdir()
    (radice / "finto_negozio/__init__.py").write_text("", encoding="utf-8")
    (radice / "finto_negozio/pagine.py").write_text(NEGOZIO, encoding="utf-8")
    voci, _ = matrice.elementi_python(matrice.Progetto.da_cartella(radice, "finto_negozio"))
    return lambda funzione: {(matrice.mostra(v["testo"]), matrice.mostra(v["destinazione"])): v for v in voci
                             if v["funzione"].nome == funzione and v["tipo"] != "modulo"}


def test_tutte_le_etichette_di_un_pulsante(negozio):
    voci = negozio("compra")
    assert {t for t, _ in voci} == {"Non in vendita", "Paga {utente()} euro"} | {f"Compra {c}" for c in LETTERE}
    assert all(v["elenco_certo"] for v in voci.values())


def test_un_etichetta_non_contiene_il_link_che_la_riusa(negozio):
    assert {t for t, _ in negozio("scopri")} == {f"Vai · {n}" for n in ("Uno", "Due", "Tre", "Quattro", "Cinque")}


def test_il_valore_di_una_variabile_esclude_le_combinazioni(negozio):
    assert set(negozio("file")) == {
        ("Apri il vino", "/vini/{n}/file"), ("Scarica QR pubblico", "/carte/{n}/qr"), ("Scarica QR pubblico", "/buoni/{n}/qr"),
        ("Scarica QR pubblico", "/altro/{n}/qr"), ("Scarica QR interno", "/altro/{n}/qr")}


def test_senza_certezza_le_combinazioni_restano(negozio):
    # "tipo" cambia fra l'indirizzo e il testo: nessuna combinazione si puo' escludere
    assert len(negozio("file_riscritto")) == 8
    # un'assegnazione piu' in basso puo' arrivare con il giro dopo
    assert {t for t, _ in negozio("in_un_ciclo")} == {"Primo", "Secondo"}


def test_troppe_etichette_si_segnalano(matrice):
    testi = [(f"Voce {n}", {}) for n in range(matrice.TESTI_MASSIMI + 1)]
    trovati, tutte = matrice.etichette(lambda *_: testi, "x")
    assert len(trovati) == matrice.TESTI_MASSIMI and not tutte
    assert matrice.etichette(lambda *_: [("Vai", {}), ('<a href="/x">Vai</a>', {})], "x") == (["Vai"], False)


def test_le_etichette_non_ricavabili_sono_visibili(matrice, bottega):
    copia = json.loads(json.dumps(bottega))
    titolo = next(e for e in copia["elementi"] if "titolo" in e["testo"])
    pubblica = next(e for e in copia["elementi"] if e["testo"] == "Pubblica")
    assert not titolo["etichette_certe"] and matrice.SENZA_ELENCO in titolo["nota"]
    assert pubblica["etichette_certe"] and matrice.SENZA_ELENCO not in pubblica["nota"]
    elencate = copia["controlli"]["etichette_non_ricavabili_dal_codice"]
    assert titolo["id"] in elencate and pubblica["id"] not in elencate
    matrice.applica_esiti(copia, {"voci": {}, "non_abbinati": {}})
    assert "### etichette non ricavabili dal codice" in matrice.in_markdown(copia)
    assert re.search(rf"\| {titolo['id']} \|.*{matrice.SENZA_ELENCO}", matrice.in_da_provare(copia))


# --- varianti senza ripetizioni e ruoli ricavati da una funzione -------------------------------------------------


def test_varianti_provate_scritte_una_volta_sola(con_esiti, matrice):
    copia, abbina = con_esiti
    (salva,) = elementi(copia, "Salva ora")
    salva.update(_testo="Salva " + matrice.din("quando"), testo_dinamico=True)
    poi = ("/cose/…", "Salva poi", "POST /cose/…/salva")

    def riga_di(*righe):
        esiti, scarti = abbina(*righe)
        assert not scarti
        archivio = {"voci": {}, "non_abbinati": {}}
        matrice.unisci_archivio(archivio, esiti, [], GIRO, set())
        copia["sha_codice"] = SHA_PROVA
        matrice.applica_esiti(copia, archivio)
        (riga,) = [r for r in matrice.in_da_provare(copia).splitlines() if r.startswith(f"- {salva['id']} ")]
        return riga.split(" · ")[-1]

    ora = [_osservata("prova_salva", "Salva ora", "salvato", SALVA, ruolo=r) for r in ("cantina", "studio")]
    assert riga_di(*ora) == "provata solo per «Salva ora»"
    # Se un ruolo ha premuto altro, si vede quale: nessuna variante passa a un ruolo che non l'ha premuta.
    assert riga_di(*ora, _osservata("prova_salva", "Salva ora", "salvato", poi, ruolo="studio")) == (
        "provata solo per «Salva ora» (cantina); «Salva ora», «Salva poi» (studio)")


REGOLE = '''
from finto_auth.auth_core import get_current_user, require_any_role


def clienti(): ...


def ruoli_apertura():
    return ("admin", "winery", "studio") if clienti() else ("admin",)


def ruoli_dal_database():
    ruoli = leggi()
    return ruoli


def ruoli_con_filtro():
    if clienti():
        return leggi()
    return ("admin",)


def proprietario(request):
    return require_any_role(request, ruoli_apertura())


def utente_o_niente(request):
    try:
        return get_current_user(request)
    except HTTPException as errore:
        if errore.status_code == 303:
            return None
        raise


def utente_e_basta(request):
    try:
        return get_current_user(request)
    except HTTPException:
        raise


def scheda(request): return proprietario(request)
def da_database(request): return require_any_role(request, ruoli_dal_database())
def con_filtro(request): return require_any_role(request, ruoli_con_filtro())


def invito(request):
    utente = utente_o_niente(request)
    return "Accetta" if utente else "Accedi"


def pagina_invito(request): return invito(request)


INVITO_COOKIE = "invito"
ALTRO_COOKIE = "session_token"


def invito_dal_cookie(request): return request.cookies.get(INVITO_COOKIE) and invito(request)
def legge_la_sessione(request): return request.cookies.get(ALTRO_COOKIE) and invito(request)


def respinge(request):
    if not utente_o_niente(request):
        raise HTTPException(403)
    return "ok"


def rimanda(request):
    if not utente_o_niente(request):
        return RedirectResponse("/login")
    return "ok"


def guarda_il_ruolo(request):
    utente = utente_o_niente(request)
    return "ok" if utente and utente["role"] == "admin" else "no"


def controlla_altrove(request):
    return altra_porta(request, utente_o_niente(request))


def altra_porta(request, utente): return porta_interna(utente)
def porta_interna(utente): return ultima_porta(utente)
def ultima_porta(utente): return _require_admin(utente)


def area(request): return casa(utente_o_niente(request), "")


def casa(utente, prima):
    return prima or ("/admin" if utente.get("tipo") == "admin" else "/app")


def pagina_del_sito(request):
    utente = utente_o_niente(request)
    html = "<p>Ciao</p>"
    if utente:
        html = html.replace("Accedi", casa(utente, ""))
    return html


def filtrata(request):
    utente = utente_o_niente(request)
    if controllo(utente):
        return "Vietato"
    return "ok"


def controllo(utente): return utente["stato"]


def nessuno_entrato(request):
    try:
        get_current_user(request)
    except HTTPException:
        return True
    except Exception:
        return not request.cookies.get(COOKIE)
    return False


def uscita(request):
    if nessuno_entrato(request):
        return HTMLResponse("Accedi")
    return HTMLResponse("Esci")


def uscita_negata(request):
    if nessuno_entrato(request):
        return HTMLResponse("Vietato", status_code=403)
    return HTMLResponse("Esci")


def testo_per_ruolo(request):
    utente = utente_o_niente(request)
    if utente:
        azienda = utente.get("role") == "business"
        testo = "Per le aziende" if azienda else "Benvenuto"
    else:
        testo = "Entra"
    return testo


def ruolo_che_chiude(request):
    utente = utente_o_niente(request)
    azienda = utente.get("role") == "business"
    if azienda:
        return "Vietato"
    return "ok"


def e_azienda(request):
    try:
        return get_current_user(request)["role"] == "business"
    except HTTPException:
        return False


def avviso(request): return "Per le cantine" if e_azienda(request) else "Apri"
def solo_aziende(request): return si_o_no(e_azienda(request))
def si_o_no(azienda): return "ok" if azienda else "Vietato"


def pezzo_di_pagina(request):
    testo = "Apri"
    if request.url and e_azienda(request):
        testo = "Per le cantine"
    return testo


def esce_prima(request):
    if not e_azienda(request):
        return "Vietato"
    return "ok"


def obbligatoria(request): return utente_e_basta(request)
def nessun_controllo(request): return "ok"
'''


@pytest.fixture(scope="module")
def ruoli_di(matrice):
    progetto = matrice.Progetto({"finto_auth.auth_core": ("finto_auth/auth_core.py", "COOKIE = 'session_token'\ndef get_current_user(r): ...\ndef require_any_role(r, ruoli): ...\n"),
                                 "finto_auth.pagine": ("finto_auth/pagine.py", REGOLE)})
    funzioni = progetto.moduli["finto_auth.pagine"].funzioni
    return lambda nome: matrice.ruoli_dal_codice(progetto, funzioni[nome], "/app/" + nome)[0]


def test_ruoli_scritti_in_una_funzione(ruoli_di):
    assert ruoli_di("scheda") == ["cantina", "studio", "collaboratore", "admin"], "tutti i ruoli scritti, mai il visitatore"
    assert ruoli_di("da_database") is None and ruoli_di("con_filtro") is None, "un elenco non scritto nel codice resta da determinare"


def test_accesso_facoltativo_solo_se_nessuno_e_respinto(matrice, ruoli_di):
    assert ruoli_di("pagina_invito") == ruoli_di("invito") == ruoli_di("invito_dal_cookie") == list(matrice.RUOLI)
    # una domanda si' o no su chi e' entrato vale se sceglie solo un pezzo di pagina, come in /guide
    assert ruoli_di("avviso") == ruoli_di("pezzo_di_pagina") == list(matrice.RUOLI)
    assert ruoli_di("solo_aziende") is None and ruoli_di("esce_prima") is None
    # l'utente serve a calcolare un indirizzo, il ruolo a scegliere un testo, e il visitatore ha una pagina sua, come in /logout
    assert ruoli_di("pagina_del_sito") == ruoli_di("testo_per_ruolo") == ruoli_di("uscita") == list(matrice.RUOLI)
    for dubbio in ("area", "filtrata", "ruolo_che_chiude", "uscita_negata"):
        assert ruoli_di(dubbio) is None, dubbio
    for dubbio in ("legge_la_sessione", "respinge", "rimanda", "guarda_il_ruolo", "controlla_altrove", "obbligatoria", "nessun_controllo"):
        assert ruoli_di(dubbio) is None, dubbio


# --- nomi accessibili, testi di un ciclo, indirizzi tel e mailto, voci irraggiungibili ----------------------------
CHIOSCO = '''
from fastapi import APIRouter, Request

router = APIRouter()
SCHEDE = {"vino": ("Vino", "Cantina", "x"), "menu": ("Menù", "Trattoria", "y")}


def require_any_role(request, ruoli): ...


def euro(centesimi):
    if centesimi is None:
        return "Su richiesta"
    euro_ = centesimi / 100
    if euro_.is_integer():
        return f"{int(euro_)}€"
    return f"{euro_:.2f}€".replace(".", ",")


def paga(prodotto, etichetta="Compra", spento=False):
    testo = "Non in vendita" if spento else etichetta
    if prodotto["vero"]:
        testo = "Ordine con obbligo di pagare · " + euro(prodotto["prezzo"])
    nome = ""
    if not spento:
        dettagli = f"{testo} · {prodotto['nome']}"
        if prodotto["prezzo"]:
            dettagli += f" · Totale {prodotto['prezzo']}"
        nome = f' aria-label="{dettagli}"'
    return f'<form class="paga" method="post" action="/paga"><button class="btn"{nome}>{testo}</button></form>'


def compra_altro(altro):
    nome = altro()
    return f'<form class="altro" method="post" action="/paga"><button class="btn"{nome}>Prendi {altro}</button></form>'


@router.get("/chiosco/{quale}")
def chiosco(request: Request, quale: str):
    require_any_role(request, ("winery",))
    menu = "".join(
        f'<a href="/chiosco/{k}"' + (' aria-current="page"' if k == quale else "") + f">{v[0]}</a>" for k, v in SCHEDE.items())
    pulsante = "Esplora"
    if pulsante:
        pulsante = f'<a class="cta" href="/chiosco/altro">Vai · {pulsante}</a>'
    if quale:
        dove = indirizzo(quale, leggi())
        pulsante = f'<a class="cta" href="{dove}">{leggi()} ↗</a>'
    passi = {"vino": ("/chiosco/nuovo", "Crea il vino", "Nota"), "menu": ("/chiosco/altro", "Crea il menù", "Nota")}
    percorso, testo, nota = passi[quale]
    return (f'<main><nav>{menu}</nav><div class="copia">{pulsante}</div><a class="indietro" href="/chiosco/{quale}">← {SCHEDE[quale][0]}</a>'
            f'<p>{nota}</p><a class="passo" href="{percorso}">{testo} →</a>{paga(leggi())}{compra_altro(leggi)}</main>')


def indirizzo(tipo, valore):
    if tipo == "tel":
        return "tel:" + valore
    if tipo == "posta":
        return "mailto:" + valore
    return valore


@router.post("/paga")
def pagamento(request: Request):
    require_any_role(request, ("winery",))
'''
REGISTRO_CHIOSCO = "\n".join(f'INFO: "{r} HTTP/1.1" 200 OK' for r in ("GET /chiosco/vino", "GET /chiosco/menu", "GET /chiosco/nuovo", "POST /paga"))
IRRAGGIUNGIBILI = ("file\tfunzione\ttipo\ttesto\tmetodo\tdestinazione\tmotivo\ttest\n"
                   "finto_chiosco/pagine.py\tpaga\tpulsante di invio\tOrdine con obbligo di pagare · Su richiesta\tPOST\t/paga\tIl prezzo c'e' sempre\ttest_prezzi.py::test_prezzo\n"
                   "finto_chiosco/pagine.py\tpaga\tpulsante di invio\tNon in vendita\tPOST\t/paga\tMai spento\ttest_prezzi.py::test_che_non_esiste\n"
                   "finto_chiosco/pagine.py\tpaga\tpulsante di invio\tSparita\tPOST\t/paga\tNon c'e' piu'\ttest_prezzi.py::test_prezzo\n")


@pytest.fixture(scope="module")
def chiosco(matrice, tmp_path_factory):
    radice = tmp_path_factory.mktemp("chiosco")
    for cartella in ("finto_chiosco", "tests"):
        (radice / cartella).mkdir()
    (radice / "finto_chiosco/__init__.py").write_text("", encoding="utf-8")
    (radice / "finto_chiosco/pagine.py").write_text(CHIOSCO, encoding="utf-8")
    (radice / "tests/g5_voci_irraggiungibili.tsv").write_text(IRRAGGIUNGIBILI, encoding="utf-8")
    (radice / "tests/test_prezzi.py").write_text("def test_prezzo(): ...\n", encoding="utf-8")
    sys.path.insert(0, str(radice))
    try:
        from finto_chiosco.pagine import router

        app = FastAPI()
        app.include_router(router)
        yield matrice.costruisci(radice, matrice.Progetto.da_cartella(radice, "finto_chiosco"), matrice.rotte_app(app), sha="abc")
    finally:
        sys.path.remove(str(radice))


PAGA = ("main", "form.paga", "button.btn")


def _chiosco(matrice, dati, clic, posizione, **altro):
    voci = {e["id"]: e for e in dati["elementi"]}
    visto = {"schema": "http", "dominio": "", "sito": "", "query": [], "ancora": "", **altro}
    riga = {**_riga("prova_clic", clic[1], "fatto", pagina=clic[0]), "destinazione": "",
            "premuti": [{**visto, **dict(zip(("pagina", "pulsante", "destinazione"), clic)), "posizione": _posto(*posizione)}],
            "risposte": [{"richiesta": clic[2], "stato": 200, "verso": ""}]}
    esiti, scarti = matrice.abbina(dati, {"commit": SHA_PROVA, "controlli": [riga]}, matrice.Prove({"p": PROVE_BOTTEGA}),
                                   matrice.richieste_da_log(REGISTRO_CHIOSCO), GIRO, matrice.errori_da_log(REGISTRO_CHIOSCO))
    return [(voci[i]["testo"], voci[i]["destinazione"]) for i in esiti if voci[i]["tipo"] != "modulo"], [s["motivo"] for s in scarti]


@pytest.mark.parametrize("nome, testo", [
    ("Compra · Dieci QR · Totale 2900", "Compra"),
    ("Compra · Dieci QR", "Compra"),
    ("Ordine con obbligo di pagare · 29€ · Dieci QR · Totale 2900", "Ordine con obbligo di pagare · {centesimi / 100}€"),
    ("Ordine con obbligo di pagare · 29,50€ · Dieci QR · Totale 2950", None),  # anche "{...}€" senza decimali puo' essere questo
    ("Non in vendita", "Non in vendita"),
])
def test_il_pulsante_si_riconosce_dal_nome_accessibile(matrice, chiosco, nome, testo):
    voci, scarti = _chiosco(matrice, chiosco, ("/chiosco/vino", nome, "POST /paga"), PAGA)
    assert voci == ([(testo, "/paga")] if testo else []), scarti


def test_un_nome_accessibile_illeggibile_non_da_certezze(matrice, chiosco):
    (prendi,) = [e for e in chiosco["elementi"] if e["testo"].startswith("Prendi")]
    assert matrice.confronta_testo(prendi, "Prendi due · 29€ · Dieci QR") == matrice.POSSIBILE, "il resto puo' venire da un'altra etichetta"


@pytest.mark.parametrize("clic, posizione, altro, voce", [
    # ogni giro del ciclo ha il suo testo: "Menù" porta a /chiosco/menu e a nessun'altra
    (("/chiosco/vino", "Menù", "GET /chiosco/menu"), ("main", "nav", "a"), {}, ("{v[0]}", "/chiosco/menu")),
    (("/chiosco/vino", "Vino", "GET /chiosco/menu"), ("main", "nav", "a"), {}, None),
    (("/chiosco/vino", "← Vino", "GET /chiosco/vino"), ("main", "a.indietro"), {}, ("← {SCHEDE[quale][0]}", "/chiosco/{quale}")),
    (("/chiosco/vino", "← Altro", "GET /chiosco/vino"), ("main", "a.indietro"), {}, None),
    (("/chiosco/vino", "Crea il vino →", "GET /chiosco/nuovo"), ("main", "a.passo"), {}, ("{testo} →", "{percorso}")),
    (("/chiosco/vino", "Chiamaci ↗", "GET +390825000001"), ("main", "div.copia", "a.cta"), {"schema": "tel"}, ("{leggi()} ↗", "tel:{leggi()}")),
    (("/chiosco/vino", "Scrivici ↗", "GET info@example.org"), ("main", "div.copia", "a.cta"), {"schema": "mailto"}, ("{leggi()} ↗", "mailto:{leggi()}")),
    (("/chiosco/vino", "Scrivici ↗", "GET info@example.org"), ("main", "div.altrove", "a.cta"), {"schema": "mailto"}, None),
])
def test_testi_di_un_ciclo_e_indirizzi_scritti(matrice, chiosco, clic, posizione, altro, voce):
    voci, scarti = _chiosco(matrice, chiosco, clic, posizione, **altro)
    assert voci == ([voce] if voce else []), scarti


def test_le_voci_irraggiungibili_stanno_a_parte(matrice, chiosco):
    copia = json.loads(json.dumps(chiosco))
    in_uso = sum(e["in_uso"] == "si" for e in copia["elementi"])
    (voce,) = [e for e in copia["elementi"] if e["testo"].endswith("Su richiesta")]
    vuoto = {"voci": {}, "non_abbinati": {}}
    matrice.applica_esiti(copia, vuoto)
    matrice.applica_esiti(copia, vuoto)  # rifarlo non toglie altro
    esiti = copia["conteggi_esiti"]
    assert voce["in_uso"] == matrice.IRRAGGIUNGIBILE and voce["esito"] == matrice.ESITO
    assert "Il prezzo c'e' sempre (tests/test_prezzi.py::test_prezzo)" in voce["prova_non_uso"]
    assert esiti["elementi irraggiungibili, tolti da quelli in uso"] == 1 and esiti["elementi in uso"] == in_uso - 1 == copia["conteggi"]["elementi_in_uso"]
    # senza un test che la dimostra, o senza una voce sola, la riga non vale e si dice perche'
    avvisi = " ".join(copia["avvisi"])
    assert "test_che_non_esiste non esiste" in avvisi and "«Sparita»" in avvisi and "0 voci" in avvisi
    elenco, tabella = matrice.in_da_provare(copia).split("## Voci irraggiungibili, tolte dagli elementi in uso (1)")
    assert f"- {voce['id']} ·" in tabella and voce["id"] not in elenco
    assert "Elementi irraggiungibili, tolti da quelli in uso (1)" in matrice.in_markdown(copia)


def test_una_voce_premuta_non_e_irraggiungibile(matrice, chiosco):
    copia = json.loads(json.dumps(chiosco))
    (voce,) = [e for e in copia["elementi"] if e["testo"].endswith("Su richiesta")]
    copia["sha_codice"] = SHA_PROVA
    riga = {"esito": "provato", "sha": SHA_PROVA, "giro": GIRO, "controlli": []}
    matrice.applica_esiti(copia, {"voci": {voce["id"]: {"ruoli": {"cantina": {SHA_PROVA: riga}}}}, "non_abbinati": {}})
    assert voce["in_uso"] == "si" and copia["conteggi_esiti"]["elementi irraggiungibili, tolti da quelli in uso"] == 0
    assert any("premuta da una prova" in a for a in copia["avvisi"])


def test_un_rifiuto_non_prova_un_modulo_get_ne_un_acquisto(matrice):
    voce = {"tipo": "pulsante di invio", "metodo": "GET"}
    for atteso in ("senza la conferma obbligatoria non parte nulla", "lo studio viene portato alla richiesta di preventivo"):
        with pytest.raises(LookupError, match="rifiuto"):
            matrice._azione_riuscita({"esito": "riuscita", "ruolo": "visitatore", "elemento": "Compra", "atteso": atteso}, voce, None, ())


def _premuta_da(matrice, copia, **attesi):
    """La voce "Salva ora" dopo i controlli riusciti di questi ruoli, con il testo di cio' che ognuno ha verificato."""
    (salva,) = elementi(copia, "Salva ora")
    copia["sha_codice"] = SHA_PROVA
    ruoli = {r: {SHA_PROVA: {"esito": "provato", "sha": SHA_PROVA, "giro": GIRO, "controlli": [
        {"prova": "p", "vista": "desktop", "atteso": a, "esito": "riuscita", "pulsante": "Salva ora", "ottenuto": ""}]}} for r, a in attesi.items()}
    matrice.applica_esiti(copia, {"voci": {salva["id"]: {"ruoli": ruoli}}, "non_abbinati": {}})
    conteggi = [n for k, n in copia["conteggi_esiti"].items() if k.startswith(("provati sul", "provati per tutti", "ruoli previsti da", "di questi, premuti"))]
    return salva, conteggi


def test_un_ruolo_non_previsto_rende_inaffidabile_l_elenco(con_esiti, matrice):
    copia, _ = con_esiti
    salva, conteggi = _premuta_da(matrice, copia, cantina="salvato", studio="salvato")
    assert salva["ruoli_non_previsti"] == [] and conteggi == [1, 1, 0, 0]
    salva, conteggi = _premuta_da(matrice, copia, cantina="salvato", studio="salvato", admin="salvato")
    assert salva["ruoli_non_previsti"] == ["admin"] and conteggi == [1, 0, 1, 1], "resta provata, ma non per tutti i ruoli"
    for testo in (matrice.in_markdown(copia), matrice.in_da_provare(copia)):
        riga = testo.split("Ruoli previsti da rivedere (1)")[1].split("\n#")[0]
        assert salva["id"] in riga and "premuta con successo anche da: admin" in riga
    # premuta anche da un ruolo in piu', ma non ancora da tutti quelli previsti
    assert _premuta_da(matrice, copia, cantina="salvato", admin="salvato")[1] == [1, 0, 1, 0]


def test_un_rifiuto_a_un_ruolo_non_previsto_conferma_l_elenco(con_esiti, matrice):
    copia, _ = con_esiti
    salva, conteggi = _premuta_da(matrice, copia, cantina="salvato", studio="salvato", admin="accesso negato: non si salva nulla")
    assert salva["ruoli_non_previsti"] == [] and conteggi == [1, 1, 0, 0]
    # un link che apre un modulo vuoto si e' aperto davvero
    link = {**salva, "tipo": "link", "metodo": "GET"}
    link["esiti_per_ruolo"]["admin"]["controlli"][0]["atteso"] = "si apre il modulo vuoto"
    assert matrice.ruoli_non_previsti(link) == ["admin"]


# --- ruoli dalle regole di accesso vere -------------------------------------------------------------------------


@pytest.fixture(scope="module")
def vera(tmp_path_factory):
    """La matrice dell'app vera, senza esiti. In un processo a parte: lo script spegne i log e cambia le variabili d'ambiente."""
    uscita = tmp_path_factory.mktemp("vera") / "MATRICE"
    subprocess.run([sys.executable, str(SCRIPT), str(uscita)], check=True, capture_output=True, timeout=300)
    return json.loads(uscita.with_suffix(".json").read_text(encoding="utf-8"))


CON_ACCESSO = ["cantina", "studio", "collaboratore", "admin"]
TUTTI_DENTRO = [*CON_ACCESSO, "business"]


@pytest.mark.parametrize("metodo, percorso, ruoli", [
    ("GET", "/guide", ["visitatore", *TUTTI_DENTRO]),
    *(("GET", p, ["visitatore", *TUTTI_DENTRO]) for p in ("/", "/wine", "/link", "/logout", "/app/invite/resume")),
    ("GET", "/app/bulk/clone", CON_ACCESSO),
    ("GET", "/app/external/{qr_id}", CON_ACCESSO), ("GET", "/app/link/{qr_id}", TUTTI_DENTRO),
    ("GET", "/app/marketing/{slug}", TUTTI_DENTRO), ("GET", "/app/business-cards/{slug}/social", TUTTI_DENTRO),
    ("GET", "/app/quiz/{draft_id}/preview", TUTTI_DENTRO), ("GET", "/app/wine-formats", CON_ACCESSO),
    ("GET", "/app/wine/{wine_id}/stampa", CON_ACCESSO), ("GET", "/app/wine/{wine_id}/retro", CON_ACCESSO),
    # EDITOR.owner(...): la regola sta in un metodo di un oggetto creato da una funzione
    ("GET", "/app/warehouse/qr/{slug}", TUTTI_DENTRO), ("GET", "/app/events/{draft_id}/invites", TUTTI_DENTRO),
    # le pagine Wine rifiutano l'account azienda: vale per ogni pulsante che ci porta
    ("GET", "/app/dashboard", CON_ACCESSO), ("GET", "/app/new-wine-master", CON_ACCESSO), ("GET", "/app/wine/{wine_id}/export", CON_ACCESSO),
    ("GET", "/app/labels/printpack.pdf", CON_ACCESSO), ("GET", "/app/new-label", CON_ACCESSO),
    # qui un secondo controllo chiede un ruolo preciso: require_any_role da solo direbbe troppo
    ("POST", "/app/wine/{wine_id}/stampa/profilo", ["cantina"]), ("POST", "/app/wine/{wine_id}/export/send", ["cantina", "admin"]),
    ("GET", "/admin/payouts", ["admin"]),
])
def test_ruoli_delle_pagine_vere(vera, metodo, percorso, ruoli):
    assert rotta(vera, metodo, percorso)["ruoli"] == ruoli


class _Finto:
    """Connessione e cursore finti: danno le righe nell'ordine e ricordano i valori chiesti."""

    def __init__(self, *righe):
        self.righe, self.chiesti = list(righe), []

    def __enter__(self): return self
    def __exit__(self, *_): return False
    def cursor(self, **_): return self
    def fetchone(self): return self.righe.pop(0) if self.righe else None
    def fetchall(self): return self.righe.pop(0) if self.righe else []

    def execute(self, _sql, valori=()):
        self.chiesti.append(tuple(valori))
        return self


DENTRO_L_APP = ["winery", "studio", "collaborator", "business"]


@pytest.mark.parametrize("ruolo", DENTRO_L_APP)
def test_la_risorsa_propria_si_apre_con_ogni_ruolo(monkeypatch, ruolo):
    """Regole external, link, campaign, card e draft: conta di chi e' la risorsa, non il ruolo."""
    from fastapi import HTTPException

    from qrfacile_app import business_card_ui, external_qr_ui, marketing_ui
    from qrfacile_app.modules.warehouse.app_ui import DRAFTS
    from qrfacile_app.modules.link import app_ui

    for guardia in (external_qr_ui._owned_external, app_ui._owned):
        assert guardia(_Finto({"id": 5, "owner_user_id": 7, "payload": {}}), 5, {"id": 7, "role": ruolo})["id"] == 5
        with pytest.raises(HTTPException) as errore:
            guardia(_Finto({"id": 5, "owner_user_id": 8, "payload": {}}), 5, {"id": 7, "role": ruolo})
        assert errore.value.status_code == 403
    # queste ricevono solo il numero dell'utente: il ruolo non lo vedono nemmeno
    finto = _Finto({"slug": "a" * 24}, {"slug": "a" * 24}, {"id": 5})
    monkeypatch.setattr(marketing_ui, "pg", lambda: finto)
    monkeypatch.setattr(business_card_ui, "db", lambda: finto)
    monkeypatch.setattr(business_card_ui, "customers", lambda: True)
    assert marketing_ui.owned("a" * 24, 7) and business_card_ui.card_row("a" * 24, 7)
    assert DRAFTS.get(finto, 7, 5) == {"id": 5}
    assert all(7 in valori for valori in finto.chiesti) and len(finto.chiesti) == 3


@pytest.mark.parametrize("ruolo", ["studio", "collaborator"])
def test_studio_e_collaboratore_entrano_con_il_permesso_della_cantina(monkeypatch, ruolo):
    """Regole create, export, search e select: contano il collegamento e il permesso, uguali per studio e collaboratore."""
    from fastapi import HTTPException

    from qrfacile_app import auth_core, bulk_tools, export_qr_ui, gs1_ui, premium_ui

    monkeypatch.setattr(auth_core, "get_current_user", lambda _r: {"id": 7, "role": ruolo, "email_verified": 1})
    chiesti = []
    monkeypatch.setattr(auth_core, "_require_studio_permission", lambda **k: chiesti.append((k["winery_id"], k["need"])))
    monkeypatch.setattr(gs1_ui, "_enabled", lambda _r: None)
    utente = gs1_ui._access(None, 11)
    assert utente["role"] == "studio" and chiesti == [(11, "create")]

    lotto = {"wine_id": 71, "winery_id": 11, "owner_user_id": 1}
    monkeypatch.setattr(export_qr_ui, "pg", lambda: _Finto(lotto, {"can_view": True}))
    for permesso in (True, False):
        monkeypatch.setattr(export_qr_ui, "_studio_can_export_wine", lambda *_a, p=permesso: p)
        if permesso:
            assert export_qr_ui._require_export_access(None, 71)["id"] == 7
        else:
            with pytest.raises(HTTPException):
                export_qr_ui._require_export_access(None, 71)

    assert bulk_tools._allowed_wineries_macro(_Finto([{"winery_id": 11}]), utente) == [11]
    monkeypatch.setattr(premium_ui, "studio_allowed_wineries", lambda uid, need: [11] if (uid, need) == (7, "view") else [])
    assert premium_ui._allowed_winery_ids(utente) == [11]


def test_pulsanti_che_la_pagina_non_mostra_a_un_ruolo(monkeypatch, matrice, vera):
    """Ogni riga di TOLTE_A: la pagina vera non scrive quell'indirizzo per i ruoli tolti e lo scrive per gli altri."""
    import ast

    from fastapi import HTTPException, Request

    from qrfacile_app import guide_pages, gs1_ui, retro_ui

    richiesta = Request({"type": "http", "method": "GET", "path": "/", "headers": [], "query_string": b""})

    def mostrata(ruolo):
        def chi(_r):
            if ruolo == "visitatore":
                raise HTTPException(303)
            return {"id": 7, "role": ruolo, "email": "a@example.invalid"}

        utente = {"id": 7, "role": ruolo, "email": "a@example.invalid"}
        with monkeypatch.context() as m:
            m.setattr(guide_pages, "get_current_user", chi)
            m.setattr(guide_pages, "gs1_enabled", lambda _r: True)
            m.setattr(gs1_ui, "_print_lot", lambda *_a: (utente, {"winery_id": 11, "wine_name": "Vino", "lot": "L1", "vintage": ""}, "https://example.test/x", None))
            m.setattr(gs1_ui, "pg", lambda: _Finto([]))
            guida, retro = guide_pages.guide(richiesta).body.decode(), retro_ui.guide_preview(richiesta).body.decode()
            stampa = gs1_ui.print_setup(richiesta, 71).body.decode() if ruolo != "visitatore" else ""
        return 'href="/app/wine-formats"' in guida, 'href="/app/wine-formats"' in retro, "/stampa/profilo" in stampa

    assert mostrata("business")[:2] == (False, False)
    assert all(mostrata(r)[:2] == (True, True) for r in ("visitatore", "winery", "studio", "admin"))
    # require_any_role chiama "studio" anche il collaboratore
    assert mostrata("winery")[2] and not mostrata("studio")[2] and not mostrata("admin")[2]
    albero = ast.parse((SCRIPT.parents[1] / "qrfacile_app/export_qr_ui.py").read_text(encoding="utf-8-sig"))
    (pagina,) = [x for x in albero.body if isinstance(x, ast.FunctionDef) and x.name == "export_page"]
    (invio,) = [x for x in ast.walk(pagina) if isinstance(x, ast.If) and ast.unparse(x.test) == "role != 'studio'"]
    for testo in ("/export/send", "#invio-tipografia"):
        assert testo in ast.unparse(invio) and ast.unparse(pagina).count(testo) == ast.unparse(invio).count(testo)



def test_ogni_riga_di_tolte_a_riguarda_ancora_una_voce(matrice, vera):
    usate = set()
    for e in vera["elementi"]:
        chiave = next((k for k in matrice.chiavi_di_tolte_a(e["file"], e["destinazione"], e["testo"], e["funzione"]) if k in matrice.TOLTE_A), None)
        if chiave and e["ruoli"] != matrice.SCONOSCIUTO:
            usate.add(chiave)
            assert not set(e["ruoli"]) & set(matrice.TOLTE_A[chiave]) and e["ruoli"], e["id"]
    assert usate == set(matrice.TOLTE_A)


def test_ruoli_a_cui_la_pagina_non_mostra_un_pulsante(monkeypatch):
    """Le righe di TOLTE_A che dipendono da un permesso, da un filtro o dagli esempi pubblici."""
    import ast

    from fastapi import HTTPException

    from qrfacile_app import ai_bindings, ai_design, ai_studio, auth_core, ui_shell, wine_flow_ui

    # «Guarda» c'e' solo senza permesso di modifica: la cantina e l'admin lo hanno sempre
    monkeypatch.setattr(auth_core, "pg", lambda: _Finto())
    for ruolo in ("winery", "admin"):
        assert wine_flow_ui._can_edit(71, {"id": 7, "role": ruolo})

    def negato(*_a):
        raise HTTPException(403)

    monkeypatch.setattr(wine_flow_ui, "require_studio_wine_assignment", negato)
    assert not wine_flow_ui._can_edit(71, {"id": 7, "role": "studio"})

    def codice(nome):
        return ast.parse((SCRIPT.parents[1] / "qrfacile_app" / nome).read_text(encoding="utf-8-sig"))

    # per lo studio il filtro del cruscotto torna sempre "all": «Togli il filtro» non serve mai
    scelte = [x for x in ast.walk(codice("dashboard_ui.py")) if isinstance(x, ast.If) and ast.unparse(x.body[0]) == "work = 'all'"]
    assert [ast.unparse(x.test).split(" or ")[0] for x in scelte] == ["role == 'studio'"]
    # il vecchio pacchetto si scrive solo nell'area dello studio, dentro il riquadro che l'admin non ha
    assert "Vecchio pacchetto" not in "".join(ast.unparse(codice(n)) for n in ("billing_ui.py", "pricing_ui.py", "module_plan_ui.py"))
    riquadri = [x for x in ast.walk(codice("studio_area.py")) if isinstance(x, ast.If) and ast.unparse(x.test) == "role != 'admin'" and "old_pack_html" in ast.unparse(x)]
    assert len(riquadri) == 1

    # gli esempi AI pubblici: nessun pulsante della bozza, nessuna scelta, menu verso gli altri esempi
    monkeypatch.setattr(ai_studio, "enabled", lambda: True)
    monkeypatch.setattr(ai_studio, "demo_styles", lambda _k: list(ai_design.STYLES)[:3])
    for modulo in ai_studio.SAMPLES:
        html = ai_studio.demo(modulo).body.decode()
        menu = html.split('<nav aria-label="Moduli">')[1].split("</nav>")[0]
        assert 'class="cta"' not in html and "#choice" not in html and "/app/ai" not in menu and menu.count("/ai-demo/") == len(ai_studio.SAMPLES) - 1
        assert menu.count('<a href="/app/modules/wine/activate">Wine</a>') == 1 and "/ai-demo/wine" not in menu  # Wine porta ai vini
    # l'esportazione Wine parte dai soli vini di chi possiede la cantina
    assert "w.owner_user_id AS uid" in ai_bindings.targets("wine")
    # senza un ruolo page() usa la pagina pubblica: il menu laterale non lo vede il visitatore
    monkeypatch.setattr(ui_shell, "page_app", lambda **_k: "dentro")
    monkeypatch.setattr(ui_shell, "page_public", lambda **_k: "fuori")
    assert ui_shell.page("t", "s", "b") == "fuori" and ui_shell.page("t", "s", "b", role="winery") == "dentro"


@pytest.mark.parametrize("file, testo, ruoli", [
    ("landing_routes.py", "Accedi", ["visitatore"]), ("auth_routes.py public_page_response", "La tua area", TUTTI_DENTRO),
    ("landing_routes.py", "Prezzi", ["visitatore", *TUTTI_DENTRO]),
    ("auth_routes.py logout_page", "Accedi", ["visitatore"]), ("auth_routes.py logout_page", "Resta collegato", TUTTI_DENTRO),
    ("auth_routes.py logout_page", "Esci dall’account", TUTTI_DENTRO),
    ("auth_routes.py logout_page", "Home", ["visitatore", *TUTTI_DENTRO]),  # c'e' in entrambe le pagine
    ("email_verification_ui.py verify_email_page", "Accedi", ["visitatore"]), ("email_verification_ui.py", "Esci e accedi", TUTTI_DENTRO),
    ("email_verification_ui.py", "Vai alla tua area", TUTTI_DENTRO), ("invitations_ui.py _company_note", "Esci da questo account", ["business"]),
    ("invitations_ui.py _landing", "Esci da questo account", TUTTI_DENTRO),
    ("invitations_ui.py _landing", "Accetta invito", TUTTI_DENTRO), ("invitations_ui.py _landing", "Accedi per accettare", ["visitatore"]),
])
def test_chi_e_entrato_e_il_visitatore_vedono_pulsanti_diversi(vera, file, testo, ruoli):
    if testo == "Accetta invito":
        ruoli = CON_ACCESSO  # l'azienda al suo posto legge quale account serve
    voci = [e for e in vera["elementi"] if f"{e['file']} {e['funzione']} ".startswith(f"qrfacile_app/{file} ") and e["testo"] == testo and e["in_uso"] == "si"]
    assert voci and {r for e in voci for r in e["ruoli"]} == set(ruoli)


def test_le_pagine_del_sito_cambiano_accedi_per_chi_e_entrato(monkeypatch):
    """Cio' che la matrice legge nel codice, visto nelle pagine vere."""
    from fastapi import HTTPException, Request

    from qrfacile_app import auth_routes, landing_routes

    richiesta = Request({"type": "http", "method": "GET", "path": "/", "headers": [], "query_string": b""})
    accedi = re.compile(r"<a\b[^>]*href=[\"']/login[\"'][^>]*>\s*Accedi\s*</a>")
    utente = {"id": 7, "role": "studio", "email": "a@example.invalid", "email_verified": 1}
    for pagina in (landing_routes.home, landing_routes.link_home):
        for chi, dentro in ((utente, True), (None, False)):
            monkeypatch.setattr(auth_routes, "signed_in_user", lambda _r, u=chi: u)
            html = pagina(richiesta).body.decode()
            assert bool(accedi.search(html)) is not dentro and (">La tua area</a>" in html) is dentro

    def negato(_r):
        raise HTTPException(303)

    for chi, scritto, assente in ((negato, "Accedi", "Resta collegato"), (lambda _r: utente, "Resta collegato", ">Accedi<")):
        monkeypatch.setattr(auth_routes, "get_current_user", chi)
        html = auth_routes.logout_page(richiesta).body.decode()
        assert scritto in html and assente not in html


def test_l_area_di_chi_e_entrato(monkeypatch):
    """page_after_login senza una pagina chiesta: mai vuota, mai scelta da fuori. tests/g5_voci_irraggiungibili.tsv rimanda qui."""
    import ast

    from qrfacile_app import auth_routes
    from qrfacile_app.modules import switches
    from qrfacile_app.services import email_verification

    for acceso in (True, False):
        monkeypatch.setattr(switches, "is_enabled", lambda _k, a=acceso: a)
        for ruolo in ("winery", "studio", "collaborator", "admin", "business"):
            for modulo in (None, "", "wine", "link", "menu"):
                utente = {"id": 7, "role": ruolo, "last_module": modulo, "email_verification_required": 1}
                aperta = auth_routes.page_after_login({**utente, "email_verified": 1})
                assert aperta in {"/app/start", *auth_routes.MODULE_HOMES.values()} and (ruolo, aperta) != ("winery", "/app/start")
                assert auth_routes.page_after_login({**utente, "email_verified": 0}).startswith("/verify-email-required") is (ruolo != "admin")
    # nessuna delle due pagine passa una pagina chiesta, e la conferma salva l'email prima di mostrare il pulsante
    for nome, funzione, chiamata in (("auth_routes.py", "public_page_response", "page_after_login(user)"), ("email_verification_ui.py", "", "page_after_login(user)")):
        albero = ast.parse((SCRIPT.parents[1] / "qrfacile_app" / nome).read_text(encoding="utf-8-sig"))
        if funzione:
            (albero,) = [x for x in ast.walk(albero) if isinstance(x, ast.FunctionDef) and x.name == funzione]
        assert {ast.unparse(x) for x in ast.walk(albero) if isinstance(x, ast.Call) and getattr(x.func, "id", "") == "page_after_login"} == {chiamata}
    assert "UPDATE users SET email_verified=1" in Path(email_verification.__file__).read_text(encoding="utf-8")
    # dove la pagina di accesso mostra «Vai alla tua area», chi deve ancora verificare l'email e' gia' stato mandato alla verifica
    accesso = next(x for x in ast.walk(ast.parse(Path(auth_routes.__file__).read_text(encoding="utf-8-sig"))) if isinstance(x, ast.FunctionDef) and x.name == "login_get")
    mostrata = [x.lineno for x in ast.walk(accesso) if isinstance(x, ast.Call) and getattr(x.func, "id", "") == "_already_signed_in_page"]
    rinvii = [x.lineno for x in ast.walk(accesso) if isinstance(x, ast.If) and "area.startswith('/verify-email-required')" in ast.unparse(x.test) and isinstance(x.body[-1], ast.Return)]
    assert not mostrata or rinvii and rinvii[0] < mostrata[0]


# --- voci uguali per il browser: le distinguono solo la pagina di partenza e le risposte registrate --------------
OFFICINA = '''
import re

from fastapi import APIRouter, Request
from starlette.middleware.base import BaseHTTPMiddleware

router = APIRouter()
PAGINA_COSA = re.compile(r"^/app/cosa/(?P<n>\\d+)$")


def require_any_role(request, ruoli): ...


class Mini:
    label = "Mini-pagina"

    def bozza(self, titolo, *, numero: int): return self._scrivi(titolo, numero=numero)
    def public_response(self, titolo): return self._scrivi(titolo)

    def _scrivi(self, titolo, *, numero=None):
        if numero is None:
            piede = f\'<a href="/segnala/{titolo}">Segnala</a>\'
        else:
            piede = f\'<a href="/app/qr/{numero}">Torna</a>\'
        return piede

    def logo(self, titolo): ...


class Foto:
    label = "Galleria"

    def bozza(self, titolo, *, numero): return cornice(f"/app/qr/{numero}")
    def public_response(self, titolo): return f\'<a href="/segnala/{titolo}">Segnala</a>\'


TIPI = {"mini": Mini(), "foto": Foto()}


def cornice(ritorno):
    return f\'<a href="{ritorno}">Torna</a>\'


@router.get("/app/qr/{numero}")
def qr(request: Request, numero: int):
    require_any_role(request, ("winery",))
    return "".join(f\'<form method="post" action="/app/qr/{numero}/contenuto"><button>Usa {tipo.label} e salva</button></form>\' for tipo in TIPI.values())


@router.post("/app/qr/{numero}/contenuto")
def contenuto(request: Request, numero: int): require_any_role(request, ("winery",))


SCHEDE = (("a", "Ingredienti e allergeni"), ("b", "Valori nutrizionali"))


def indirizzi(n):
    base = f"/app/cosa/{n}"
    return {"a": f"{base}#primo", "b": f"{base}/report"}


@router.get("/app/schede/{n}")
def schede(request: Request, n: int, fatte: str = ""):
    require_any_role(request, ("winery",))
    vie = indirizzi(n)
    pulsanti = "".join(f\'<button type="button">{"✓" if k in fatte else i}{nome}</button>\' for i, (k, nome) in enumerate(SCHEDE, 1))
    return pulsanti + \'<div class="righe">\' + "".join(
        f\'<a href="{vie[r["passo"]]}"><b>{r["nome"]}</b>{" — " + r["perche"] if r["perche"] else ""}</a>\' for r in leggi(n)) + "</div>"


def domande(invio):
    pezzi = [f\'<form method="post" action="{invio}">\']
    pezzi.append("<button>Verifica</button></form>")
    return "".join(pezzi)


def prova_quiz(ritorno): return domande(f"{ritorno}/preview")


@router.get("/app/quiz/{n}/preview")
def quiz(request: Request, n: int):
    require_any_role(request, ("winery",))
    return f\'<div class="card">{prova_quiz(leggi(n))}</div>\'


@router.post("/app/quiz/{n}/preview")
def quiz_invio(request: Request, n: int): require_any_role(request, ("winery",))


@router.get("/q/{slug}")
def quiz_pubblico(slug: str): return f\'<div class="card">{domande("/q/" + slug)}</div>\'


@router.post("/q/{slug}")
def quiz_pubblico_invio(slug: str): ...


@router.get("/app/qr/{numero}/preview")
def anteprima(request: Request, numero: int):
    require_any_role(request, ("winery",))
    return TIPI["mini"].bozza("x", numero=numero)


@router.get("/app/qr/{numero}/preview/logo")
def logo(request: Request, numero: int):
    require_any_role(request, ("winery",))
    return TIPI["mini"].logo("x")


@router.get("/app/qr/{numero}/preview/foto")
def anteprima_foto(request: Request, numero: int):
    require_any_role(request, ("winery",))
    return TIPI["foto"].bozza("x", numero=numero)


@router.get("/app/scheda")
def scheda(request: Request):
    require_any_role(request, ("winery",))
    return cornice("/app/scheda")


@router.get("/d/{slug}")
def pubblica(slug: str, tipo: str = "mini"): return TIPI[tipo].public_response(slug)


@router.get("/segnala/{slug}")
def segnala(slug: str): ...


def pagina(corpo, ruolo=""):
    if not ruolo:
        return guscio_pubblico(corpo)
    return guscio_privato(corpo)


def guscio_pubblico(corpo): return f\'<a class="salto" href="#dentro">Salta</a>{corpo}\'
def guscio_privato(corpo): return f\'<a class="salto" href="#dentro">Salta</a><nav></nav>{corpo}\'


@router.get("/mia")
def mia(request: Request):
    u = require_any_role(request, ("winery",))
    ruolo = (u.get("role") or "").lower()
    return pagina("", ruolo=ruolo)


@router.get("/forse")
def forse(request: Request):
    require_any_role(request, ("winery",))
    return pagina("", ruolo=request.query_params.get("ruolo", ""))


@router.get("/app/cosa/{n}")
def cosa(request: Request, n: int): require_any_role(request, ("winery",))


@router.get("/app/cosa/{n}/report")
def report(request: Request, n: int): require_any_role(request, ("winery",))


@router.get("/api/cose/{n}")
def api_cosa(n: int): ...


class Riquadro(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        response = await call_next(request)
        trovata = PAGINA_COSA.match(request.url.path)
        if request.method != "GET" or not trovata:
            return response
        return riquadro(int(trovata.group("n")))


def riquadro(n):
    return f"""<script>
      fetch(\'/api/cose/{n}\',{{headers:{{}}}})
        .then(function(r){{if(!r.ok) throw new Error(\'HTTP \'+r.status);return r.json();}})
        .then(function(d){{ box.innerHTML=\'<b>Bene</b><a class="vai" href="/app/cosa/{n}/report">Dettaglio</a>\'; }})
        .catch(function(){{ box.innerHTML=\'<b>Riprova</b><a class="vai" href="/app/cosa/{n}/report">Dettaglio</a>\'; }});
    </script>"""
'''


@pytest.fixture(scope="module")
def officina(matrice, tmp_path_factory):
    radice = tmp_path_factory.mktemp("officina")
    (radice / "finta_officina").mkdir()
    (radice / "tests").mkdir()
    (radice / "finta_officina/__init__.py").write_text("", encoding="utf-8")
    (radice / "finta_officina/pagine.py").write_text(OFFICINA, encoding="utf-8")
    sys.path.insert(0, str(radice))
    try:
        from finta_officina.pagine import router

        app = FastAPI()
        app.include_router(router)
        progetto = matrice.Progetto.da_cartella(radice, "finta_officina")
        yield matrice.costruisci(radice, progetto, matrice.rotte_app(app), sha="abc")
    finally:
        sys.path.remove(str(radice))


REGISTRO_OFFICINA = "\n".join(f'INFO: "GET {r} HTTP/1.1" 200 OK' for r in (
    "/app/qr/7", "/app/qr/7/preview", "/app/qr/7/preview/foto", "/d/ABC", "/segnala/ABC", "/mia", "/forse", "/app/cosa/7", "/app/cosa/7/report", "/api/cose/7"))


def _officina(matrice, dati, pagina, pulsante, destinazione, risposte=(), dichiarata=""):
    clic = {"pagina": pagina, "pulsante": pulsante, "destinazione": destinazione}
    riga = {**_riga("prova_premi", pulsante, "arrivo", pagina=pagina), "destinazione": dichiarata, "premuti": [clic],
            "risposte": [{"richiesta": f"GET {via}", "stato": stato, "verso": ""} for via, stato in (*risposte, (destinazione.split(" ")[1], 200))]}
    esiti, scarti = matrice.abbina(dati, {"commit": SHA_PROVA, "controlli": [riga]}, matrice.Prove({"p": PROVE_VETRINA}),
                                   matrice.richieste_da_log(REGISTRO_OFFICINA), GIRO, matrice.errori_da_log(REGISTRO_OFFICINA))
    voci = {e["id"]: e for e in dati["elementi"]}
    return [voci[i] for i in esiti], [s["motivo"] for s in scarti]


def test_la_pagina_di_partenza_dice_quale_tipo_l_ha_scritta(matrice, officina):
    """TIPI["mini"].bozza non puo' essere quella di Foto, e senza numero non si scrive "Torna"."""
    (mini,), _ = _officina(matrice, officina, "/app/qr/…/preview", "Torna", "GET /app/qr/…")
    assert mini["funzione"] == "Mini._scrivi"
    # ".../preview/logo" risponde con un file: chi ha premuto era in ".../preview/foto"
    (foto,), _ = _officina(matrice, officina, "/app/qr/…/preview/…", "Torna", "GET /app/qr/…")
    assert foto["funzione"] == "cornice"
    # su /d/{slug} il tipo dipende dai dati: resta il dubbio
    voci, (motivo,) = _officina(matrice, officina, "/d/…", "Segnala", "GET /segnala/ABC")
    assert not voci and "ambiguo: 2 voci" in motivo


def test_il_ruolo_sempre_pieno_esclude_la_cornice_pubblica(matrice, officina):
    (salto,), _ = _officina(matrice, officina, "/mia", "Salta", "GET /mia")
    assert salto["funzione"] == "guscio_privato"
    voci, (motivo,) = _officina(matrice, officina, "/forse", "Salta", "GET /forse")
    assert not voci and "ambiguo: 2 voci" in motivo


COSA, API = "/app/cosa/…", "/api/cose/…"


@pytest.mark.parametrize("risposte, riuscita", [
    ([(API, 200)], True),
    ([(COSA, 200), (API, 200)], True),
    ([(COSA, 200)], False),  # aperta durante il controllo, e la richiesta non ha avuto risposta
    ([(COSA, 200), (API, 500)], False),
    ([(API, 200), (COSA, 200)], False),  # conta solo l'ultima apertura
    ([], None),  # aperta prima: la risposta puo' essere arrivata prima del controllo
    ([(API, 200), (API, 500)], None),
])
def test_le_risposte_dicono_quale_ramo_ha_scritto_il_link(matrice, officina, risposte, riuscita):
    rami = {e["id"]: e["_ramo"][1] for e in officina["elementi"] if e["testo"] == "Dettaglio"}
    assert sorted(rami.values()) == [False, True] and all(e["pagine"] == ["/app/cosa/{n}"] for e in officina["elementi"] if e["id"] in rami)
    voci, scarti = _officina(matrice, officina, COSA, "Dettaglio", "GET /app/cosa/…/report", risposte)
    assert [rami[v["id"]] for v in voci] == ([] if riuscita is None else [riuscita])
    assert riuscita is not None or "ambiguo: 2 voci" in scarti[0]


def _clic(pagina, pulsante, destinazione, posizione=(), ancora=""):
    nodi = [{"tag": t, "id": "", "classi": c} for t, c in posizione]
    return {"pagina": pagina, "pulsante": pulsante, "destinazione": destinazione, "schema": "http", "dominio": "", "sito": "", "query": [], "ancora": ancora, "posizione": nodi}


PROVE_OFFICINA = PROVE_VETRINA + '''
def aperta(page):
    expect(page).to_have_url("x")

def vuota(page):
    print(page)

def preme_ancora(page):
    page.get_by_role("link", name="Altro").click()
    expect(page).to_have_url("x")

def prova_con_aiuto(nav, page, pagina, nome, atteso):
    with nav.controllo(pagina, nome, atteso):
        page.get_by_role("link", name=nome).click()
        aperta(page)

def prova_con_aiuto_vuoto(nav, page, pagina, nome, atteso):
    with nav.controllo(pagina, nome, atteso):
        page.get_by_role("link", name=nome).click()
        vuota(page)
'''


def _con_clic(matrice, dati, clic, risposte, atteso="arrivo", prova="prova_premi"):
    riga = {**_riga(prova, clic[-1]["pulsante"], atteso, pagina=clic[-1]["pagina"]), "destinazione": "", "premuti": clic,
            "risposte": [dict(zip(("richiesta", "stato", "verso"), r)) for r in risposte]}
    registro = REGISTRO_OFFICINA + "".join(f'\nINFO: "{r} HTTP/1.1" 200 OK' for r in (
        "GET /app/schede/7", "GET /app/quiz/7/preview", "POST /app/quiz/7/preview", "POST /app/qr/7/contenuto"))
    esiti, scarti = matrice.abbina(dati, {"commit": SHA_PROVA, "controlli": [riga]}, matrice.Prove({"p": PROVE_OFFICINA}),
                                   matrice.richieste_da_log(registro), GIRO, matrice.errori_da_log(registro))
    voci = {e["id"]: e for e in dati["elementi"]}
    return sorted((voci[i]["tipo"], voci[i]["funzione"], voci[i]["testo"], voci[i]["destinazione"]) for i in esiti), [s["motivo"] for s in scarti]


SALVA_QR, SALVATO = "POST /app/qr/…/contenuto", ("POST /app/qr/…/contenuto", 303, "/app/qr/…?msg")
SEGNALA = _clic("/d/…", "Segnala", "GET /segnala/ABC")
VISTA = ("GET /segnala/ABC", 200, "")


def test_il_tipo_salvato_nello_stesso_controllo_distingue_la_pagina(matrice, officina):
    for nome, funzione in (("Mini-pagina", "Mini._scrivi"), ("Galleria", "Foto.public_response")):
        salva = _clic("/app/qr/…", f"Usa {nome} e salva", SALVA_QR)
        (voce,), _ = _con_clic(matrice, officina, [salva, SEGNALA], [SALVATO, VISTA], f"{nome}: si apre la segnalazione")
        assert voce[1] == funzione
    salva = _clic("/app/qr/…", "Usa Galleria e salva", SALVA_QR)
    for clic, risposte, atteso in (
            ([salva, SEGNALA], [SALVATO, VISTA], "si apre la segnalazione"),  # la prova non dice di quale tipo parla
            ([salva, SEGNALA], [SALVATO, VISTA], "Mini-pagina: si apre la segnalazione"),  # dice un altro tipo
            ([salva, SEGNALA], [VISTA], "Galleria: si apre la segnalazione"),  # il salvataggio non e' arrivato
            ([salva, SEGNALA], [(SALVA_QR, 303, "/app/qr/…?err"), VISTA], "Galleria: si apre la segnalazione"),
            ([salva, _clic("/app/qr/…", "Usa Mini-pagina e salva", SALVA_QR), SEGNALA], [SALVATO, SALVATO, VISTA], "Galleria: si apre la segnalazione"),
            ([SEGNALA], [VISTA], "Galleria: si apre la segnalazione")):
        voci, (motivo,) = _con_clic(matrice, officina, clic, risposte, atteso)
        assert not voci and "ambiguo: 2 voci" in motivo


def test_testi_numerati_da_un_elenco(matrice, officina):
    for testo, voce in (("1 Ingredienti e allergeni", "{i}{nome}"), ("2 Valori nutrizionali", "{i}{nome}"), ("✓ Valori nutrizionali", "✓{nome}")):
        assert _con_clic(matrice, officina, [_clic("/app/schede/…", testo, "")], [])[0] == [("pulsante", "schede", voce, None)]
    for testo in ("3 Valori nutrizionali", "✓ Altro", "Valori nutrizionali"):
        assert not _con_clic(matrice, officina, [_clic("/app/schede/…", testo, "")], [])[0]


def test_l_indirizzo_finale_e_il_trattino_distinguono_le_righe(matrice, officina):
    posto = (("div", ["righe"]), ("a", []))
    for testo, trattino in (("Energia", False), ("Energia — Verifica il valore", True)):
        (voce,), _ = _con_clic(matrice, officina, [_clic("/app/schede/…", testo, "GET /app/cosa/…/report", posto)], [("GET /app/cosa/…/report", 200, "")])
        assert (" — " in voce[2]) is trattino
    # un indirizzo che non e' fra quelli scritti in indirizzi(), o un'altra ancora, non vale
    for via, ancora in (("GET /app/quiz/…/preview", ""), ("GET /app/cosa/…", "altro")):
        assert not _con_clic(matrice, officina, [_clic("/app/schede/…", "Energia", via, posto, ancora)], [(via, 200, "")])[0]


def test_modulo_con_la_prima_parte_dell_indirizzo_ignota(matrice, officina):
    posto = (("div", ["card"]), ("form", []), ("button", []))
    voci, _ = _con_clic(matrice, officina, [_clic("/app/quiz/…/preview", "Verifica", "POST /app/quiz/…/preview", posto)], [("POST /app/quiz/…/preview", 200, "")])
    assert ("modulo", "domande", "", "{leggi(n)}/preview") in voci
    fuori = (("div", ["altro"]), ("form", ["cerca"]), ("button", []))
    voci, _ = _con_clic(matrice, officina, [_clic("/app/quiz/…/preview", "Verifica", "POST /app/quiz/…/preview", fuori)], [("POST /app/quiz/…/preview", 200, "")])
    assert not [v for v in voci if v[0] == "modulo"]


def test_l_effetto_puo_controllarlo_una_funzione_della_prova(matrice, officina):
    clic, risposte = [_clic("/mia", "Salta", "GET /mia", ancora="dentro")], [("GET /mia", 200, "")]
    assert _con_clic(matrice, officina, clic, risposte, prova="prova_con_aiuto")[0]
    voci, (motivo,) = _con_clic(matrice, officina, clic, risposte, prova="prova_con_aiuto_vuoto")
    assert not voci and "senza un controllo dell'effetto" in motivo


# --- condizioni sul ruolo, elenchi della testata, chiamate JavaScript, moduli spediti da uno script, pulsanti spenti ---------
CANCELLO = '''
from fastapi import APIRouter, Request

router = APIRouter()
CASE = {"vino": "/app/vini", "link": "/app/link"}


def require_any_role(request, ruoli): ...
def esc(x): return x
def logout_form(testo): return f\'<form method="post" action="/logout"><button>{testo}</button></form>\'
def top_actions(*voci): return "".join(f\'<a class="btn" href="{h}">{t}</a>\' for h, t in voci)
def puo_scrivere(riga, ruolo): return ruolo != "studio" or bool(riga.get("scrive"))


def scheda(riga, ruolo):
    if not puo_scrivere(riga, ruolo):
        return \'<a href="/app/vini">Guarda</a>\'
    return \'<a href="/app/vini">Scrivi</a>\'


def solo_cantina(riga):
    return \'<a href="/app/vini">Affida</a>\'


def ruolo_da_fuori(ruolo):
    return \'<a href="/app/vini">Incerto</a>\' if ruolo == "admin" else ""


@router.get("/app/vini")
def vini(request: Request, chi: str = ""):
    utente = require_any_role(request, ("winery", "studio", "admin"))
    ruolo = (utente.get("role") or "").lower().strip()
    crea = True
    if ruolo == "studio":
        crea = conta(utente) > 0
    altri = {"role": chi}
    def riga(r): return scheda(r, ruolo)
    pezzi = [riga(r) for r in leggi()] + [ruolo_da_fuori(chi)]
    if ruolo in ("winery", "admin"):
        pezzi.append(solo_cantina(1))
    if not crea:
        pezzi.append(\'<a href="/app/vini">Chiedi</a>\')
    if altri["role"] == "admin":
        pezzi.append(\'<a href="/app/vini">Di un altro</a>\')
    if ruolo == "collaborator":
        pezzi.append(\'<a href="/app/vini">Mai letto</a>\')
    nuovi = (("/app/nuovo", "Nuovo vino"),) if crea else ()
    alto = top_actions(("/app/vini", "Vini"), *nuovi, *([("/app/link", "Miei QR")] if ruolo == "admin" else []), *leggi())
    if ruolo == "admin":
        return alto
    pezzi.append(\'<a href="/app/vini">Non admin</a>\')
    return alto + f\'<div class="card"><a class="btn" href="/app/nuovo">Nuovo vino</a><a href="{CASE[chi]}">La tua area</a></div>\' + "".join(pezzi)


def get_current_user(request): ...


def chi_c_e(request):
    try:
        return get_current_user(request)
    except KeyError:
        return None


CAMBIA = '<script>fetch("/app/vini")</script><a href="/app/vini">Dalla costante</a>'
def saluto(nome): return '<a href="/app/vini">Dentro</a>' + CAMBIA
def invito(): return '<a href="/app/vini">Uscito</a>'
def modulo(): return '<a href="/app/vini">Fuori o altro</a>'


@router.get("/porta")
def porta(request: Request, creato: str = ""):
    utente = None if creato == "1" else chi_c_e(request)
    if utente:
        return saluto(utente)
    return modulo() + (invito() if chi_c_e(request) is None else "")


@router.get("/app/nuovo")
def nuovo(request: Request): require_any_role(request, ("winery", "studio", "admin"))


@router.get("/app/link")
def link(request: Request): require_any_role(request, ("winery", "studio", "admin"))
'''


DUE_PAGINE = '''
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse

router = APIRouter()


def require_any_role(request, ruoli): ...
def pagina_del_link(dietro=("/app/inviti", "Centro inviti")): return HTMLResponse(f"<div class='card'><a class='btn' href='{dietro[0]}'>{dietro[1]}</a></div>")
def pagina_del_problema(exc: HTTPException): return HTMLResponse("<div class='card'><a class='btn' href='/app/inviti'>Centro inviti</a></div>", status_code=exc.status_code)


@router.get("/app/inviti")
def inviti(request: Request):
    require_any_role(request, ("winery",))
    return "".join(f'<form method="post" action="/app/inviti/{n}/rimanda"><button>Reinvia</button></form>' for n in leggi())


@router.post("/app/inviti/{n}/rimanda")
def rimanda(request: Request, n: int):
    require_any_role(request, ("winery",))
    try:
        spedisci(n)
    except HTTPException as exc:
        return pagina_del_problema(exc)
    return pagina_del_link()
'''


@pytest.mark.parametrize("stato, funzione", [(200, "pagina_del_link"), (409, "pagina_del_problema"), (None, None)])
def test_la_pagina_dell_azione_riuscita_e_quella_dell_errore(matrice, tmp_path_factory, stato, funzione):
    """Stesso indirizzo, stesso pulsante: decide il codice con cui la pagina si e' aperta nello stesso controllo."""
    dati = _progetto_finto(matrice, tmp_path_factory, f"due_{stato}".lower(), DUE_PAGINE)
    via, posto = "/app/inviti/…/rimanda", (("div", ["card"]), ("a", ["btn"]))
    clic = [_clic("/app/inviti", "Reinvia", f"POST {via}", (("form", []), ("button", []))), _clic(via, "Centro inviti", "GET /app/inviti", posto)]
    riga = {**_riga("prova_premi", "Centro inviti", "arrivo", pagina=via), "destinazione": "", "premuti": clic if stato else clic[1:],
            "risposte": [{"richiesta": r, "stato": s, "verso": ""} for r, s in ((f"POST {via}", stato), ("GET /app/inviti", 200)) if s]}
    registro = 'INFO: "POST /app/inviti/7/rimanda HTTP/1.1" 200 OK\nINFO: "GET /app/inviti HTTP/1.1" 200 OK'
    esiti, _ = matrice.abbina(dati, {"commit": SHA_PROVA, "controlli": [riga]}, matrice.Prove({"p": PROVE_VETRINA}), matrice.richieste_da_log(registro), GIRO)
    voci = {e["id"]: e["funzione"] for e in dati["elementi"]}
    assert [voci[i] for i in esiti] == ([funzione] if funzione else []), "senza l'apertura registrata non si sceglie"


def _progetto_finto(matrice, tmp_path_factory, nome, testo):
    radice = tmp_path_factory.mktemp(nome)
    (radice / f"finto_{nome}").mkdir()
    (radice / "tests").mkdir()
    (radice / f"finto_{nome}/__init__.py").write_text("", encoding="utf-8")
    (radice / f"finto_{nome}/pagine.py").write_text(testo, encoding="utf-8")
    sys.path.insert(0, str(radice))
    try:
        modulo = __import__(f"finto_{nome}.pagine", fromlist=["router"])
        app = FastAPI()
        app.include_router(modulo.router)
        return matrice.costruisci(radice, matrice.Progetto.da_cartella(radice, f"finto_{nome}"), matrice.rotte_app(app), sha="abc")
    finally:
        sys.path.remove(str(radice))


@pytest.fixture(scope="module")
def cancello(matrice, tmp_path_factory):
    return _progetto_finto(matrice, tmp_path_factory, "cancello", CANCELLO)


@pytest.mark.parametrize("testo, ruoli", [
    ("Guarda", ["studio", "collaboratore"]),  # puo_scrivere() e' sempre vero per cantina e admin
    ("Scrivi", CON_ACCESSO),  # lo studio puo' avere il permesso
    ("Affida", ["cantina", "admin"]),  # la condizione sta in chi chiama la funzione
    ("Chiedi", ["studio", "collaboratore"]),  # crea resta True finche' il ruolo non e' studio
    ("Non admin", ["cantina", "studio", "collaboratore"]),  # l'admin e' uscito prima
    # nel dubbio non si toglie nessuno: ruolo arrivato dall'indirizzo, ruolo di un'altra persona, nome che require_any_role non da' mai
    ("Uscito", ["visitatore"]), ("Dentro", TUTTI_DENTRO), ("Fuori o altro", ["visitatore", *TUTTI_DENTRO]), ("Dalla costante", TUTTI_DENTRO),
    ("Incerto", CON_ACCESSO), ("Di un altro", ["cantina", "studio", "collaboratore"]), ("Mai letto", ["cantina", "studio", "collaboratore"]),
])
def test_le_condizioni_sul_ruolo_restringono_i_ruoli(cancello, testo, ruoli):
    if testo in ("Di un altro", "Mai letto"):  # scritti prima del return dell'admin
        ruoli = CON_ACCESSO
    (voce,) = elementi(cancello, testo)
    assert voce["ruoli"] == ruoli


def test_i_pulsanti_in_alto_scritti_in_un_elenco(cancello):
    voci = elementi(cancello, "Nuovo vino")
    assert len(voci) == 2 and not any(v["doppioni"] for v in voci), "quello in alto e quello nel riquadro si provano uno per uno"
    assert {v["destinazione"] for v in voci} == {"/app/nuovo"}
    (miei,) = elementi(cancello, "Miei QR")
    assert (miei["destinazione"], miei["ruoli"]) == ("/app/link", ["admin"])
    # un elenco che il codice non scrive resta segnalato, non indovinato
    assert [f["motivo"] for f in cancello["frammenti_non_letti"]] == ["top_actions con argomento non letterale"]


def test_l_area_scelta_da_un_dizionario_ha_tutti_gli_indirizzi(cancello):
    assert {e["destinazione"] for e in elementi(cancello, "La tua area")} == {"/app/vini", "/app/link"}


def test_le_voci_nuove_dell_app_vera(vera):
    in_uso = [e for e in vera["elementi"] if e["in_uso"] == "si"]
    alto = {(e["testo"], e["destinazione"]) for e in in_uso if (e["file"], e["riga"]) == ("qrfacile_app/dashboard_ui.py", next(
        e["riga"] for e in in_uso if e["file"].endswith("dashboard_ui.py") and e["testo"] == "Nuovo lotto" and e["id"].endswith("-3")))}
    assert alto == {("Nuova etichetta", "/app/new-wine-master"), ("Nuovo lotto", "/app/new-wine")}
    for file, testo in (("auth_routes.py", "La tua area"), ("email_verification_ui.py", "Vai alla tua area")):
        (link,) = [e for e in in_uso if e["file"].endswith(file) and (e["testo"], e["destinazione"]) == (testo, "/app/link")]
        assert link["ruoli"] == TUTTI_DENTRO


@pytest.mark.parametrize("file, testo, ruoli", [
    ("dashboard_ui.py", "Vai su Admin", ["admin"]), ("dashboard_ui.py", "Vai ad Area Studio", ["studio", "collaboratore"]),
    ("dashboard_ui.py", "Guarda i dati", ["studio", "collaboratore"]), ("dashboard_ui.py", "Completa i dati obbligatori", CON_ACCESSO),
    ("dashboard_ui.py", "Pubblica pagina ufficiale", ["cantina", "admin"]), ("label_acl_ui.py", "Centro inviti", ["cantina"]),
    ("label_hub_ui.py", "Studio o collaboratore", ["cantina", "admin"]), ("labels_search.py", "Cambia gestione", ["cantina", "admin"]),
    ("gs1_ui.py", "Assistenza", ["cantina"]), ("billing_ui.py", "Dati fattura", ["business"]), ("billing_ui.py", "Dashboard", CON_ACCESSO),
    ("premium_ui.py", "impostazioni della cantina", ["cantina"]),  # anche quando il modulo torna con un errore, da una funzione interna
    ("studio_area.py", "Salva suggerimento", ["studio", "collaboratore"]), ("wine_compliance_ui.py", "Invia richiesta all’assistenza", ["cantina"]),
])
def test_ruoli_dalle_condizioni_dell_app_vera(vera, file, testo, ruoli):
    voci = [e for e in vera["elementi"] if e["file"].endswith(f"/{file}") and e["testo"] == testo and e["in_uso"] == "si"]
    assert voci and all(e["ruoli"] == ruoli for e in voci)


def test_testi_di_chi_guarda_soltanto_e_di_chi_pubblica(monkeypatch):
    """Le righe di TOLTE_A sul permesso di modifica e di pubblicazione."""
    from qrfacile_app import labels_search, publish_routes, wine_flow_ui, wine_hub_ui, wine_images_ui

    assert wine_hub_ui._can_edit is wine_flow_ui._can_edit  # per cantina e admin e' sempre vero: lo prova il test qui sopra
    for ruolo in ("winery", "admin"):
        monkeypatch.setattr(wine_images_ui, "require_any_role", lambda *_a, r=ruolo, **_k: {"id": 7, "role": r})
        assert wine_images_ui._can_edit(None, 11, 71)
    assert publish_routes._can_publish({"id": 7, "role": "studio"}, {"owner_user_id": 7, "winery_id": 11}, None) is False
    # la spiegazione «Cantina non attiva» la leggono solo admin e studio
    assert labels_search._had_access(_Finto({"x": 1}), {"id": 7}, "winery", 11) is False
    assert labels_search._had_access(_Finto({"x": 1}), {"id": 7}, "studio", 11) and labels_search._had_access(_Finto({"x": 1}), {"id": 7}, "admin", 11)


def test_inviti_acquisti_e_cruscotto_per_ruolo(monkeypatch):
    """Le righe di TOLTE_A su inviti, QR Link 10, assistenza, area dell'azienda e grafica AI del vino."""
    import ast
    from datetime import datetime, timezone

    from fastapi import HTTPException, Request

    from qrfacile_app import ai_bindings, billing_ui, checkout_ui, invitations_ui, pricing_config, start_ui
    from qrfacile_app.services import invitations

    def richiesta(**intestazioni):
        return Request({"type": "http", "method": "GET", "path": "/", "scheme": "http", "query_string": b"", "server": ("x", 80), "session": {},
                        "headers": [(k.encode(), v.encode()) for k, v in intestazioni.items()]})

    invito = {"id": 5, "status": "pending", "invite_type": "studio", "invitee_email": "a@example.invalid", "inviter_email": "b@example.invalid",
              "permissions_json": {}, "expires_at": datetime(2030, 1, 1, tzinfo=timezone.utc)}
    for ruolo in ("winery", "studio", "collaborator", "admin", "business"):
        monkeypatch.setattr(invitations_ui, "_current_user_or_none", lambda _r, x=ruolo: {"id": 7, "role": x, "email": "a@example.invalid"})
        assert ("/app/invite/decide" in invitations_ui._landing(richiesta(), invito, None).body.decode()) is (ruolo != "business")
    # l'admin non puo' creare un invito, nemmeno dall'area studio: la pagina con il link non la riceve mai
    with pytest.raises(HTTPException) as errore:
        invitations._create(_Finto(), invite_type="winery", inviter={"id": 7, "role": "admin"}, recipient_email="a@example.invalid", winery_id=None,
                            wine_id=None, label_id=None, studio_id=None, permissions={"can_view": True})
    assert errore.value.status_code == 404

    # QR Link 10: mai in /pricing; in vendita reale l'admin, che non accetta le condizioni, legge l'avviso
    assert checkout_ui.LINK_PACK_KEY == "generic_10" and "generic_10" not in dict(pricing_config.list_qr_packs())
    prezzi = ast.parse((SCRIPT.parents[1] / "qrfacile_app/pricing_ui.py").read_text(encoding="utf-8-sig"))
    moduli = [x for x in ast.walk(prezzi) if isinstance(x, ast.Call) and getattr(x.func, "id", "") == "paypal_checkout_form"]
    assert [next(ast.unparse(k.value) for k in x.keywords if k.arg == "button_label") for x in moduli] == ["'Acquista'"]
    monkeypatch.setenv("PAYPAL_MODE", "live")
    monkeypatch.setattr(checkout_ui, "csrf_input", lambda _r: "")
    dentro = richiesta(cookie=f"{checkout_ui.COOKIE}=x")
    avviso = checkout_ui.paypal_checkout_form(dentro, pack="generic_10", refusal=checkout_ui.ADMIN_NO_LINK)
    aperto = checkout_ui.paypal_checkout_form(dentro, pack="generic_10")
    for testo in (">condizioni</a>", "informativa privacy</a>", "Ordine con obbligo di pagare"):
        assert testo in aperto and testo not in avviso
    assert 'action="/login"' not in aperto and 'action="/login"' in checkout_ui.paypal_checkout_form(richiesta(), pack="start")

    # l'azienda vede solo QR Link 10, che non si chiede mai all'assistenza
    fonte = ast.unparse(ast.parse(Path(billing_ui.__file__).read_text(encoding="utf-8-sig")))
    assert "role != 'business' or k == LINK_PACK_KEY" in fonte
    assert dict(pricing_config.list_billing_packs())["generic_10"].get("kind") not in ("qr_pack", "assisted_service")
    # e non puo' avere Wine come ultimo modulo: scegliere il cruscotto la riporta al Centro Moduli senza ricordarlo
    ricordati = []
    monkeypatch.setattr(start_ui, "require_csrf_or_same_origin", lambda _r: None)
    monkeypatch.setattr(start_ui, "remember_module", lambda uid, modulo: ricordati.append(modulo))
    for ruolo, verso in (("business", "/app/start"), ("winery", "/app/dashboard")):
        monkeypatch.setattr(start_ui, "require_any_role", lambda *_a, x=ruolo: {"id": 7, "role": x})
        assert start_ui.select_mode(richiesta(), "dashboard").headers["location"] == verso
    assert ricordati == ["wine"]
    # «Riprendi la grafica AI» del vino esce solo a chi possiede la cantina del vino
    assert "w.owner_user_id AS uid" in ai_bindings.targets("wine")
    assert "resume if listed(conn, 'wine', uid, slug) else ''" in ast.unparse(ast.parse((SCRIPT.parents[1] / "qrfacile_app/export_qr_ui.py").read_text(encoding="utf-8-sig")))


def test_nei_prezzi_ogni_ruolo_trova_il_suo_pulsante(monkeypatch, matrice, vera):
    """TOLTE_SOLO_CON: le righe valgono solo con la funzione che mette l'assistenza al posto di «Acquista»."""
    import ast

    from qrfacile_app import pricing_ui

    assert {(file, nome) for _, file, nome in matrice.TOLTE_SOLO_CON.values()} == {("qrfacile_app/pricing_ui.py", "_instead_of_buying")}
    voci = {k: [e for e in vera["elementi"] if e["file"] == k[0] and (e["destinazione"] or "").split("?")[0] == k[1] and e["testo"] == k[2] and e["in_uso"] == "si"]
            for k in matrice.TOLTE_SOLO_CON}
    invece = getattr(pricing_ui, "_instead_of_buying", None)
    if invece is None:
        assert [len(v) for v in voci.values()] == [1, 0, 0]
        assert set(TUTTI_DENTRO) <= set(next(iter(voci.values()))[0]["ruoli"]), "qui «Acquista» lo vedono ancora tutti"
        return
    for chiave, trovate in voci.items():
        assert trovate and not any(set(matrice.TOLTE_SOLO_CON[chiave][0]) & set(e["ruoli"]) for e in trovate), chiave
    for modalita in ("sandbox", "live"):
        monkeypatch.setenv("PAYPAL_MODE", modalita)
        monkeypatch.setattr(pricing_ui, "live_refusal", lambda *_a: "chiuso")
        for ruolo in ("studio", "collaborator", "admin"):
            assert ">Chiedi un preventivo all’assistenza</a>" in invece("start", ruolo)
        assert ">Chiedi all’assistenza</a>" in invece("start", "business")
        for ruolo in ("winery", ""):  # vendono in prova; in vendita reale chiusa rimandano all'assistenza
            assert (">Chiedi all’assistenza</a>" in invece("start", ruolo)) is (modalita == "live") and "preventivo" not in invece("start", ruolo)
    # del rifiuto del pagamento qui conta solo se c'e': il suo testo, con i collegamenti, non si mostra al visitatore
    albero = ast.parse(Path(pricing_ui.__file__).read_text(encoding="utf-8-sig"))
    prove = {id(y) for x in ast.walk(albero) if isinstance(x, ast.If) for y in ast.walk(x.test)}
    chiamate = [x for x in ast.walk(albero) if isinstance(x, ast.Call) and getattr(x.func, "id", "") == "live_refusal"]
    assert chiamate and all(id(x) in prove for x in chiamate)


def test_il_testo_da_sostituire_non_e_un_pulsante(matrice, tmp_path_factory):
    dati = _progetto_finto(matrice, tmp_path_factory, "cerca", '''
from fastapi import APIRouter

router = APIRouter()


@router.get("/")
def casa(): return base().replace("<a class='x' href='/'>Vecchio</a>", '<a class="x" href="/">Nuovo</a>')


def base(): return leggi()
''')
    assert [e["in_uso"] for e in elementi(dati, "Nuovo")] == ["si"]
    assert elementi(dati, "Vecchio")[0]["in_uso"].startswith("no: testo che la pagina cerca")


def test_due_costanti_con_lo_stesso_nome_sono_diverse(matrice):
    """L'importazione della costante di un modulo non dice nulla di quella che ha lo stesso nome in un altro."""
    uso = "def f(h): return h.replace(BOTTONE, 'x')\n"
    progetto = matrice.Progetto({"a": ("a.py", "BOTTONE = '<a href=\"/\">A</a>'\n" + uso), "b": ("b.py", "BOTTONE = '<a href=\"/\">B</a>'\n" + uso),
                                 "c": ("c.py", "from b import BOTTONE\n\ndef g(): return BOTTONE\n")})
    assert matrice.solo_cercata(progetto, ("a", "BOTTONE")) and not matrice.solo_cercata(progetto, ("b", "BOTTONE"))


PREZZI = '''
from fastapi import APIRouter, HTTPException, Request

router = APIRouter()
COOKIE = "sessione"


def get_current_user(request): ...
def chi_c_e(request):
    try:
        return get_current_user(request)
    except HTTPException:
        return None


def senza_sessione(request):
    """Risponde guardando solo il cookie."""
    return not request.cookies.get(COOKIE)


def modulo(request, prezzo):
    if senza_sessione(request):
        return f\'<form action="/entra"><button>Compra {prezzo}</button></form>\'
    return f\'<form method="post" action="/compra"><button>Compra {prezzo}</button></form>\'


def modulo_severo(request, prezzo):
    if senza_sessione(request):
        return f\'<a href="/entra">Entra {prezzo}</a>\'
    raise HTTPException(403)


def modulo_chiuso(request, prezzo):
    if senza_sessione(request):
        raise HTTPException(403)
    return f"<p>{prezzo}</p>"


def saluto(request): return "Ciao" if chi_c_e(request) else "Accedi"


@router.get("/app/prezzi")
def prezzi(request: Request): return saluto(request) + modulo(request, 3)


@router.get("/app/severi")
def severi(request: Request): return saluto(request) + modulo_severo(request, 3)


@router.get("/app/chiusi")
def chiusi(request: Request): return saluto(request) + modulo_chiuso(request, 3)
'''


@pytest.mark.parametrize("nome, sessione", [("lo_stesso", True), ("un_altro", False)])
def test_il_cookie_che_sceglie_un_testo_non_respinge_nessuno(matrice, tmp_path_factory, nome, sessione):
    """prezzi: due moduli, uno per chi ha il cookie e uno per chi non lo ha. Se uno dei due rami respinge, i ruoli restano da determinare."""
    testo = PREZZI if sessione else PREZZI.replace("not request.cookies.get(COOKIE)", "not request.cookies.get(COOKIE) or bloccato(request)")
    dati = _progetto_finto(matrice, tmp_path_factory, f"prezzi_{nome}", testo)
    tutti = ["visitatore", *TUTTI_DENTRO]
    assert rotta(dati, "GET", "/app/prezzi")["ruoli"] == (tutti if sessione else matrice.SCONOSCIUTO), "una risposta scritta in altro modo resta in dubbio"
    for percorso in ("/app/severi", "/app/chiusi"):
        assert rotta(dati, "GET", percorso)["ruoli"] == matrice.SCONOSCIUTO, percorso


def test_la_cantina_apre_il_nuovo_lotto_senza_scegliersi(vera):
    import ast

    albero = ast.parse((SCRIPT.parents[1] / "qrfacile_app/premium_ui.py").read_text(encoding="utf-8-sig"))
    (scelta,) = [x.value.right for x in ast.walk(albero) if isinstance(x, ast.Assign) and ast.unparse(x.targets[0]) == "lot_href"]
    assert ast.unparse(scelta.test) == "len(scope) == 1 and role != 'winery'" and ast.unparse(scelta.orelse) == "''"
    ruoli = {e["destinazione"]: e["ruoli"] for e in vera["elementi"] if e["testo"] == "Crea un lotto" and e["file"].endswith("premium_ui.py")}
    assert ruoli == {"/app/new-wine": CON_ACCESSO, "/app/new-wine?winery_id={scope[0]}": ["studio", "collaboratore", "admin"]}


def test_cio_che_all_admin_non_si_offre(monkeypatch):
    """Le righe di TOLTE_A su inviti, condizioni di Link, attivazione di Wine e biglietti condivisi."""
    import ast

    from fastapi import HTTPException

    from qrfacile_app import business_card_ui, checkout_ui, paypal_ui, winery_settings_ui
    from qrfacile_app.modules import account, switches
    from qrfacile_app.modules.link import app_ui

    def codice(nome):
        return ast.parse((SCRIPT.parents[1] / "qrfacile_app" / nome).read_text(encoding="utf-8-sig"))

    assert winery_settings_ui._load_invites(None, 11, "admin") == []
    (invito,) = [x for x in ast.walk(codice("winery_settings_ui.py")) if isinstance(x, ast.If) and ast.unparse(x.test) == "role == 'admin' and (not rows)"]
    assert ast.unparse(invito.body[0]).startswith("primary_cta = ") and "href" not in ast.unparse(invito.body[0])
    inviti = codice("invitations_ui.py")
    assert "manage = sent and str(user.get('role')) != 'admin'" in ast.unparse(inviti)
    usi = [x for x in ast.walk(inviti) if isinstance(x, ast.If) and any(isinstance(y, ast.Name) and y.id == "resend_form" for b in x.body for y in ast.walk(b))]
    assert {ast.unparse(x.test) for x in usi if "status" in ast.unparse(x.test)} == {"manage and status == 'expired'", "manage and status == 'pending'"}

    def rifiuta(*_a):
        raise HTTPException(403, "Accetta prima le condizioni di QRFacile Link")

    monkeypatch.setattr(paypal_ui, "_live_checkout_gate", rifiuta)
    monkeypatch.setattr(switches, "is_enabled", lambda _k: True)
    assert "/app/link" not in checkout_ui.live_refusal(None, "generic_10", 7, "admin")
    assert 'href="/app/link"' in checkout_ui.live_refusal(None, "generic_10", 7, "winery")
    assert app_ui._accepted(None, {"id": 7, "role": "admin"}) is True

    monkeypatch.setattr(account, "has_link_acceptance", lambda *_a: False)
    for ruolo in ("winery", "studio", "admin", "business"):
        assert account.user_modules(_Finto(), {"id": 7, "role": ruolo})["wine"] is (ruolo != "business")
    # una cantina nasce solo con il suo account o quando un'azienda attiva Wine, e in quel momento l'azienda diventa cantina
    dove = [f.name for f in sorted((SCRIPT.parents[1] / "qrfacile_app").rglob("*.py")) if "INSERT INTO wineries" in f.read_text(encoding="utf-8-sig")]
    assert dove == ["account.py", "winery_register_routes.py"]
    assert "UPDATE users SET role='winery' WHERE id=%s AND role='business'" in Path(account.__file__).read_text(encoding="utf-8")

    monkeypatch.setattr(business_card_ui, "customers", lambda: True)
    assert "admin" not in business_card_ui.colleague_roles() and "collaborator" in business_card_ui.colleague_roles()


def test_indirizzi_della_sola_pagina_riservata(monkeypatch, vera):
    """Le righe di TOLTE_A sulle funzioni che scrivono sia la pagina pubblica sia quella riservata."""
    import ast

    from fastapi import HTTPException, Request

    from qrfacile_app import retro_ui, ui_shell

    monkeypatch.setattr(ui_shell, "_studio_menu", lambda _e, saldi: (saldi, True, False))
    monkeypatch.setattr(ui_shell, "_cards_nav", lambda _r: ())
    for ruolo, casa in (("winery", "/app/start"), ("studio", "/app/start"), ("admin", "/app/start"), ("business", "/app/link")):
        barra = ui_shell._sidebar(ruolo, "a@example.invalid", {"wine": 1, "generic": 1})
        assert f'<a class="btn" href="{casa}">Menu</a>' in barra and f'<a href="{casa}" style=' in barra

    def nessuno(_r):
        raise HTTPException(303)

    monkeypatch.setattr(retro_ui, "is_business", lambda _r: False)
    guida = retro_ui.guide_preview(Request({"type": "http", "method": "GET", "path": "/", "headers": [], "query_string": b""})).body.decode()
    assert 'action="/guide/retroetichetta"' in guida and 'href="/app/dashboard"' not in guida and "Menu</a>" not in guida

    def chi_vede(percorso):
        return set(rotta(vera, "GET", percorso)["ruoli"])

    for percorso in ("/app/wine/{wine_id}/preview", "/preview/{slug}", "/app/wine/{wine_id}/retro", "/app/wine-formats"):
        assert chi_vede(percorso) == set(CON_ACCESSO), percorso
    assert chi_vede("/app/business-cards/{slug}/preview") == set(TUTTI_DENTRO)
    # l'anteprima riservata nasce solo da quelle due rotte
    albero = ast.parse((SCRIPT.parents[1] / "qrfacile_app/public.py").read_text(encoding="utf-8-sig"))
    con_anteprima = {f.name for f in albero.body if isinstance(f, ast.FunctionDef) for x in ast.walk(f)
                     if isinstance(x, ast.Call) and any(k.arg == "preview" and not (isinstance(k.value, ast.Constant) and k.value.value is False) for k in x.keywords)
                     and getattr(x.func, "id", "") == "_render_label_page"}
    assert con_anteprima == {"preview_label", "preview_wine"}
    # gli errori di /paypal con «Vai ai tuoi ordini» arrivano solo a chi e' entrato: al webhook si risponde in JSON
    assert [r["percorso"] for r in vera["rotte"] if r["percorso"].startswith("/paypal/") and "visitatore" in r["ruoli"]] == ["/paypal/webhook"]
    # l'editor dei moduli si apre solo con owner(), che chiede un ruolo
    editor = [r for r in vera["rotte"] if re.match(r"/app/(events|menu|quiz|warehouse)(/|$)", r["percorso"])]
    assert len(editor) > 20 and not [r["percorso"] for r in editor if "visitatore" in r["ruoli"]]


BANCO = '''
import re

from fastapi import APIRouter, Request
from starlette.middleware.base import BaseHTTPMiddleware

router = APIRouter()
PAGINA_COSA = re.compile(r"^/app/cosa/(?P<n>\\d+)$")


def require_any_role(request, ruoli): ...


@router.get("/app/cose")
def cose(request: Request):
    require_any_role(request, ("winery",))
    return "".join(f"""<article onclick="window.location=\'/app/cosa/{n}\'"><h2>{n}</h2></article><a class="vai" href="/app/cosa/{n}">Apri</a>""" for n in leggi())


@router.get("/app/cosa/{n}")
def cosa(request: Request, n: int):
    require_any_role(request, ("winery",))
    return f"""<div class="invio" id="invio"><form action="/app/cosa/{n}/spedisci" class="modulo" data-invio><button class="btn" type="submit">Spedisci</button></form></div>
      <form method="post" action="/app/cosa/{n}/compra"><button class="fermo" type="submit" disabled>Non in vendita</button></form>
      <script>document.querySelector("[data-invio]").addEventListener("submit", invia);</script>"""


@router.post("/app/cosa/{n}/spedisci")
def spedisci(request: Request, n: int): require_any_role(request, ("winery",))


@router.post("/app/cosa/{n}/compra")
def compra(request: Request, n: int): require_any_role(request, ("winery",))


@router.get("/api/cose/{n}")
def api_cosa(request: Request, n: int): require_any_role(request, ("winery",))


class Riquadro(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        response = await call_next(request)
        trovata = PAGINA_COSA.match(request.url.path)
        if request.method != "GET" or not trovata:
            return response
        return riquadro(int(trovata.group("n")))


def riquadro(n): return f"<script>fetch(\'/api/cose/{n}\').then(mostra)</script>"
'''
PROVE_BANCO = '''
CASA = "/app/cose"

def spedisce(p):
    return p.evaluate("e => fetch(e.form.action)")

def prova_scheda(nav, page):
    page.goto(CASA)
    expect(page.locator("h2")).to_have_count(1)
    with nav.controllo("/app/cose", "location", "si apre la cosa", "cantina", "/app/cosa/{n}"):
        page.locator("h2").click()
        expect(page).to_have_url("x")

def prova_scheda_dopo_altro(nav, page):
    page.goto(CASA)
    page.get_by_role("link", name="Altro").click()
    with nav.controllo("/app/cose", "location", "si apre la cosa", "cantina", "/app/cosa/{n}"):
        page.locator("h2").click()
        expect(page).to_have_url("x")

def prova_scheda_aperta_dalla_prova(nav, page):
    page.goto(CASA)
    with nav.controllo("/app/cose", "location", "si apre la cosa", "cantina", "/app/cosa/{n}"):
        page.locator("h2").click()
        page.goto("/app/cosa/7")
        expect(page).to_have_url("x")

def prova_scheda_senza_effetto(nav, page):
    page.goto(CASA)
    with nav.controllo("/app/cose", "location", "si apre la cosa", "cantina", "/app/cosa/{n}"):
        page.locator("h2").click()

def prova_rapporto(nav, page):
    with nav.controllo("/app/cose", "Apri", "la pagina chiede i dati", "cantina", "/api/cose/{n}"):
        page.get_by_role("link", name="Apri").click()
        expect(page.locator("#dati")).to_have_text("x")

def prova_rapporto_chiesto_dalla_prova(nav, page):
    with nav.controllo("/app/cose", "Apri", "la pagina chiede i dati", "cantina", "/api/cose/{n}"):
        page.get_by_role("link", name="Apri").click()
        page.request.get("/api/cose/7")
        expect(page.locator("#dati")).to_have_text("x")

def prova_invio(nav, page):
    with nav.controllo("/app/cosa/…", "Spedisci", "messaggio partito"):
        page.get_by_role("button", name="Spedisci").click()
        expect(page.locator("p")).to_have_text("x")

def prova_invio_della_prova(nav, page):
    with nav.controllo("/app/cosa/…", "Spedisci", "messaggio partito"):
        page.get_by_role("button", name="Spedisci").click()
        spedisce(page)
        expect(page.locator("p")).to_have_text("x")

def prova_spento(nav, page):
    with nav.controllo("/app/cosa/…", "Non in vendita", "spento e rifiutato") as riga:
        guarda(riga, page)
        spedisce(page)
        assert ordini() == 0
'''


@pytest.fixture(scope="module")
def banco(matrice, tmp_path_factory):
    dati = _progetto_finto(matrice, tmp_path_factory, "banco", BANCO)
    registro = "\n".join(f'INFO: "{r} HTTP/1.1" 200 OK' for r in ("GET /app/cose", "GET /app/cosa/7", "GET /api/cose/7", "POST /app/cosa/7/spedisci"))

    def abbina(prova, elemento, atteso, risposte, *, pagina="/app/cose", premuti=(), dichiarata="", ruolo="cantina", **altro):
        riga = {**_riga(prova, elemento, atteso, pagina=pagina, ruolo=ruolo), "destinazione": dichiarata, "premuti": list(premuti),
                "risposte": [{"richiesta": r, "stato": s, "verso": ""} for r, s in risposte], **altro}
        esiti, scarti = matrice.abbina(dati, {"commit": SHA_PROVA, "controlli": [riga]}, matrice.Prove({"p": PROVE_BANCO}),
                                       matrice.richieste_da_log(registro), GIRO, matrice.errori_da_log(registro))
        voci = {e["id"]: e for e in dati["elementi"]}
        return {(voci[i]["tipo"], voci[i]["testo"]): r["ruoli"][ruolo][SHA_PROVA]["esito"] for i, r in esiti.items()}, [s["motivo"] for s in scarti]
    return dati, abbina


COSE, UNA, DATI_COSA = "GET /app/cose", "GET /app/cosa/…", "GET /api/cose/…"
SCHEDA_JS, RAPPORTO_JS = ("chiamata JavaScript", "location"), ("chiamata JavaScript", "fetch")


def test_una_scheda_premuta_prova_la_navigazione_dello_script(banco):
    _, abbina = banco
    base = {"elemento": "location", "atteso": "si apre la cosa", "dichiarata": "/app/cosa/{n}"}
    assert abbina("prova_scheda", risposte=[(UNA, 200)], **base)[0] == {SCHEDA_JS: "provato"}
    assert abbina("prova_scheda_dopo_altro", risposte=[(COSE, 200), (UNA, 200)], **base)[0] == {SCHEDA_JS: "provato"}, "pagina aperta nel controllo"
    link = _clic("/app/cose", "Apri", UNA)
    for prova, risposte, altro in (
            ("prova_scheda", [], {}),  # il browser non ha registrato nulla
            ("prova_scheda", [(UNA, 404)], {}), ("prova_scheda", [(DATI_COSA, 200), (UNA, 200)], {}),
            ("prova_scheda", [(UNA, 200)], {"premuti": [link]}),  # c'e' andato il link
            ("prova_scheda", [(UNA, 200)], {"dichiarata": ""}),  # la prova non dice che guarda lo script
            ("prova_scheda", [(UNA, 200)], {"esito": "fallita"}), ("prova_scheda", [(UNA, 200)], {"ruolo": "admin"}),
            ("prova_scheda_dopo_altro", [(UNA, 200)], {}),  # da quale pagina?
            ("prova_scheda_aperta_dalla_prova", [(UNA, 200)], {}), ("prova_scheda_senza_effetto", [(UNA, 200)], {})):
        assert SCHEDA_JS not in abbina(prova, risposte=risposte, **{**base, **altro})[0], (prova, risposte, altro)


def test_la_richiesta_dello_script_conta_dopo_l_apertura_della_sua_pagina(banco):
    _, abbina = banco
    base = {"elemento": "Apri", "atteso": "la pagina chiede i dati", "dichiarata": "/api/cose/{n}", "premuti": [_clic("/app/cose", "Apri", UNA)]}
    esiti, _ = abbina("prova_rapporto", risposte=[(UNA, 200), (DATI_COSA, 200)], **base)
    assert esiti == {RAPPORTO_JS: "provato", ("link", "Apri"): "provato"}, "la stessa azione prova il link e la chiamata"
    for prova, risposte in (("prova_rapporto", [(DATI_COSA, 200)]), ("prova_rapporto", [(DATI_COSA, 200), (UNA, 200)]),
                            ("prova_rapporto", [(UNA, 200), (DATI_COSA, 500)]), ("prova_rapporto", [(UNA, 200)]),
                            ("prova_rapporto_chiesto_dalla_prova", [(UNA, 200), (DATI_COSA, 200)])):
        assert RAPPORTO_JS not in abbina(prova, risposte=risposte, **base)[0], (prova, risposte)


POSTO_INVIO = (("div", ["invio"]), ("form", ["modulo"]), ("button", ["btn"]))


def test_il_modulo_spedito_da_uno_script_e_quello_del_pulsante_premuto(banco):
    """Il modulo non ha method: conta solo se il browser ha registrato la richiesta che lo script manda al suo indirizzo."""
    _, abbina = banco
    def clic(posto=POSTO_INVIO):
        c = _clic("/app/cosa/…", "Spedisci", "GET /app/cosa/…/spedisci", posto)
        c["posizione"][0]["id"] = "invio"
        return c
    invio, modulo = "POST /app/cosa/…/spedisci", ("modulo", "")
    base = {"elemento": "Spedisci", "atteso": "messaggio partito", "pagina": "/app/cosa/…", "premuti": [clic()]}
    assert abbina("prova_invio", risposte=[(invio, 200)], **base)[0] == {modulo: "provato", ("pulsante di invio", "Spedisci"): "provato"}
    altrove = (("div", ["altro"]), ("form", ["cerca"]), ("button", ["btn"]))
    for prova, risposte, altro in (
            ("prova_invio", [], {}), ("prova_invio", [(invio, 409)], {}), ("prova_invio", [("GET /app/cosa/…/spedisci", 200)], {}),
            ("prova_invio", [(invio, 200), (invio, 200)], {}), ("prova_invio_della_prova", [(invio, 200)], {}),
            ("prova_invio", [(invio, 200)], {"premuti": [clic(altrove)]})):
        assert modulo not in abbina(prova, risposte=risposte, **{**base, **altro})[0], (prova, risposte, altro)


def test_un_pulsante_spento_si_conta_a_parte_e_mai_come_provato(banco, matrice):
    dati, abbina = banco
    compra, voce = "POST /app/cosa/…/compra", ("pulsante di invio", "Non in vendita")
    spento = {**_clic("/app/cosa/…", "Non in vendita", compra, (("form", []), ("button", ["fermo"]))), "disabilitato": True}
    base = {"elemento": "Non in vendita", "atteso": "spento e rifiutato", "pagina": "/app/cosa/…", "spento": spento}
    assert abbina("prova_spento", risposte=[(compra, 400)], **base)[0] == {voce: matrice.SPENTO}
    for risposte, altro in (([], {}), ([(compra, 200)], {}), ([(compra, 400), (compra, 303)], {}), ([(compra, 500)], {}),
                            ([(compra, 400)], {"spento": {**spento, "disabilitato": False}}), ([(compra, 400)], {"premuti": [spento]}),
                            ([(compra, 400)], {"esito": "fallita"}), ([(compra, 400)], {"ruolo": "admin"})):
        esiti, scarti = abbina("prova_spento", risposte=risposte, **{**base, **altro})
        assert not esiti and scarti, (risposte, altro)

    copia = json.loads(json.dumps(dati))
    (e,) = [x for x in copia["elementi"] if (x["tipo"], x["testo"]) == voce]
    record = {"esito": matrice.SPENTO, "sha": SHA_PROVA, "giro": GIRO, "controlli": []}
    archivio = {"voci": {e["id"]: {"pagina": "", "elemento": "", "destinazione": "", "ruoli": {"cantina": {SHA_PROVA: record}}}}, "non_abbinati": {}}
    copia["sha_codice"] = "b" * 40
    matrice.applica_esiti(copia, archivio, lambda sha: True)
    conteggi = copia["conteggi_esiti"]
    assert conteggi["provati su un altro SHA con gli stessi file dell'app"] == 0 and e["in_uso"] == "si"
    assert [n for k, n in conteggi.items() if k.startswith("spenti apposta")] == [1]
    testo = matrice.in_da_provare(copia)
    assert "## Voci spente apposta (1)" in testo and f"- {e['id']} · /app/cosa/{{n}} · «Non in vendita» · visto spento da: cantina" in testo
    assert f"| {e['id']} |" not in testo and f"| elementi in uso | {conteggi['elementi in uso']} |" in testo
    assert matrice.peggiore(matrice.SPENTO, "provato") == "provato" and matrice.peggiore(matrice.SPENTO, "fallito") == "fallito"
