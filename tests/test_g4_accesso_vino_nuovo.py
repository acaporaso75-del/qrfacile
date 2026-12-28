"""Vino ancora senza etichette e scelta delle persone: ognuno vede soltanto ciò che la sua cantina gli ha concesso."""
from __future__ import annotations

import ast
import re
import secrets
from importlib import import_module
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row

from qrfacile_app import auth_core
from qrfacile_app.services.collaboration_management import revoke_studio_connection

pytestmark = pytest.mark.integration
RADICE = Path(__file__).resolve().parents[1]
PERSONE = ("studio", "collaborator")
VINO = "Vino Riservato"


def migrazioni() -> tuple[str, ...]:
    """Lo stesso elenco, nello stesso ordine, delle prove con il browser (quel file richiede Playwright: si legge soltanto)."""
    for nodo in ast.parse((RADICE / "tests/browser/ambiente.py").read_text(encoding="utf-8")).body:
        if isinstance(nodo, ast.Assign) and nodo.targets[0].id == "MIGRAZIONI":
            return ast.literal_eval(nodo.value)
    raise AssertionError("elenco delle migrazioni non trovato")


class Mondo:
    def __init__(self, db, client, monkeypatch):
        self.db, self.client, self.monkeypatch, self.numero = db, client, monkeypatch, 0
        self.mia, self.altra = self.cantina("Cantina Mia"), self.cantina("Cantina Altra")

    def uno(self, query, valori=()):
        return next(iter(self.db.execute(query, valori).fetchone().values()))

    def persona(self, ruolo):
        self.numero += 1
        email = f"persona{self.numero}@example.invalid"
        numero = self.uno("INSERT INTO users (email,pass_hash,role,created_at,email_verified) VALUES (%s,'-',%s,1,1) RETURNING id",
                          (email, ruolo))
        return {"id": numero, "role": ruolo, "email": email}

    def cantina(self, nome):
        titolare = self.persona("winery")
        return {"titolare": titolare, "nome": nome, "id": self.uno(
            "INSERT INTO wineries (owner_user_id,name,created_at) VALUES (%s,%s,1) RETURNING id", (titolare["id"], nome))}

    def collega(self, persona, cantina, vede=True, modifica=True, crea=True):
        return self.uno("""INSERT INTO studio_clients (studio_user_id,winery_id,can_view,can_edit,can_create,created_at)
                           VALUES (%s,%s,%s,%s,%s,1) RETURNING id""", (persona["id"], cantina["id"], vede, modifica, crea))

    def vino(self, cantina, nome=VINO):
        self.numero += 1
        slug = f"PROVA{self.numero:04d}"
        qr = self.uno("""INSERT INTO qr_items (owner_user_id,winery_id,qr_type,status,slug,created_at,updated_at)
                         VALUES (%s,%s,'cantina','bozza',%s,1,1) RETURNING id""", (cantina["titolare"]["id"], cantina["id"], slug))
        return {"slug": slug, "qr": qr, "cantina": cantina, "id": self.uno(
            """INSERT INTO qr_wines (qr_item_id,winery_id,wine_name,lot,expires_at,created_at,updated_at)
               VALUES (%s,%s,%s,'L1',4000000000,1,1) RETURNING id""", (qr, cantina["id"], nome))}

    def etichetta(self, vino, persona=None, modifica=True):
        numero = self.uno("""INSERT INTO wine_labels (wine_id,winery_id,qr_item_id,label_type,created_at,updated_at)
                             VALUES (%s,%s,%s,'front',1,1) RETURNING id""", (vino["id"], vino["cantina"]["id"], vino["qr"]))
        if persona:
            self.db.execute("""INSERT INTO label_collaborators (wine_label_id,collaborator_user_id,role,can_view,can_edit)
                               VALUES (%s,%s,'studio',TRUE,%s)""", (numero, persona["id"], modifica))
        return numero

    def apre(self, persona, indirizzo):
        self.monkeypatch.setattr(auth_core, "get_current_user", lambda request: dict(persona))
        return self.client.get(indirizzo)

    def invia(self, persona, indirizzo, **campi):
        self.monkeypatch.setattr(auth_core, "get_current_user", lambda request: dict(persona))
        return self.client.post(indirizzo, data=campi, headers={"origin": "http://testserver"})


@pytest.fixture
def mondo(local_test_database_url, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", local_test_database_url)
    monkeypatch.setenv("CSRF_SECRET", secrets.token_hex(32))
    app = import_module("qrfacile_app.main").app
    with psycopg.connect(local_test_database_url, autocommit=True, row_factory=dict_row) as db:
        db.execute("DROP SCHEMA public CASCADE")
        db.execute("CREATE SCHEMA public")
        try:
            db.execute((RADICE / "tests/browser/schema_base_di_prova.sql").read_text(encoding="utf-8"))
            for nome in migrazioni():
                db.execute((RADICE / f"sql/2026_{nome}.sql").read_text(encoding="utf-8"))
            yield Mondo(db, TestClient(app, follow_redirects=False), monkeypatch)
        finally:
            db.execute("DROP SCHEMA public CASCADE")
            db.execute("CREATE SCHEMA public")


def senza_diritto(mondo, caso, ruolo):
    """Una persona che, per il motivo indicato, non può aprire i vini senza etichette della cantina."""
    persona = mondo.persona(ruolo)
    if caso == "altra-cantina":
        mondo.collega(persona, mondo.altra)
    elif caso == "revocato":
        legame = mondo.collega(persona, mondo.mia)
        revoke_studio_connection(actor=mondo.mia["titolare"], studio_client_id=legame)
    elif caso == "senza-permesso-di-creare":
        mondo.collega(persona, mondo.mia, crea=False)
    elif caso == "sola-vista":
        mondo.collega(persona, mondo.mia, modifica=False, crea=False)
    elif caso == "vista-tolta":
        mondo.collega(persona, mondo.mia, vede=False)
    else:
        assert caso == "mai-collegato"
    return persona


NEGATI = ("altra-cantina", "revocato", "senza-permesso-di-creare", "sola-vista", "vista-tolta", "mai-collegato")


# --- anteprima ------------------------------------------------------------

def anteprime(vino):
    return f"/preview/{vino['slug']}", f"/app/wine/{vino['id']}/preview"


@pytest.mark.parametrize("ruolo", PERSONE)
@pytest.mark.parametrize("modifica", [True, False])
def test_chi_puo_creare_vede_l_anteprima_del_vino_senza_etichette(mondo, ruolo, modifica):
    persona, vino = mondo.persona(ruolo), mondo.vino(mondo.mia)
    mondo.collega(persona, mondo.mia, modifica=modifica)
    for indirizzo in anteprime(vino):
        risposta = mondo.apre(persona, indirizzo)
        assert risposta.status_code == 200 and VINO in risposta.text, indirizzo


@pytest.mark.parametrize("ruolo", PERSONE)
@pytest.mark.parametrize("caso", NEGATI)
def test_l_anteprima_resta_chiusa_agli_altri(mondo, ruolo, caso):
    persona, vino = senza_diritto(mondo, caso, ruolo), mondo.vino(mondo.mia)
    for indirizzo in anteprime(vino):
        risposta = mondo.apre(persona, indirizzo)
        assert risposta.status_code == 403 and VINO not in risposta.text, indirizzo


@pytest.mark.parametrize("ruolo", PERSONE)
def test_dalla_prima_etichetta_conta_solo_l_assegnazione(mondo, ruolo):
    persona, altro = mondo.persona(ruolo), mondo.persona("studio")
    for chi in (persona, altro):
        mondo.collega(chi, mondo.mia)
    libera, di_altri, sua = (mondo.vino(mondo.mia) for _ in range(3))
    mondo.etichetta(libera)
    mondo.etichetta(di_altri, altro)
    mondo.etichetta(sua, persona)
    for vino, stato in ((libera, 403), (di_altri, 403), (sua, 200)):
        for indirizzo in anteprime(vino):
            assert mondo.apre(persona, indirizzo).status_code == stato, indirizzo


def test_l_anteprima_della_cantina_non_cambia(mondo):
    vino = mondo.vino(mondo.mia)
    for indirizzo in anteprime(vino):
        assert mondo.apre(mondo.mia["titolare"], indirizzo).status_code == 200
        assert mondo.apre(mondo.altra["titolare"], indirizzo).status_code == 403


# --- persone a cui affidare vino ed etichetta -----------------------------

def scelte(testo, campo):
    """I valori offerti dal menu a tendina con questo nome."""
    menu = re.search(rf"<select[^>]*name=[\"']{campo}[\"'][^>]*>(.*?)</select>", testo, re.S)
    return re.findall(r"<option value=[\"']([^\"']+)[\"']", menu[1]) if menu else []


def elenchi(mondo, vino, etichetta):
    """Chi è proposto in ciascuna delle quattro pagine che permettono di affidare il lavoro."""
    pagine = {"scheda": (f"/app/wine/{vino['id']}", "management_value"), "cruscotto": ("/app/dashboard?view=full", "management_value"),
              "accessi": (f"/app/label/{etichetta}/acl", "studio_user_id"),
              "nuova etichetta": (f"/app/new-label?wine_id={vino['id']}", "assigned_studio_user_id")}
    trovati = {}
    for nome, (indirizzo, campo) in pagine.items():
        risposta = mondo.apre(mondo.mia["titolare"], indirizzo)
        assert risposta.status_code == 200, nome
        trovati[nome] = {int(v.removeprefix("studio:")) for v in scelte(risposta.text, campo) if v.removeprefix("studio:").isdigit()} - {0}
    return trovati


@pytest.mark.parametrize("ruolo", PERSONE)
def test_compaiono_solo_le_persone_attive_della_cantina(mondo, ruolo):
    vino = mondo.vino(mondo.mia)
    etichetta = mondo.etichetta(vino)
    attive = {senza_diritto(mondo, caso, ruolo)["id"] for caso in ("senza-permesso-di-creare", "sola-vista")}
    for caso in ("altra-cantina", "revocato", "vista-tolta", "mai-collegato"):
        senza_diritto(mondo, caso, ruolo)
    assert elenchi(mondo, vino, etichetta) == dict.fromkeys(("scheda", "cruscotto", "accessi", "nuova etichetta"), attive)


def assegnazioni(mondo, vino):
    return [tuple(r.values()) for r in mondo.db.execute(
        """SELECT lc.collaborator_user_id, lc.can_view, lc.can_edit, lc.can_publish FROM label_collaborators lc
           JOIN wine_labels wl ON wl.id=lc.wine_label_id WHERE wl.wine_id=%s AND lc.active""", (vino["id"],)).fetchall()]


@pytest.mark.parametrize("modifica", [True, False])
def test_la_nuova_etichetta_si_affida_al_collaboratore_con_i_suoi_permessi(mondo, modifica):
    persona, vino = mondo.persona("collaborator"), mondo.vino(mondo.mia)
    mondo.collega(persona, mondo.mia, modifica=modifica, crea=False)
    risposta = mondo.invia(mondo.mia["titolare"], "/app/new-label/create", wine_id=vino["id"], studio_work_mode="connected",
                           assigned_studio_user_id=persona["id"])
    assert risposta.status_code == 303
    assert assegnazioni(mondo, vino) == [(persona["id"], True, modifica, False)]


@pytest.mark.parametrize("caso", ["altra-cantina", "revocato", "vista-tolta", "mai-collegato"])
def test_nessuna_etichetta_si_affida_a_chi_non_e_attivo(mondo, caso):
    persona, vino = senza_diritto(mondo, caso, "collaborator"), mondo.vino(mondo.mia)
    risposta = mondo.invia(mondo.mia["titolare"], "/app/new-label/create", wine_id=vino["id"], studio_work_mode="connected",
                           assigned_studio_user_id=persona["id"])
    assert risposta.status_code == 400
    assert mondo.uno("SELECT count(*) FROM wine_labels") == 0
    mondo.etichetta(vino)
    mondo.invia(mondo.mia["titolare"], f"/app/wine/{vino['id']}/management/set", management_value=f"studio:{persona['id']}")
    assert assegnazioni(mondo, vino) == []


# --- cruscotto e «+ Etichetta» --------------------------------------------

def nel_cruscotto(mondo, persona, vino):
    risposta = mondo.apre(persona, "/app/dashboard")
    assert risposta.status_code == 200
    return f'id="wine-{vino["id"]}"' in risposta.text


@pytest.mark.parametrize("ruolo", PERSONE)
def test_il_vino_senza_etichette_compare_a_chi_puo_crearlo(mondo, ruolo):
    persona, vino, altrui = mondo.persona(ruolo), mondo.vino(mondo.mia), mondo.vino(mondo.altra)
    mondo.collega(persona, mondo.mia)
    mondo.collega(persona, mondo.altra, crea=False)
    assert nel_cruscotto(mondo, persona, vino) and not nel_cruscotto(mondo, persona, altrui)
    # Con la prima etichetta affidata ad altri il vino esce dall'elenco.
    mondo.etichetta(vino)
    assert not nel_cruscotto(mondo, persona, vino)


@pytest.mark.parametrize("ruolo", PERSONE)
@pytest.mark.parametrize("caso", NEGATI)
def test_il_vino_senza_etichette_non_compare_agli_altri(mondo, ruolo, caso):
    persona, vino = senza_diritto(mondo, caso, ruolo), mondo.vino(mondo.mia)
    assert not nel_cruscotto(mondo, persona, vino)
    assert mondo.apre(persona, f"/app/wine/{vino['id']}").status_code == 403


def offre_etichetta(mondo, persona, vino):
    risposta = mondo.apre(persona, f"/app/wine/{vino['id']}")
    assert risposta.status_code == 200
    return f"/app/new-label?wine_id={vino['id']}" in risposta.text


@pytest.mark.parametrize("ruolo", PERSONE)
def test_il_pulsante_etichetta_porta_a_un_etichetta_creata(mondo, ruolo):
    persona, nuovo, affidato = mondo.persona(ruolo), mondo.vino(mondo.mia), mondo.vino(mondo.mia)
    mondo.collega(persona, mondo.mia)
    mondo.etichetta(affidato, persona)
    for vino in (nuovo, affidato):
        prima = len(assegnazioni(mondo, vino))
        assert offre_etichetta(mondo, persona, vino)
        assert mondo.apre(persona, f"/app/new-label?wine_id={vino['id']}").status_code == 200
        assert mondo.invia(persona, "/app/new-label/create", wine_id=vino["id"]).status_code == 303
        assert len(assegnazioni(mondo, vino)) == prima + 1


@pytest.mark.parametrize("ruolo", PERSONE)
@pytest.mark.parametrize("crea,generale,etichetta", [(False, True, True), (False, False, False), (True, True, False)],
                         ids=["senza-permesso-di-creare", "sola-vista", "sola-vista-su-questo-vino"])
def test_senza_diritto_niente_pulsante_e_niente_etichetta(mondo, ruolo, crea, generale, etichetta):
    persona, vino = mondo.persona(ruolo), mondo.vino(mondo.mia)
    mondo.collega(persona, mondo.mia, modifica=generale, crea=crea)
    mondo.etichetta(vino, persona, modifica=etichetta)
    assert not offre_etichetta(mondo, persona, vino)
    assert mondo.invia(persona, "/app/new-label/create", wine_id=vino["id"]).status_code == 403
    assert len(assegnazioni(mondo, vino)) == 1
