"""Che cosa leggono i visitatori e come risponde «Pubblica»: esiti fissati qui, presi dall'app di partenza (219a0d9).

Prima questo file avviava anche l'app di partenza e confrontava le due risposte: funzionava solo su un ramo. Ora gira ovunque.
La pagina dei visitatori è controllata carattere per carattere: le parti che cambiano con i dati del vino sono scritte qui sotto,
tutto il resto (la cornice) ha un numero per ogni parte, in CORNICE. Se la grafica o i testi fissi cambiano apposta, la prova
stampa i numeri nuovi: si controlla la pagina e si aggiornano solo quelli. Le parti con i dati non devono cambiare.
"""
import json
import random
import zlib
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import pytest
from test_g4_accesso_vino_nuovo import mondo  # noqa: F401 - fixture condivisa
from test_g9_verifica_dati import (
    BUONO,
    CAMPI,
    CASI,
    NUTRIZIONE,
    scrivi,
)

from qrfacile_app import auth_core

pytestmark = pytest.mark.integration
SLUG = "PROVA0003"

# ---------------------------------------------------------------- la pagina dei visitatori

PARTI = ("testa e stile", "intestazione", "dati", "piede", "catalogo degli imballaggi")
CORNICE = {"it": (1197141762, 1906469633, 1317494068, 1452091581, 147633465),
           "en": (3369453030, 383300844, 1891301635, 210471949, 147633465)}
CODA_NON_PUBBLICATA = 2676388112  # il numero di ciò che segue in quella pagina
CATALOGO = "\n<style>\n.qrfPublicRecycleMeta{"  # aggiunto in fondo a ogni pagina /e/, anche a quella non pubblicata
NON_PUBBLICATA = (
    '<!doctype html><html lang="it"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
    '<title>Etichetta non ancora pubblicata</title><link rel="stylesheet" href="/static/app.css"></head><body>'
    '<main style="max-width:760px;margin:60px auto;padding:24px"><div class="card"><div class="h1">Etichetta non ancora pubblicata</div>'
    "<p>I dati sono in compilazione o devono ancora superare il controllo finale.</p>"
    f'<a class="btn btn-primary" href="/login?next=/preview/{SLUG}">Accedi per completare o vedere l’anteprima</a></div></main>')
AVVISO = """
        <section class="warningBox continuityNotice" role="note">
          <div class="warningIcon">i</div>
          <div>
            <div class="warningTitle">{}</div>
            <div class="warningText">{}</div>
          </div>
        </section>
        """
IMBALLO = """
            <div class="recycleItem recycleTone-{tono}">
              <div class="recycleTop">
                <div class="recycleNameWrap">
                    <span class="recycleIcon">{icona}</span>
                  <div>
                    <div class="recycleName">{nome}</div>
                    <div class="recycleHint">{sotto}</div>
                  </div>
                </div>
                {codice}
              </div>
              <div class="recycleProduct">{materiale}</div>
              {nota}
            </div>
            """
PAROLE = {
    "it": {"vuoto": "Nessun dato inserito", "attiva": "Pagina attiva", "manca": "In completamento", "solfiti": "Solfiti", "nessuno": "Nessun allergene",
           "bottle": "Bottiglia", "closure": "Tappo", "sotto": "Componente packaging", "avviso": (
               "Informazioni in aggiornamento", "Alcune informazioni di questa etichetta sono in aggiornamento da parte del produttore.")},
    "en": {"vuoto": "No data entered", "attiva": "Active page", "manca": "In completion", "solfiti": "Sulphites", "nessuno": "Nessun allergene",
           "bottle": "Bottle", "closure": "Closure", "sotto": "Packaging component", "avviso": (
               "Information being updated", "Some information on this label is being updated by the producer.")},
}
# Le stesse scelte di test_g9_verifica_dati, come le legge un visitatore.
LETTI_INGREDIENTI = {"nessuno": "", "senza nome": "", "soli spazi": "\t,   ", "nome tra vuoti": "Uva", "testo libero": "Uva",
                     "senza nome e testo": "Uva", "due": "Mosto, Uva"}
LETTI_ALLERGENI = {"nessuno": None, "dichiarati assenti": "nessuno", "solfiti nel lotto": "solfiti", "scritto": "solfiti"}
LETTI_IMBALLAGGI = {  # componente, codice, materiale, nota
    "nessuno": [], "solo riga vuota": [], "vetro": [("bottle", "GL 71", "Vetro verde", "")], "vetro e riga vuota": [("bottle", "GL 71", "Vetro verde", "")],
    "tappo senza codice": [("bottle", "GL 71", "Vetro verde", ""), ("closure", "", "Sughero", "")],
    "sola nota": [("bottle", "GL 71", "Vetro verde", ""), ("closure", "", "—", "da vedere")],
    "codice di altro materiale": [("bottle", "PAP 20", "Vetro verde", "")], "codice proprio": [("bottle", "XYZ 99", "Vetro verde", "")],
}
LETTI_VALORI = {None: "—", 0: "0", 1: "1", 2: "2", -1: "-1", 75: "75", -75: "-75", 312: "312", -312: "-312", 900: "900",
                Decimal("312.5"): "312,5", Decimal("0.4"): "0,4", Decimal("-0.1"): "-0,1"}
# Ogni parte con i dati, nell'ordine della pagina: ciò che la precede, ciò che la segue.
POSTI = [
    ('      <div class="statusBadge ', "\n      </div>\n    </div>\n  </header>"),
    ("        </section>\n        \n    \n    ", '\n  </section>\n\n  <main class="contentGrid">'),
    ('      <div class="textValue">\n        ', "\n      </div>\n      \n    </section>"),
    ('      <div class="chips">\n        ', "\n      </div>\n      \n    </section>"),
    ("          <b>", " kcal</b>"),
    ("          <b>", " g</small></b>"),
    ("          <b>", " g</small></b>"),
    ("          <b>", " g</b>"),
    ('      <div class="recycleGrid">\n        ', "\n      </div>\n    </section>\n  </main>"),
]


def numero(testo):
    return zlib.crc32(testo.encode())


def smonta(pagina):
    """Le parti con i dati e, per ogni parte della cornice, un numero che cambia se cambia anche un solo carattere."""
    dati, resto, da = [], [], 0
    for prima, dopo in POSTI:
        inizio = pagina.index(prima, da) + len(prima)
        fine = pagina.index(dopo, inizio)
        dati.append(pagina[inizio:fine])
        resto.append(pagina[da:inizio])
        da = fine
    cornice = "\0".join([*resto, pagina[da:]])
    tagli = [0, cornice.index("<body"), cornice.index("<main"), cornice.index("</main>"), cornice.index(CATALOGO), len(cornice)]
    return dati, tuple(numero(cornice[a:b]) for a, b in zip(tagli, tagli[1:]))


def attesi(lingua, ingredienti, allergeni, valori, imballi, mancano):
    p = PAROLE[lingua]
    vuoto = f"<span class='empty'>{p['vuoto']}</span>"
    kj, kcal, grassi, saturi, carbo, zuccheri, proteine, sale = (
        LETTI_VALORI[v] if lingua == "it" else LETTI_VALORI[v].replace(",", ".") for v in valori or [None] * 8)
    # «In completamento» solo se manca del tutto un dato: valori negativi e ingredienti di soli spazi danno soltanto l'avviso.
    # Un valore assente che non sia l'energia ferma la pubblicazione, ma i visitatori lo leggono solo come «—».
    completo = bool(ingredienti and allergeni and valori and None not in valori[:2] and imballi)
    avviso = not completo or any(v is not None and v < 0 for v in valori) or any(m != "Valori nutrizionali" for m in mancano)
    sat, zuc = ("Saturi", "Zuccheri") if lingua == "it" else ("Saturates", "Sugars")
    return [
        f'active">\n        {p["attiva"]}' if completo else f'warning">\n        {p["manca"]}',
        AVVISO.format(*p["avviso"]) if avviso else "",
        ingredienti or vuoto,
        f"<span class='chip strong'>{p[allergeni]}</span>" if allergeni else vuoto,
        f"{kj} kJ / {kcal}",
        f"{grassi} g<br><small>{sat} {saturi}",
        f"{carbo} g<br><small>{zuc} {zuccheri}",
        f"{proteine} g / {sale}",
        "".join(IMBALLO.format(tono={"bottle": "glass", "closure": "closure"}[quale], icona={"bottle": "🍾", "closure": "🟤"}[quale], nome=p[quale],
                               sotto=p["sotto"], codice=f"<span class='materialCode'>{codice}</span>" if codice else "", materiale=materiale,
                               nota=f"<div class='noteText'>{nota}</div>" if nota else "") for quale, codice, materiale, nota in imballi) or vuoto,
    ]


def a_caso(mondo, vino, r):  # noqa: F811
    """Valori nutrizionali qualsiasi, anche uno solo, sopra uno dei casi già noti."""
    caso = r.choice(CASI)
    mancano = scrivi(mondo, vino, caso)
    for campo in CAMPI.split(","):
        mondo.db.execute(f"ALTER TABLE wine_nutrition ALTER {campo} DROP NOT NULL")
    valori = [r.choice((None, 0, Decimal("312.5"), 75, Decimal("0.4"), Decimal("-0.1"))) if r.random() < 0.5 else buono
              for buono in (Decimal("312.5"), 75, 0, 0, 2, 1, 0, 0)]
    mondo.db.execute("DELETE FROM wine_nutrition WHERE wine_id=%s", (vino["id"],))
    mondo.db.execute(f"INSERT INTO wine_nutrition(wine_id,{CAMPI}) VALUES (%s{',%s' * 8})", (vino["id"], *valori))
    buoni = all(v is not None and v >= 0 for v in valori)
    return caso, valori, [m for m in mancano if m != "Valori nutrizionali"] + ([] if buoni else ["Valori nutrizionali"])


def test_visitatori_e_pubblicazione_come_prima(mondo):  # noqa: F811
    vino, chi, r = mondo.vino(mondo.mia), mondo.mia["titolare"], random.Random(1111)
    assert vino["slug"] == SLUG
    diversi, esiti, avvisi, cornici = [], set(), set(), {lingua: set() for lingua in CORNICE}

    def stato(valore):
        mondo.db.execute("UPDATE qr_items SET status=%s WHERE id=%s", (valore, vino["qr"]))

    def visitatore(coda):
        mondo.monkeypatch.setattr(auth_core, "get_current_user", lambda request: None)
        risposta = mondo.client.get(f"/e/{SLUG}{coda}")
        assert risposta.status_code == 200 and "location" not in risposta.headers
        return risposta.text

    for caso in [*CASI, ("allergene", ""), ("allergene", None), *[None] * 60]:
        # Un allergene senza testo si pubblica, ma i visitatori non ne leggono nessuno.
        senza_testo = bool(caso) and caso[0] == "allergene"
        if caso:
            scelte = BUONO if senza_testo else caso
            valori, mancano = NUTRIZIONE[scelte[2]][0], scrivi(mondo, vino, scelte)
        else:
            scelte, valori, mancano = a_caso(mondo, vino, r)
            caso = (*scelte, valori)
        if senza_testo:
            mondo.db.execute("UPDATE wine_allergens SET custom_text=%s WHERE wine_id=%s", (caso[1], vino["id"]))
        stato("bozza")
        for coda in ("", "?lang=en"):
            pagina, segno, catalogo = visitatore(coda).partition(CATALOGO)
            if pagina != NON_PUBBLICATA or numero(segno + catalogo) != CODA_NON_PUBBLICATA:
                diversi.append((caso, "bozza", coda, pagina))
        stato("attiva")
        for lingua, coda in (("it", ""), ("en", "?lang=en")):
            dati, cornice = smonta(visitatore(coda))
            cornici[lingua].add(cornice)
            avvisi.add(bool(dati[1]))
            giusti = attesi(lingua, LETTI_INGREDIENTI[scelte[0]], None if senza_testo else LETTI_ALLERGENI[scelte[1]], valori,
                            LETTI_IMBALLAGGI[scelte[3]], mancano)
            diversi += [(caso, lingua, letto, giusto) for letto, giusto in zip(dati, giusti, strict=True) if letto != giusto]
        stato("bozza")
        risposta = mondo.invia(chi, f"/app/wine/{vino['id']}/publish")
        verso, finale = ("review?err=dati_mancanti", "bozza") if mancano else ("complete?msg=Pubblicato", "attiva")
        esito = (risposta.status_code, risposta.headers.get("location"), risposta.text,
                 mondo.uno("SELECT status FROM qr_items WHERE id=%s", (vino["qr"],)))
        esiti.add(esito[-1])
        if esito != (303, f"/app/wine/{vino['id']}/{verso}", "", finale):
            diversi.append((caso, "Pubblica", esito, mancano))
    assert not diversi, (len(diversi), diversi[:5])
    assert esiti == {"attiva", "bozza"} and avvisi == {True, False}
    for lingua, trovate in cornici.items():
        assert trovate == {CORNICE[lingua]}, f"cambia una parte fissa della pagina ({lingua}), nell'ordine {PARTI}: {trovate}"


@pytest.mark.parametrize("posto", range(6))
def test_basta_un_carattere_diverso(posto):
    """Il controllo qui sopra vede ogni modifica, dentro e fuori dalle parti con i dati."""
    pagina = "<style></style><body>" + "".join(f"{prima}x{dopo}" for prima, dopo in POSTI) + "fine" + CATALOGO
    dati, cornice = smonta(pagina)
    assert dati == ["x"] * len(POSTI)
    punto = [1, pagina.index("<body") + 6, pagina.index("Grid\">") + 6, pagina.index("fine"), len(pagina), pagina.index("x")][posto]
    altri, altra = smonta(pagina[:punto] + "!" + pagina[punto:])
    diverse = [n for n, (a, b) in enumerate(zip(cornice, altra, strict=True)) if a != b]
    assert (diverse, altri != dati) == (([posto], False) if posto < 5 else ([], True))


# ---------------------------------------------------------------- le verifiche salvate dall'app di partenza

# Tre verifiche come le salvava 219a0d9 (dati completi, nessun dato, dati sbagliati), con la loro impronta di allora.
DI_PRIMA = Path(__file__).with_name("g12_verifiche_di_prima.json")
IMPRONTE = (
    "b42ed88f89dab36e343e835ecee22f2eb681a4a656373568e8fc63f967d806d4",  # pragma: allowlist secret
    "0e14b733d2c6e05db5ed1b765120408a67d79f4e0ed0ca643416172ae6299c1b",  # pragma: allowlist secret
    "d3ae341b1a336c9af31a54ec32588bfbfd2a3e65d1fe7fa1330802abe9f2e66d",  # pragma: allowlist secret
)
COLONNE = ("replay_id", "wine_id", "winery_id", "actor_user_id", "reason", "replay_schema_version", "engine_version", "catalog_version",
           "knowledge_version", "content_hash", "hash_algorithm", "score", "publishable", "created_at")


def test_le_verifiche_salvate_dall_app_di_prima_si_aprono(mondo):  # noqa: F811
    vino, chi = mondo.vino(mondo.mia), mondo.mia["titolare"]
    assert (vino["id"], mondo.mia["id"], chi["id"]) == (1, 1, 1), "le verifiche salvate parlano del primo vino della prima cantina"
    salvate = json.loads(DI_PRIMA.read_text(encoding="utf-8"))
    for copia, impronta, punti in zip(salvate, IMPRONTE, (100, 49, 71), strict=True):
        copia["content_hash"] = impronta
        assert (copia["report"]["score"], copia["report"]["publishable"]) == (punti, punti == 100)
        valori = {**copia, "score": punti, "publishable": punti == 100}
        mondo.db.execute(f"INSERT INTO wine_compliance_replays (snapshot_json,{','.join(COLONNE)}) VALUES (%s::jsonb{',%s' * len(COLONNE)})",
                         (json.dumps(copia), *(valori[c] for c in COLONNE)))
    stretto = {"ensure_ascii": False, "default": str, "separators": (",", ":")}
    for copia in salvate:
        codice = copia["replay_id"]
        riga = mondo.db.execute("SELECT * FROM wine_compliance_replays WHERE replay_id=%s", (codice,)).fetchone()
        assert riga["snapshot_json"] == copia and riga["created_at"] == datetime.fromisoformat(copia["created_at"])
        # Il database riordina le chiavi della copia: da lì si prende solo l'ordine, il contenuto è quello fissato.
        tutto = {**{c: riga[c] for c in COLONNE}, "snapshot": riga["snapshot_json"], "integrity_valid": True}
        controllo = {"replay_id": codice, "integrity_valid": True, "content_hash": copia["content_hash"], "hash_algorithm": "SHA-256"}
        for coda, atteso in (("", json.dumps(tutto, **stretto)), ("/verify", json.dumps(controllo, **stretto)),
                             ("/download", json.dumps(tutto, ensure_ascii=False, default=str, indent=2))):
            letta = mondo.apre(chi, f"/api/compliance-replays/{codice}{coda}")
            assert (letta.status_code, letta.headers.get("location"), letta.text) == (200, None, atteso), coda
        pagina = mondo.apre(chi, f"/app/compliance-replays/{codice}")
        assert pagina.status_code == 200 and "Integrità: <b>Integra</b>" in pagina.text
