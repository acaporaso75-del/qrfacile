"""La matrice dei pulsanti su un piccolo progetto inventato, senza database ne' rete."""

import importlib.util
import json
import re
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
