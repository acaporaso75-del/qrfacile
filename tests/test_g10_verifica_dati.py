"""Verifica indipendente del giro 10: stessi dati letti dall'app di prima e da quella nuova, pagina per pagina."""
import html as entita
import json
import os
import random
import re
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

import psycopg
import pytest
from test_g4_accesso_vino_nuovo import mondo  # noqa: F401 - fixture condivisa
from test_g4_sola_vista import whole
from test_g9_verifica_dati import BUONO, CAMPI, CASI, DATI, scrivi

pytestmark = pytest.mark.integration
RADICE = Path(__file__).resolve().parents[1]
PRIMA = "9bc77e3"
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
        self.riga("PRONTO")

    def riga(self, inizio):
        for riga in self.p.stdout:
            if riga.startswith(inizio):
                return riga[len(inizio):]
        raise AssertionError("l'altra app si e' fermata")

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
        trovate.append(App(tmp_path))
        trovate.append(App(RADICE))
        yield trovate
    finally:
        for app in trovate:
            app.p.kill()
            app.p.communicate()  # chiude anche i canali


def a_caso(mondo, vino, r):  # noqa: F811
    """Valori nutrizionali qualsiasi, anche uno solo, sopra uno dei casi gia' noti."""
    caso = r.choice(CASI)
    scrivi(mondo, vino, caso)
    for campo in CAMPI.split(","):
        mondo.db.execute(f"ALTER TABLE wine_nutrition ALTER {campo} DROP NOT NULL")
    valori = [r.choice((None, 0, Decimal("0.00"), Decimal("312.5"), 75, Decimal("0.4"), 1, Decimal("-0.1"))) if r.random() < 0.5 else buono
              for buono in (Decimal("312.5"), 75, 0, 0, 2, 1, 0, 0)]
    mondo.db.execute("DELETE FROM wine_nutrition WHERE wine_id=%s", (vino["id"],))
    mondo.db.execute(f"INSERT INTO wine_nutrition(wine_id,{CAMPI}) VALUES (%s{',%s' * 8})", (vino["id"], *valori))
    return caso, valori


def test_visitatori_e_pubblicazione_come_prima(mondo, due_app):  # noqa: F811
    prima, dopo = due_app
    vino, chi, r = mondo.vino(mondo.mia), mondo.mia["titolare"], random.Random(1010)
    pagina, base = f"/e/{vino['slug']}", f"/app/wine/{vino['id']}"
    diversi, esiti, avvisi = [], set(), set()

    def stato(valore):
        mondo.db.execute("UPDATE qr_items SET status=%s WHERE id=%s", (valore, vino["qr"]))

    for n in range(len(CASI) + 60):
        caso = scrivi(mondo, vino, CASI[n]) and CASI[n] if n < len(CASI) else a_caso(mondo, vino, r)
        for valore in ("bozza", "attiva"):
            stato(valore)
            for lingua in ("", "?lang=en"):
                a, b = (app(None, pagina + lingua) for app in due_app)
                assert a[0] == 200, a[:2]
                avvisi.add("continuityNotice\"" in a[2])
                if a != b:
                    diversi.append((caso, valore, lingua))
        pubblicati = []
        for app in (prima, dopo):
            stato("bozza")
            risposta = app(chi, f"{base}/publish", "POST")
            pubblicati.append((risposta[:2], mondo.uno("SELECT status FROM qr_items WHERE id=%s", (vino["qr"],))))
        esiti.add(pubblicati[0][1])
        if pubblicati[0] != pubblicati[1]:
            diversi.append((caso, pubblicati))
    assert not diversi, diversi[:5]
    assert esiti == {"attiva", "bozza"} and avvisi == {True, False}


def piano(mondo, chi, vino):  # noqa: F811
    return mondo.apre(chi, f"/api/wines/{vino['id']}/compliance-advice").json()


def test_piano_e_report_con_valori_qualsiasi(mondo):  # noqa: F811
    vino, chi, r, diversi = mondo.vino(mondo.mia), mondo.mia["titolare"], random.Random(77), []
    for _ in range(80):
        caso = a_caso(mondo, vino, r)
        rapporto = mondo.apre(chi, f"/api/wines/{vino['id']}/compliance-report")
        assert rapporto.status_code == 200, caso
        mancano, fatto = rapporto.json()["mandatory_missing"], piano(mondo, chi, vino)
        cruscotto = re.search(r"Manca: ([^<]+)<", whole(mondo, chi, "/app/dashboard?view=full"))
        nomi = {"ingredients": DATI[0], "allergens": DATI[1], "nutrition": DATI[2], "recycle": DATI[3]}
        nel_piano = [nomi[a["field"].split(".")[0]] for a in fatto["actions"] if a["priority"] == "BLOCKING"]
        visti = nel_piano, cruscotto[1].split(", ") if cruscotto else [], fatto["publishable"]
        if visti != (mancano, [n.lower() for n in mancano], not mancano):
            diversi.append((caso, mancano, visti))
        codici = [c for a in fatto["actions"] for c in a["rule_id"].split(", ")]
        assert len(codici) == len(set(codici)) and all(re.fullmatch(r"QRF-[A-Z0-9-]+", c) for c in codici), codici
        # Stessi controlli del motore: nessun codice si perde nell'unire le righe.
        assert set(codici) == {x["rule_id"] for x in rapporto.json()["results"] if x["status"] != "PASS"}, caso
        assert fatto["total_actions"] == len(fatto["actions"]) == sum(fatto["priority_counts"].values())
    assert not diversi, diversi[:5]


def test_storico_e_confronto_con_righe_unite(mondo):  # noqa: F811
    vino, chi = mondo.vino(mondo.mia), mondo.mia["titolare"]
    indirizzo = f"/app/wine/{vino['id']}/compliance-replays"
    for caso in (("due", "scritto", "senza kcal", "vetro"), ("nessuno", "nessuno", "assente", "nessuno"), BUONO):
        scrivi(mondo, vino, caso)
        assert mondo.invia(chi, indirizzo).status_code == 303
    assert whole(mondo, chi, indirizzo)
    for riga in mondo.db.execute("SELECT replay_id::text AS r FROM wine_compliance_replays").fetchall():
        assert whole(mondo, chi, f"/app/compliance-replays/{riga['r']}")


# Che cosa dice l'anteprima quando la pubblicazione e' rifiutata: ingredienti di soli spazi, valori negativi, imballaggio senza codice.
def test_anteprima_dice_qualcosa_quando_la_pubblicazione_e_rifiutata(mondo, due_app, capsys):  # noqa: F811
    vino, chi, righe = mondo.vino(mondo.mia), mondo.mia["titolare"], []
    for caso in CASI[:27]:
        attesi = scrivi(mondo, vino, caso)
        liste = []
        for app in due_app:
            testo = entita.unescape(app(chi, f"/app/wine/{vino['id']}/preview")[2])
            trovato = re.search(r"Risultano ancora da completare:\s*<b>([^<]+)</b>", testo)
            liste.append(trovato[1].split(", ") if trovato else [])
        assert set(liste[0]) <= set(liste[1]), caso  # nessuna voce di prima sparisce
        if bool(liste[1]) != bool(attesi):
            righe.append((caso, attesi, liste[1], "uguale a prima" if liste[0] == liste[1] else liste[0]))
    with capsys.disabled():
        print("\nANTEPRIMA", *righe, sep="\n  ")
    assert all(riga[3] == "uguale a prima" for riga in righe), righe


@pytest.mark.parametrize("percorso", ["/app/dashboard?view=full", "/app/wine/{}/images", "/app/wine/{}/compliance-advisor"])
def test_letture_che_non_crescono_con_i_vini(mondo, monkeypatch, percorso):  # noqa: F811
    chi, conta, esegui = mondo.mia["titolare"], [], psycopg.Cursor.execute
    monkeypatch.setattr(psycopg.Cursor, "execute", lambda self, q, *a, **k: conta.append(str(q)) or esegui(self, q, *a, **k))

    def letture():
        whole(mondo, chi, percorso.format(primo["id"]))  # la prima apertura riempie le memorie
        conta.clear()
        whole(mondo, chi, percorso.format(primo["id"]))
        return len(conta)

    primo = mondo.vino(mondo.mia)
    scrivi(mondo, primo, ("nessuno", "nessuno", "assente", "nessuno"))
    uno = letture()
    for n in range(12):
        scrivi(mondo, mondo.vino(mondo.mia, f"Altro {n}"), ("nessuno", "nessuno", "assente", "nessuno"))
    assert 0 < letture() <= uno
