"""Verifica indipendente delle parole del giro 11: cambiano solo le parole, non indirizzi, campi, cifre, permessi o chi paga."""
from __future__ import annotations

import io
import json
import os
import random
import re
import subprocess
import sys
import tarfile
from decimal import Decimal
from html import escape, unescape
from html.parser import HTMLParser
from itertools import product
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_g4_accesso_vino_nuovo import mondo  # noqa: F401 - e' una fixture condivisa

from qrfacile_app import studio_payout_ui, ui_shell, wine_compliance_engine_ui
from qrfacile_app.recycling_validation_ui import COMPONENTS
from qrfacile_app.services.wine_compliance_explainability import run_explainable_wine_compliance

RADICE = Path(__file__).resolve().parents[1]
PRIMA, DOPO = "219a0d9", "b01b945"  # due commit fissi: il confronto non dipende dai cambiamenti dei giri successivi

# ---------------------------------------------------------------- stesse pagine, prima e dopo

# Gira dentro una copia del codice di uno dei due commit, sullo stesso database, e scrive ogni pagina per ogni persona.
APRE = r'''
import json, logging, sys
from qrfacile_app.main import app
from qrfacile_app import auth_core
from fastapi.testclient import TestClient

logging.disable(logging.CRITICAL)

def rotte(elenco):
    for r in elenco:
        dentro = getattr(r, "original_router", None)
        if dentro is not None:
            yield from rotte(dentro.routes)
        elif "GET" in (getattr(r, "methods", None) or ()):
            yield r.path

dati, uscita = json.loads(sys.stdin.read()), {}
fuori = ("/logout", "/paypal", "/docs", "/redoc", "/openapi", "/healthz", "/internal", "/app/labels/printpack", "/app/labels/export-zip")
tutte = [p for p in sorted(set(rotte(app.routes))) if not p.startswith(fuori) and not p.endswith((".png", "/file", "/zip"))]
for persona, cose in dati:
    auth_core.get_current_user = lambda request, chi=persona: dict(chi) if chi else None
    client = TestClient(app, follow_redirects=False, raise_server_exceptions=False)
    for rotta in tutte:
        for scelta in cose:
            try:
                indirizzo = rotta.format(**scelta)
            except KeyError:
                continue
            chiave = f"{persona['nome'] if persona else 'visitatore'} {indirizzo}"
            if chiave not in uscita:
                r = client.get(indirizzo)
                testo = r.text if "html" in r.headers.get("content-type", "") else ""
                uscita[chiave] = [r.status_code, r.headers.get("location", ""), testo]
    for indirizzo in ("/app/new-wine?winery_id=%s", "/app/new-wine-master?winery_id=%s"):
        for scelta in cose:
            r = client.get(indirizzo % scelta["winery_id"])
            uscita[f"{persona['nome'] if persona else 'visitatore'} {indirizzo % scelta['winery_id']}"] = [
                r.status_code, r.headers.get("location", ""), r.text]
print("\n@@@" + json.dumps(uscita))
'''


def copia(commit, cartella):
    fatto = subprocess.run(["git", "archive", "--format=tar", commit, "qrfacile_app", "static", "templates", "sql"],
                           cwd=RADICE, capture_output=True)
    if fatto.returncode:
        pytest.skip(f"il commit {commit} non è in questa copia del repository")
    with tarfile.open(fileobj=io.BytesIO(fatto.stdout)) as archivio:
        archivio.extractall(cartella, filter="data")
    return cartella


def pagine(cartella, dati, **ambiente):
    fatto = subprocess.run([sys.executable, "-c", APRE], cwd=cartella, input=json.dumps(dati), capture_output=True, text=True,
                           encoding="utf-8", env={**os.environ, "PYTHONPATH": str(cartella), "PYTHONIOENCODING": "utf-8", **ambiente})
    assert fatto.returncode == 0, fatto.stderr[-3000:]
    return json.loads(fatto.stdout.rsplit("\n@@@", 1)[1])


class Pagina(HTMLParser):
    """Divide la pagina in struttura (tag, attributi, script), testi e prove tecniche del report."""

    def __init__(self, html):
        super().__init__(convert_charrefs=True)
        self.struttura, self.testi, self.prove, self.parole, self.dentro, self.in_prove = [], [], [], [], "", False
        self.feed(html)
        self.close()

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if a.get("name") in ("csrf_token", "creation_key", "operation"):  # casuali a ogni apertura
            a["value"] = "gettone"
        for nome in ("placeholder", "aria-label"):
            if nome in a:
                self.parole.append(a.pop(nome))
                a[nome] = "parole"
        if tag == "a" and a.get("href") in ("/register-winery", "/register-studio"):
            a["class"] = "btn"  # l'evidenza passa dallo studio alla cantina: controllata a parte
        self.dentro, self.in_prove = tag, self.in_prove or a.get("class") == "ceEvidence"
        self.struttura.append((tag, sorted((k, str(v)) for k, v in a.items())))

    def handle_endtag(self, tag):
        self.dentro, self.in_prove = "", self.in_prove and tag != "dl"
        self.struttura.append(("/" + tag, []))

    def handle_data(self, data):
        if self.dentro in ("script", "style"):
            self.struttura.append((self.dentro, [("codice", data)]))
        elif data.strip():
            (self.prove if self.in_prove else self.testi).append(" ".join(data.split()))


CAMBI = {
    ("Logout", "Esci"), ("Nuova etichetta", "Nuovo vino"), ("QRFACILE · Nuova etichetta", "QRFACILE · Nuovo vino"), ("Bonus", "Commissioni"),
    ("Nome etichetta/prodotto", "Nome del vino"), ("Crea etichetta", "Crea il vino"), ("Copie VM", "Copie del server"),
    ("Crea una nuova etichetta/prodotto. I lotti verranno creati dopo.", "Aggiungi un vino. I lotti verranno creati dopo."),
    ("Nota: questa è la scheda etichetta/prodotto. Ogni lotto collegato genererà il proprio QR definitivo.",
     "Nota: questa è la scheda del vino. Ogni lotto collegato genererà il proprio QR definitivo."),
    ("Per creare una nuova etichetta chiedi alla cantina il permesso di creare.", "Per creare un nuovo vino chiedi alla cantina il permesso di creare."),
    ("es. Back export UK", "es. Retro per il Regno Unito"), ("1 dei tuoi QR vino", "1 dei QR vino della cantina"),
    ("Workspace cantina e gestione operativa.", "Area di lavoro di ogni cantina e gestione operativa."),
    ("Supporto cliente durante il workflow.", "Supporto al cliente durante il lavoro."),
    ("Quiet zone libera intorno al QR.", "Margine bianco libero intorno al QR."), ("Crea la prima etichetta", "Crea il primo vino"),
}
PEZZI = (("console partner", "nel tuo studio"), ("come nel tuo studio", "nel tuo studio"), ("sui media", "sulle immagini"),
         ("degli inviti e dei workspace", "degli inviti e delle cantine collegate"), ("cantina Cantina", "Cantina"),
         ("Per creare un'etichetta devi", "Per creare un vino devi"))


def previsto(prima, dopo, seguente):
    if (prima, dopo) in CAMBI:
        return True
    if re.fullmatch(r"-?\d+\.\d\d€", prima):
        return dopo == f"{Decimal(prima[:-1]):,.2f}€".translate(str.maketrans(",.", ".,"))
    for vecchio, nuovo in PEZZI:
        prima = prima.replace(vecchio, nuovo)
    # «della cantina <b>Cantina Rossi</b>»: la parola tolta è nel testo che precede il nome.
    return prima == dopo or (prima == f"{dopo} cantina" and seguente.lower().startswith("cantina"))


LEGALI = ("/terms", "/privacy", "/cookies", "/legal", "/ai-policy", "/trust")


@pytest.mark.integration
def test_cambiano_solo_le_parole_in_ogni_pagina_e_ruolo(mondo, tmp_path, local_test_database_url):  # noqa: F811
    uno, db = mondo.uno, mondo.db
    db.execute("""CREATE TABLE commission_ledger (id BIGSERIAL PRIMARY KEY, studio_user_id BIGINT NOT NULL REFERENCES users(id),
                  amount_eur NUMERIC NOT NULL, status TEXT NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now())""")
    db.execute("UPDATE wineries SET name='Podere \"Alto\" & <i>Figli</i>' WHERE id=%s", (mondo.altra["id"],))
    persone = {nome: mondo.persona(ruolo) for nome, ruolo in (
        ("studio", "studio"), ("collaboratore", "collaborator"), ("guarda", "studio"), ("solo", "studio"), ("admin", "admin"), ("azienda", "business"))}
    persone["cantina"], persone["altra"] = mondo.mia["titolare"], mondo.altra["titolare"]
    cose = []
    for cantina in (mondo.mia, mondo.altra):
        for nome in ("studio", "collaboratore", "guarda"):
            mondo.collega(persone[nome], cantina, modifica=nome != "guarda", crea=nome != "guarda")
        uno("INSERT INTO wines_master (winery_id,name,created_at,updated_at) VALUES (%s,'Fiano',1,1) RETURNING id", (cantina["id"],))
        db.execute("INSERT INTO credit_ledger (user_id,credit_type,delta,reason,created_at) VALUES (%s,'wine',7,'prova',1)", (cantina["titolare"]["id"],))
        for nome in (None, "studio", "collaboratore", "guarda"):
            vino = mondo.vino(cantina)
            db.execute("INSERT INTO wine_nutrition (wine_id,energy_kj,energy_kcal,fat) VALUES (%s,300,72,-1)", (vino["id"],))
            db.execute("""INSERT INTO wine_recycle_items (wine_id,component,product,code) VALUES (%s,'bottle','Vetro verde','GL 71'),
                          (%s,'closure','label','ZZ 9')""", (vino["id"], vino["id"]))
            etichetta = mondo.etichetta(vino, persone[nome], modifica=nome != "guarda") if nome else 0
            cose.append({"winery_id": cantina["id"], "wine_id": vino["id"], "label_id": etichetta, "slug": vino["slug"], "token": "x" * 43})
    for importo, stato in (("1234567.89", "maturing"), ("1234.5", "available"), ("-3.25", "requested")):
        db.execute("INSERT INTO commission_ledger (studio_user_id,amount_eur,status) VALUES (%s,%s,%s)", (persone["studio"]["id"], importo, stato))
    dati = [(None, cose)] + [({**p, "nome": nome}, cose) for nome, p in persone.items()]
    ambiente = {"DATABASE_URL": local_test_database_url, "CSRF_SECRET": os.environ["CSRF_SECRET"], "APP_ENV": "test"}
    prima, dopo = (pagine(copia(c, tmp_path / c), dati, **ambiente) for c in (PRIMA, DOPO))

    assert prima.keys() == dopo.keys()
    aperte = {chiave for chiave, (stato, _, html) in dopo.items() if stato == 200 and html}
    print(f"pagine confrontate: {len(dopo)}, aperte: {len(aperte)}")
    guasti, coppie, prove = [], set(), 0
    for chiave, (stato, dove, html) in dopo.items():
        stato_prima, dove_prima, html_prima = prima[chiave]
        if (stato, dove) != (stato_prima, dove_prima):
            guasti.append((chiave, "risposta", stato_prima, stato, dove_prima, dove))
            continue
        a, b = Pagina(html_prima), Pagina(html)
        prove += len(b.prove)
        if a.struttura != b.struttura:
            diversa = next(((x, y) for x, y in zip(a.struttura, b.struttura) if x != y), (len(a.struttura), len(b.struttura)))
            guasti.append((chiave, "struttura", str(diversa)[:600]))
        for x, y in ((a.testi, b.testi), (a.parole, b.parole), (a.prove, b.prove)):
            if len(x) != len(y):
                guasti.append((chiave, "numero di testi", len(x), len(y)))
        diversi = [(x, y, z) for x, y, z in zip(a.testi, b.testi, [*b.testi[1:], ""]) if x != y]
        diversi += [(x, y, "") for x, y in zip(a.parole, b.parole) if x != y]
        if chiave.endswith(" /admin/system"):  # secondi, millisecondi e spazio su disco del momento
            diversi = [d for d in diversi if re.sub(r"[\d.]+", "", d[0]) != re.sub(r"[\d.]+", "", d[1])]
        # L'ora di oggi scritta nella pagina può scattare fra una copia e l'altra.
        diversi = [d for d in diversi if re.sub(r"\d\d:\d\d", "", d[0]) != re.sub(r"\d\d:\d\d", "", d[1])]
        guasti += [(chiave, "testo", x, y) for x, y, z in diversi if not previsto(x, y, z)]
        coppie |= {(x, y) for x, y, _ in diversi}
        if "/app/new-label" in chiave and any("rea etichetta" in x for x, _, _ in diversi):
            guasti.append((chiave, "il fronte/retro si chiama ancora etichetta", diversi))
        if diversi and chiave.split(" ", 1)[1].startswith(LEGALI):
            guasti.append((chiave, "testo legale", diversi))
        for x, y, _ in diversi:
            if re.sub(r"\D", "", x) != re.sub(r"\D", "", y):
                guasti.append((chiave, "cifre", x, y))
    assert not guasti, f"{len(guasti)} differenze\n" + "\n".join(map(str, guasti[:60]))
    # Il confronto ha davvero visto le pagine cambiate, per ogni persona.
    assert len(aperte) > 250 and prove > 100 and len(coppie) > 15, (len(aperte), prove, coppie)
    for chi in ("studio", "collaboratore", "admin", "cantina", "altra"):
        assert sum(c.startswith(chi + " ") for c in aperte) > 20, chi
    assert ("1234567.89€", "1.234.567,89€") in coppie and ("-3.25€", "-3,25€") in coppie


# ---------------------------------------------------------------- importi


def test_le_commissioni_hanno_le_stesse_cifre():
    caso = random.Random(1111)
    centesimi = [0, 1, 99, 100, 99999, 100000, 20000, 19999, 123456789, 10**11 + 7, *(caso.randrange(10**9) for _ in range(3000))]
    for c in [*centesimi, *(-c for c in centesimi)]:
        for valore in (Decimal(c) / 100, c / 100):
            scritto = studio_payout_ui._euro(valore)
            assert re.fullmatch(r"-?\d{1,3}(\.\d{3})*,\d\d€", scritto), scritto
            assert scritto.replace(".", "").replace(",", ".") == f"{valore:.2f}€", valore


@pytest.mark.parametrize("riga", [None, {}, dict.fromkeys(("maturing", "available", "requested", "paid")),
                                  {"maturing": Decimal("0"), "available": Decimal("0.00"), "requested": 0, "paid": None}])
def test_senza_commissioni_si_legge_zero(riga):
    saldo = studio_payout_ui._balances(SimpleNamespace(execute=lambda *a: None, fetchone=lambda: riga), 1)
    assert {studio_payout_ui._euro(v) for v in saldo.values()} == {"0,00€"}


# ---------------------------------------------------------------- chi paga il QR


@pytest.mark.integration
@pytest.mark.parametrize("anni, costo", [(10, 1), (25, 2)])
@pytest.mark.parametrize("ruolo", ["winery", "studio", "collaborator", "admin"])
def test_paga_sempre_la_cantina_e_la_pagina_lo_dice(mondo, ruolo, anni, costo):  # noqa: F811
    titolare = mondo.mia["titolare"]
    persona = titolare if ruolo == "winery" else mondo.persona(ruolo)
    if ruolo in ("studio", "collaborator"):
        mondo.collega(persona, mondo.mia)
    vino = mondo.uno("INSERT INTO wines_master (winery_id,name,created_at,updated_at) VALUES (%s,'Fiano',1,1) RETURNING id", (mondo.mia["id"],))
    for chi, quanti in {titolare["id"]: 5, persona["id"]: 5}.items():
        mondo.db.execute("INSERT INTO credit_ledger (user_id,credit_type,delta,reason,created_at) VALUES (%s,'wine',%s,'prova',1)", (chi, quanti))
    html = mondo.apre(persona, f"/app/new-wine?winery_id={mondo.mia['id']}").text
    di_chi = "tuoi QR vino" if ruolo == "winery" else "QR vino della cantina"
    assert f"usa <b>1 dei {di_chi}</b>" in html and html.count("1 dei ") == 1
    risposta = mondo.invia(persona, "/app/new-wine", winery_id=mondo.mia["id"], wine_master_id=vino, volume_ml="750", qr_duration_years=anni)
    assert risposta.status_code == 303 and "/compliance" in risposta.headers["location"]
    movimenti = mondo.db.execute("SELECT user_id, delta FROM credit_ledger WHERE delta<0").fetchall()
    assert [(m["user_id"], m["delta"]) for m in movimenti] == [(titolare["id"], -costo)]


# ---------------------------------------------------------------- «Cantina Cantina»

CATTIVO = "<img src=x onerror=alert(1)>\"'"
NOMI = [("", True), ("Cantina", False), ("cantina rossi", False), ("  CANTINA  Rossi", False), ("Cantinetta Rossi", True), ("Cantine Rossi", True),
        ("La Cantina di Rossi", True), ("Podere", True), (CATTIVO, True), ("Cantina " + CATTIVO, False), ("cantina<b>", True)]


@pytest.mark.parametrize("nome, serve", [*NOMI, (None, True)])
def test_la_parola_cantina_non_porta_mai_il_nome(nome, serve):
    assert ui_shell.winery_word(nome) == ("cantina " if serve else "")
    assert ui_shell.winery_word(escape(nome or "")) == ("cantina " if serve else "")


@pytest.mark.integration
def test_nomi_strani_nelle_pagine(mondo):  # noqa: F811
    guarda, admin, vino = mondo.persona("studio"), mondo.persona("admin"), mondo.vino(mondo.mia)
    mondo.collega(guarda, mondo.mia, modifica=False, crea=False)
    etichetta = mondo.etichetta(vino, guarda, modifica=False)
    for nome, serve in NOMI:
        mondo.db.execute("UPDATE wineries SET name=%s WHERE id=%s", (nome, mondo.mia["id"]))
        for indirizzo, inizio in ((f"/app/wine/{vino['id']}/compliance", "chiedi alla"), (f"/app/wine/{vino['id']}/images", "chiedi alla"),
                                  (f"/app/label/{etichetta}/image", "Chiedilo alla")):
            risposta = mondo.apre(guarda, indirizzo)
            html = risposta.text
            assert risposta.status_code == 200 and "<img src=x" not in html and "onerror=alert(1)>" not in html, (nome, indirizzo)
            testo = " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())
            assert " ".join(f"{inizio} {'cantina ' if serve else ''}{nome}".split()) in testo, (nome, indirizzo)
            assert serve or not re.search(r"cantina\s+cantina\b", testo, re.I), (nome, indirizzo)
        html = mondo.apre(admin, f"/app/new-label?wine_id={vino['id']}").text
        assert "<img src=x" not in html and "Prima scegli la" in html, nome
        errore = mondo.invia(admin, "/app/new-label/create", wine_id=vino["id"]).text
        assert "<img src=x" not in errore and "Prima scegli la" in errore, nome


# ---------------------------------------------------------------- dettagli tecnici del report


def foglie(valore):
    if isinstance(valore, dict):
        return [f for v in valore.values() for f in foglie(v)]
    if isinstance(valore, (list, tuple)):
        return [f for v in valore for f in foglie(v)]
    return [valore]


def righe(prove):
    html = wine_compliance_engine_ui._evidence_html(prove)
    return [(unescape(a), unescape(b)) for a, b in re.findall(r"(?s)<dt>(.*?)</dt><dd>(.*?)</dd>", html)]


def rapporti():
    """I risultati veri del motore: valori mancanti, zero, negativi, sbagliati e ogni parte dell'imballaggio."""
    for energia, grassi, materiale, codice in product((None, 0, Decimal("300"), -5), (None, 0, -1), ("Vetro verde", "label", CATTIVO), ("", "GL 71", "ZZ 9", "PAP 20")):
        yield run_explainable_wine_compliance({
            "wine": {"wine_name": "fat, label"}, "ingredients": ["salt"], "allergens": ["other"], "meta": {},
            "nutrition": {"energy_kj": energia, "energy_kcal": 72, "fat": grassi, "salt": 0},
            "recycle": {parte: {"product": materiale, "code": codice} for parte in COMPONENTS}})


def test_il_report_non_perde_e_non_cambia_i_valori():
    parole, nomi = wine_compliance_engine_ui._PROOF_WORDS, wine_compliance_engine_ui._PROOF_NAMES
    visti = set()
    for rapporto in rapporti():
        for voce in rapporto["results"]:
            prove = voce.get("evidence") or {}
            scritte = righe(prove)
            assert len(scritte) == len(prove)
            for (chiave, valore), (nome, testo) in zip(prove.items(), scritte):
                visti.add(chiave)
                assert nome == nomi[chiave]  # nessun nome inglese fra quelli che il motore scrive davvero
                if valore in (None, "", [], {}) and valore is not False and valore != 0:
                    assert testo == "Nessuno"
                    continue
                for foglia in foglie(valore):
                    if isinstance(foglia, bool):
                        assert testo == ("Sì" if foglia else "No")
                    elif foglia not in (None, ""):
                        pezzi = [parole.get(p, p) for p in str(foglia).split(", ")]
                        assert str(foglia) in testo or all(p in testo for p in pezzi), (chiave, foglia, testo)
                if chiave == "wine_name":
                    assert testo == "fat, label"  # scritto dalla cantina: resta com'è
                if chiave == "custom_codes":
                    assert all(f"Codice: {c['code']}, Materiale: {c['material'] or 'Nessuno'}" in testo for c in valore)
    assert {"wine_name", "missing_fields", "invalid_fields", "missing_codes", "custom_codes", "mismatches", "energy_kj"} <= visti


def test_zero_non_diventa_nessuno_e_l_html_resta_testo():
    assert righe({"count": 0, "tolerance": Decimal("0.0"), "extra_present": False}) == [
        ("Quanti", "0"), ("Tolleranza", "0.0"), ("Ingredienti a testo libero", "No")]
    html = wine_compliance_engine_ui._evidence_html({CATTIVO: CATTIVO, "custom_codes": [{"component": CATTIVO, "code": CATTIVO}]})
    assert "<img" not in html and html.count("&lt;img") == 4


@pytest.mark.parametrize("parte", [c for c in COMPONENTS if c != "box"])
def test_le_parti_dell_imballaggio_sono_in_italiano(parte):
    assert righe({"missing_codes": [parte]})[0][1] != parte
