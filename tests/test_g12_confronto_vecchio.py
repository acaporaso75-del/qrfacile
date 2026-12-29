"""TEMPORANEO, si toglie nel prossimo invio. Stessi dati letti dall'app di partenza (219a0d9) e da quella di questo ramo: visitatori e pubblicazione identici.

Vale solo sul ramo che l'ha richiesta: più avanti altre modifiche volute cambieranno quelle pagine rispetto a 219a0d9.
"""
import json
import os
import random
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

import pytest
from test_g4_accesso_vino_nuovo import mondo  # noqa: F401 - fixture condivisa
from test_g9_verifica_dati import BUONO, CAMPI, CASI, scrivi

pytestmark = [pytest.mark.integration, pytest.mark.skipif(
    os.getenv("GITHUB_REF_NAME") != "autopilot/g12-prove", reason="confronto con 219a0d9, solo sul ramo autopilot/g11-dati")]
RADICE = Path(__file__).resolve().parents[1]
PRIMA = "219a0d9"
# Un altro processo, con il codice della cartella indicata: legge indirizzi e risponde con stato e pagina.
LETTORE = """
import json, sys
sys.path.insert(0, sys.argv[1])
from fastapi.testclient import TestClient
import qrfacile_app
from qrfacile_app import auth_core
from qrfacile_app.main import app
assert qrfacile_app.__file__.startswith(sys.argv[1]), qrfacile_app.__file__
chi, client = {}, TestClient(app, follow_redirects=False, raise_server_exceptions=False)
auth_core.get_current_user = lambda request: dict(chi) if chi else None
print("PRONTO", flush=True)
for riga in sys.stdin:
    persona, metodo, indirizzo = json.loads(riga)
    chi.clear(); chi.update(persona or {})
    r = client.get(indirizzo) if metodo == "GET" else client.post(indirizzo, headers={"origin": "http://testserver"})
    print("ESITO" + json.dumps([r.status_code, r.headers.get("location", ""), r.text]), flush=True)
"""


class App:
    def __init__(self, cartella):
        self.p = subprocess.Popen([sys.executable, "-c", LETTORE, str(cartella)], cwd=cartella, env={**os.environ, "PYTHONPATH": ""},
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8")

    def riga(self, inizio):
        for riga in self.p.stdout:
            if riga.startswith(inizio):
                return riga[len(inizio):]
        raise AssertionError("l'altra app si è fermata")

    def __call__(self, persona, indirizzo, metodo="GET"):
        self.p.stdin.write(json.dumps([persona, metodo, indirizzo]) + "\n")
        self.p.stdin.flush()
        return json.loads(self.riga("ESITO"))


@pytest.fixture
def due_app(mondo, tmp_path):  # noqa: F811
    archivio = subprocess.run(["git", "archive", PRIMA, "qrfacile_app", "static", "templates"], cwd=RADICE, capture_output=True, check=True).stdout
    subprocess.run(["tar", "x", "-C", str(tmp_path)], input=archivio, check=True)
    trovate = []
    try:
        for cartella in (tmp_path, RADICE):
            trovate.append(App(cartella))
        for app in trovate:
            app.riga("PRONTO")
        yield trovate
    finally:
        for app in trovate:
            app.p.kill()
            app.p.communicate()


def a_caso(mondo, vino, r):  # noqa: F811
    """Valori nutrizionali qualsiasi, anche uno solo, sopra uno dei casi già noti."""
    caso = r.choice(CASI)
    scrivi(mondo, vino, caso)
    for campo in CAMPI.split(","):
        mondo.db.execute(f"ALTER TABLE wine_nutrition ALTER {campo} DROP NOT NULL")
    valori = [r.choice((None, 0, Decimal("312.5"), 75, Decimal("0.4"), Decimal("-0.1"))) if r.random() < 0.5 else buono
              for buono in (Decimal("312.5"), 75, 0, 0, 2, 1, 0, 0)]
    mondo.db.execute("DELETE FROM wine_nutrition WHERE wine_id=%s", (vino["id"],))
    mondo.db.execute(f"INSERT INTO wine_nutrition(wine_id,{CAMPI}) VALUES (%s{',%s' * 8})", (vino["id"], *valori))
    return caso, valori


def test_visitatori_e_pubblicazione_come_prima(mondo, due_app):  # noqa: F811
    vino, chi, r = mondo.vino(mondo.mia), mondo.mia["titolare"], random.Random(1111)
    diversi, esiti, avvisi = [], set(), set()

    def stato(valore):
        mondo.db.execute("UPDATE qr_items SET status=%s WHERE id=%s", (valore, vino["qr"]))

    for caso in [*CASI, ("allergene", ""), ("allergene", None), *[None] * 60]:
        if caso and caso[0] == "allergene":
            scrivi(mondo, vino, BUONO)
            mondo.db.execute("UPDATE wine_allergens SET custom_text=%s WHERE wine_id=%s", (caso[1], vino["id"]))
        elif caso:
            scrivi(mondo, vino, caso)
        else:
            caso = a_caso(mondo, vino, r)
        for valore in ("bozza", "attiva"):
            stato(valore)
            for lingua in ("", "?lang=en"):
                a, b = (app(None, f"/e/{vino['slug']}{lingua}") for app in due_app)
                assert a[0] == 200, a[:2]
                avvisi.add('continuityNotice"' in a[2])
                if a != b:
                    diversi.append((caso, valore, lingua))
        pubblicati = []
        for app in due_app:
            stato("bozza")
            risposta = app(chi, f"/app/wine/{vino['id']}/publish", "POST")
            pubblicati.append((risposta, mondo.uno("SELECT status FROM qr_items WHERE id=%s", (vino["qr"],))))
        esiti.add(pubblicati[0][1])
        if pubblicati[0] != pubblicati[1]:
            diversi.append((caso, pubblicati))
    assert not diversi, diversi[:5]
    assert esiti == {"attiva", "bozza"} and avvisi == {True, False}


def test_le_verifiche_salvate_dall_app_di_prima_si_aprono(mondo, due_app):  # noqa: F811
    vino, chi = mondo.vino(mondo.mia), mondo.mia["titolare"]
    prima, dopo = due_app
    for caso in (BUONO, ("nessuno", "nessuno", "assente", "nessuno"), ("due", "scritto", "grassi negativi", "tappo senza codice")):
        scrivi(mondo, vino, caso)
        assert prima(chi, f"/app/wine/{vino['id']}/compliance-replays", "POST")[0] == 303
    # Le copie fissate in g12_verifiche_di_prima.json sono quelle che l'app di partenza salva davvero (a parte codice, ora e impronta).
    vere = [r["s"] for r in mondo.db.execute("SELECT snapshot_json AS s FROM wine_compliance_replays ORDER BY id").fetchall()]
    fissate = json.loads((RADICE / "tests/g12_verifiche_di_prima.json").read_text(encoding="utf-8"))
    for vera, fissata in zip(vere, fissate, strict=True):
        for copia in (vera, fissata):
            for chiave in ("replay_id", "created_at", "content_hash"):
                copia.pop(chiave, None)
        assert vera == fissata
    codici = [riga["r"] for riga in mondo.db.execute("SELECT replay_id::text AS r FROM wine_compliance_replays").fetchall()]
    assert len(codici) == 3
    for codice in codici:
        for indirizzo in (f"/api/compliance-replays/{codice}", f"/api/compliance-replays/{codice}/verify", f"/api/compliance-replays/{codice}/download"):
            a, b = prima(chi, indirizzo), dopo(chi, indirizzo)
            assert a[0] == 200 and a == b, indirizzo
        pagina = dopo(chi, f"/app/compliance-replays/{codice}")
        assert pagina[0] == 200 and "Integrità: <b>Integra</b>" in pagina[2]


def test_la_funzione_di_prima_e_la_stessa():
    import ast
    def parti(testo):
        return {getattr(n, "name", None) or n.targets[0].id: ast.dump(n) for n in ast.parse(testo).body if isinstance(n, (ast.FunctionDef, ast.Assign))}
    git = parti(subprocess.run(["git", "show", f"{PRIMA}:qrfacile_app/services/invitations.py"], cwd=RADICE, capture_output=True, check=True).stdout.decode())
    copia = parti((RADICE / "tests/g12_inviti_di_prima.py").read_text(encoding="utf-8"))
    assert len(copia) == 5 and all(git[nome] == testo for nome, testo in copia.items())
