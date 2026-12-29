"""Verifica indipendente di anteprima e storico: parole, permessi, letture non riuscite, voci già salvate, confronto con prima."""
import json
import os
import re
import subprocess
import sys

import pytest
from test_g4_accesso_vino_nuovo import (  # noqa: F401 - mondo è una fixture condivisa
    mondo,
    senza_diritto,
)
from test_g4_sola_vista import helper, whole
from test_g9_verifica_dati import BUONO, CAMPI, CASI, scrivi
from test_g11_dati import ELENCO, SBAGLIATI, VUOTO, elenco, salvato
from test_g11_dati_confronto import PRIMA, RADICE

from qrfacile_app import publish_routes, secure_publish_ui
from qrfacile_app.public import LOCALES
from qrfacile_app.services import wine_compliance_replay as storico
from qrfacile_app.wine_compliance_engine_ui import _read_payload

pytestmark = pytest.mark.integration
VALORI = (312, 75, 0, 0, 2, 1, 0, 0)
PAROLE = {"it": ("energia kJ", "energia kcal", "grassi", "acidi grassi saturi", "carboidrati", "zuccheri", "proteine", "sale"),
          "en": ("energy kJ", "energy kcal", "fat", "saturates", "carbohydrates", "sugars", "protein", "salt")}
ALTRO = {"it": "valori nutrizionali da correggere", "en": "nutrition values to correct"}


def nutrizione(mondo, vino, valori):  # noqa: F811
    for campo in CAMPI.split(","):
        mondo.db.execute(f"ALTER TABLE wine_nutrition ALTER {campo} DROP NOT NULL")
    mondo.db.execute("DELETE FROM wine_nutrition WHERE wine_id=%s", (vino["id"],))
    mondo.db.execute(f"INSERT INTO wine_nutrition(wine_id,{CAMPI}) VALUES (%s{',%s' * 8})", (vino["id"], *valori))


def test_ogni_valore_mancante_o_negativo_ha_la_sua_parola(mondo):  # noqa: F811
    vino, chi, diversi = mondo.vino(mondo.mia), mondo.mia["titolare"], []
    scrivi(mondo, vino, BUONO)
    for n in range(8):
        altro = (n + 3) % 8
        for cambi, attese in (({n: None}, lambda li: [LOCALES[li][f"missing_{CAMPI.split(',')[n]}"]]),  # noqa: B023
                              ({n: -1}, lambda li: [ALTRO[li]]),
                              ({n: None, altro: None}, lambda li: [LOCALES[li][f"missing_{CAMPI.split(',')[i]}"] for i in sorted((n, altro))])):  # noqa: B023
            nutrizione(mondo, vino, [cambi.get(i, v) for i, v in enumerate(VALORI)])
            for lingua in ELENCO:
                voci = elenco(whole(mondo, chi, f"/app/wine/{vino['id']}/preview?lang={lingua}"), lingua)
                if voci != attese(lingua):
                    diversi.append((cambi, lingua, voci, attese(lingua)))
    assert not diversi, diversi


def test_ogni_parola_dell_anteprima_e_nella_sua_lingua(mondo):  # noqa: F811
    vino, chi = mondo.vino(mondo.mia), mondo.mia["titolare"]
    for caso in [VUOTO, *CASI]:
        scrivi(mondo, vino, caso)
        for lingua in ELENCO:
            ammesse = {v for k, v in LOCALES[lingua].items() if k.startswith(("missing_", "wrong_"))}
            voci = elenco(whole(mondo, chi, f"/app/wine/{vino['id']}/preview?lang={lingua}"), lingua)
            assert set(voci) <= ammesse, (caso, lingua, voci)


TESTI = (*ELENCO.values(), "da correggere", "to correct", LOCALES["it"]["mandatory_data_incomplete"], LOCALES["en"]["mandatory_data_incomplete"])


def test_chi_non_puo_aprire_l_anteprima_non_legge_l_elenco(mondo):  # noqa: F811
    vino = mondo.vino(mondo.mia)
    scrivi(mondo, vino, SBAGLIATI["grassi negativi"][0])
    estranei = [mondo.altra["titolare"], *(senza_diritto(mondo, caso, ruolo) for ruolo in ("studio", "collaborator")
                                            for caso in ("altra-cantina", "revocato", "vista-tolta", "mai-collegato"))]
    for indirizzo in (f"/app/wine/{vino['id']}/preview", f"/preview/{vino['slug']}"):
        for persona in estranei:
            risposta = mondo.apre(persona, indirizzo)
            assert risposta.status_code == 403 and not any(t in risposta.text for t in TESTI), (persona["role"], indirizzo)
    mondo.monkeypatch.undo()
    mondo.monkeypatch.setenv("DATABASE_URL", os.environ["QRFACILE_TEST_DATABASE_URL"])
    mondo.monkeypatch.setenv("CSRF_SECRET", "x" * 40)
    for indirizzo in (f"/app/wine/{vino['id']}/preview", f"/preview/{vino['slug']}"):
        risposta = mondo.client.get(indirizzo)
        assert risposta.status_code in (302, 303, 307, 401, 403) and not any(t in risposta.text for t in TESTI), indirizzo
    for lingua in ("it", "en"):
        for aggiunta in ("", "&preview=1", "&preview=true"):
            for stato in ("bozza", "attiva"):
                mondo.db.execute("UPDATE qr_items SET status=%s WHERE id=%s", (stato, vino["qr"]))
                risposta = mondo.client.get(f"/e/{vino['slug']}?lang={lingua}{aggiunta}")
                assert risposta.status_code == 200 and not any(t in risposta.text for t in TESTI)


@pytest.mark.parametrize("ruolo", ["studio", "collaborator"])
@pytest.mark.parametrize("crea", [True, False])
def test_studio_e_collaboratore_leggono_lo_stesso_della_cantina(mondo, ruolo, crea):  # noqa: F811
    vino = mondo.vino(mondo.mia)
    scrivi(mondo, vino, SBAGLIATI["codice errato"][0])
    persona = helper(mondo, ruolo, False, crea, vino)
    pagina = f"/app/wine/{vino['id']}/preview"
    assert elenco(whole(mondo, persona, pagina)) == elenco(whole(mondo, mondo.mia["titolare"], pagina)) == ["riciclabilità da correggere"]
    piano = mondo.apre(persona, f"/api/wines/{vino['id']}/compliance-advice").json()
    assert mondo.invia(persona, f"/app/wine/{vino['id']}/compliance-replays").status_code == 303
    assert salvato(mondo, vino)[1]["advisor"] == piano


@pytest.mark.parametrize("istruzione", ["SELECT 1/0", "SELECT * FROM tabella_che_non_esiste"])
def test_un_errore_del_database_nel_controllo_non_ferma_storico_e_pubblicazione(mondo, monkeypatch, istruzione):  # noqa: F811
    """L'errore è di PostgreSQL, sulla stessa connessione del controllo: la sua transazione resta interrotta."""
    vino, chi, chiamate = mondo.vino(mondo.mia), mondo.mia["titolare"], []
    scrivi(mondo, vino, BUONO)
    veri = storico.build_compliance_advice({**storico.run_explainable_wine_compliance(_read_payload(vino["id"])), "publication_missing": None})

    def rotto(cur, wine_id):
        chiamate.append(wine_id)
        cur.execute(istruzione)

    monkeypatch.setattr(publish_routes, "_publication_missing_fields", rotto)
    assert secure_publish_ui._publication_missing_fields is not rotto  # la regola della pubblicazione resta quella vera
    assert mondo.invia(chi, f"/app/wine/{vino['id']}/compliance-replays").status_code == 303
    assert mondo.invia(chi, f"/api/wines/{vino['id']}/compliance-replays").status_code == 201
    assert "/complete?msg=Pubblicato" in mondo.invia(chi, f"/app/wine/{vino['id']}/publish").headers["location"]
    assert len(chiamate) == 3
    assert mondo.uno("SELECT status FROM qr_items WHERE id=%s", (vino["qr"],)) == "attiva"
    righe = mondo.db.execute("SELECT reason, snapshot_json FROM wine_compliance_replays WHERE wine_id=%s ORDER BY id", (vino["id"],)).fetchall()
    assert [r["reason"] for r in righe] == ["manual", "manual", "publication"]
    assert all(storico.verify_replay_snapshot(r["snapshot_json"]) for r in righe)
    assert all(r["snapshot_json"]["advisor"] == json.loads(storico.canonical_json(veri)) for r in righe)
    assert not mondo.uno("""SELECT count(*) FROM pg_stat_activity WHERE datname=current_database()
                             AND pid<>pg_backend_pid() AND state LIKE 'idle in transaction%%'""")


def test_se_il_controllo_della_pubblicazione_dice_no_nulla_si_pubblica(mondo):  # noqa: F811
    vino, chi = mondo.vino(mondo.mia), mondo.mia["titolare"]
    for caso in (*(v[0] for v in SBAGLIATI.values()), VUOTO, (*BUONO[:2], "senza sale", BUONO[3]), ("due", "nessuno", "completa", "vetro")):
        scrivi(mondo, vino, caso)
        assert "err=dati_mancanti" in mondo.invia(chi, f"/app/wine/{vino['id']}/publish").headers["location"], caso
        assert mondo.uno("SELECT status FROM qr_items WHERE id=%s", (vino["qr"],)) == "bozza", caso


def test_confronto_fra_una_verifica_di_prima_e_una_nuova(mondo):  # noqa: F811
    """Stessi dati: cambia solo il piano, mai l'esito, il punteggio o la percentuale."""
    vino, chi = mondo.vino(mondo.mia), mondo.mia["titolare"]
    base = f"/api/wines/{vino['id']}/compliance-replays"
    for caso in (BUONO, VUOTO, (*BUONO[:2], "senza sale", BUONO[3]), ("due", "scritto", "grassi negativi", "tappo senza codice")):
        scrivi(mondo, vino, caso)
        storico.persist_replay(prima := storico.build_replay_snapshot(_read_payload(vino["id"]), actor_user_id=chi["id"]))
        nuova = mondo.invia(chi, base).json()["snapshot"]
        for a, b in ((prima, nuova), (nuova, prima)):
            esito = mondo.apre(chi, f"/api/compliance-replays/compare/{a['replay_id']}/{b['replay_id']}").json()
            assert (esito["score_delta"], esito["completion_delta"], esito["publishable_changed"]) == (0, 0, False), caso
            assert all(c["path"].startswith("advisor.") for c in esito["changes"]), (caso, esito["changes"])
            assert esito["action_count_delta"] == b["advisor"]["total_actions"] - a["advisor"]["total_actions"]
            assert caso != BUONO or not esito["changes"]
    voci = mondo.apre(chi, base).json()["items"]
    assert len(voci) == 8 and all(v["publishable"] is voci[i ^ 1]["publishable"] for i, v in enumerate(voci))


# ------------------------------------------- confronto con 219a0d9, solo su questo ramo

LETTORE = """
import json, sys
sys.path.insert(0, sys.argv[1])
from fastapi.testclient import TestClient
import qrfacile_app
from qrfacile_app import auth_core
from qrfacile_app.main import app
from qrfacile_app.gs1_ui import router
app.include_router(router)  # fuori dallo staging l'indirizzo GS1 è spento: qui si prova lo stesso
assert qrfacile_app.__file__.startswith(sys.argv[1]), qrfacile_app.__file__
chi, client = {}, TestClient(app, follow_redirects=False, raise_server_exceptions=False)
vero = auth_core.get_current_user
auth_core.get_current_user = lambda request: dict(chi) if chi else vero(request)
print("PRONTO", flush=True)
for riga in sys.stdin:
    persona, metodo, indirizzo = json.loads(riga)
    chi.clear(); chi.update(persona or {}); client.cookies.clear()
    r = client.get(indirizzo) if metodo == "GET" else client.post(indirizzo, headers={"origin": "http://testserver"})
    print("ESITO" + json.dumps([r.status_code, sorted(r.headers.items()), r.text]), flush=True)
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
        stato, intestazioni, testo = json.loads(self.riga("ESITO"))
        return stato, dict(intestazioni), testo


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


@pytest.mark.skipif(os.getenv("GITHUB_REF_NAME") != "autopilot/g11-verifica-dati", reason="confronto con 219a0d9, solo sul ramo della verifica")
def test_visitatori_e_pubblicazione_identici_a_prima(mondo, due_app):  # noqa: F811
    """Anche intestazioni, indirizzo GS1, persona collegata, nome assente e righe vuote: sopra ogni caso già noto."""
    vino, chi, diversi, lette = mondo.vino(mondo.mia), mondo.mia["titolare"], [], 0
    db, w = mondo.db, vino["id"]
    db.execute("INSERT INTO wine_gs1_lots(wine_id,gtin,lot) VALUES (%s,'08001234567897','L1')", (w,))
    db.execute("ALTER TABLE qr_wines ALTER wine_name DROP NOT NULL")
    prima, dopo = due_app
    # Le intestazioni che cambiano a ogni richiesta, viste due volte sull'app di prima.
    una, due = prima(None, "/login")[1], prima(None, "/login")[1]
    varia = {k for k in una if una[k] != due.get(k)} | {"set-cookie", "x-request-id"}

    def uguali(*richiesta):
        a, b = prima(*richiesta), dopo(*richiesta)
        if (a[0], a[2]) != (b[0], b[2]) or {k: v for k, v in a[1].items() if k not in varia} != {k: v for k, v in b[1].items() if k not in varia}:
            diversi.append((caso, extra, richiesta[1:], a[0], b[0]))
        return a

    extra_casi = {"": (), "nome assente": ("UPDATE qr_wines SET wine_name=NULL WHERE id=%s",),
                  "allergene vuoto": ("DELETE FROM wine_allergens WHERE wine_id=%s", "INSERT INTO wine_allergens(wine_id,custom_text) VALUES (%s,'')"),
                  "allergene nullo": ("DELETE FROM wine_allergens WHERE wine_id=%s", "INSERT INTO wine_allergens(wine_id) VALUES (%s)")}
    for caso in [VUOTO, BUONO, *(v[0] for v in SBAGLIATI.values()), *CASI[::3]]:
        for extra, istruzioni in extra_casi.items():
            scrivi(mondo, vino, caso)
            db.execute("UPDATE qr_wines SET wine_name='Vino' WHERE id=%s", (w,))
            for istruzione in istruzioni:
                db.execute(istruzione, (w,))
            for stato in ("bozza", "attiva"):
                db.execute("UPDATE qr_items SET status=%s WHERE id=%s", (stato, vino["qr"]))
                for indirizzo in (f"/e/{vino['slug']}", f"/e/{vino['slug']}?lang=en", "/01/08001234567897/10/L1"):
                    a = uguali(None, indirizzo)
                    lette += 1
                    assert a[0] == (404 if indirizzo.startswith("/01") and stato == "bozza" else 200), (indirizzo, stato, a[0])
                uguali(chi, f"/e/{vino['slug']}")
            esiti = []
            for app in due_app:
                db.execute("UPDATE qr_items SET status='bozza' WHERE id=%s", (vino["qr"],))
                r = app(chi, f"/app/wine/{w}/publish", "POST")
                esiti.append((r[0], r[1].get("location"), r[2], mondo.uno("SELECT status FROM qr_items WHERE id=%s", (vino["qr"],))))
            if esiti[0] != esiti[1]:
                diversi.append((caso, extra, esiti))
    assert not diversi, diversi[:5]
    assert lette > 400

    # Allergene senza testo: la pubblicazione lo accetta sia prima sia dopo; qui si annota che cosa dicono le pagine private.
    caso, extra = BUONO, "allergene vuoto"
    scrivi(mondo, vino, BUONO)
    for istruzione in extra_casi[extra]:
        db.execute(istruzione, (w,))
    db.execute("UPDATE qr_items SET status='attiva' WHERE id=%s", (vino["qr"],))
    pubblica = dopo(None, f"/e/{vino['slug']}")[2]
    assert 'continuityNotice"' in pubblica
    assert "Pubblicato" in dopo(chi, f"/app/wine/{w}/review")[2] and "Allergeni non dichiarati" in dopo(chi, f"/app/wine/{w}/review")[2]
    assert elenco(prima(chi, f"/app/wine/{w}/preview")[2]) == ["allergeni"]
    nuova = dopo(chi, f"/app/wine/{w}/preview")[2]
    assert elenco(nuova) == [] and re.search(r'class="statusBadge (\w+)"', nuova)[1] == "active"
