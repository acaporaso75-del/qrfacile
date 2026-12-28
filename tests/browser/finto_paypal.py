"""PayPal finto, solo locale, e passi comuni alle aree degli acquisti.

Un solo server HTTPS su 127.0.0.1 fa da API e da pagina di pagamento, con certificato
e credenziali creati al momento. L'app non cambia: continua a chiamare l'indirizzo vero
della sandbox, ma nella CI ``avvio_di_prova/sitecustomize.py`` ne porta il nome su questo
server, e il gruppo di sistema dell'app non puo' comunque uscire dalla rete locale.
Nessun file dell'app conosce queste variabili, quindi in produzione non cambia nulla.
"""
from __future__ import annotations

import base64
import json
import re
import secrets
import ssl
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
from functools import lru_cache
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from ambiente import BASE, PORTA_SITO, SITO_FINTO
from playwright.sync_api import expect

API, SITO = "api-m.sandbox.paypal.com", "www.sandbox.paypal.com"
UFFICIO = "fatture@example.test"
PARTITA_IVA = "12345678903"
ANNULLATO = "Pagamento annullato. Non ti è stato addebitato nulla."
IN_ATTESA = "Stiamo verificando il pagamento. Non pagare di nuovo"
RIFIUTATO = "Pagamento rifiutato da PayPal: non ti è stato addebitato nulla."


class _Risposte(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        return

    def _manda(self, stato: int, corpo, tipo="application/json", **intestazioni) -> None:
        dati = corpo.encode() if isinstance(corpo, str) else json.dumps(corpo).encode()
        self.send_response(stato)
        self.send_header("Content-Type", f"{tipo}; charset=utf-8")
        self.send_header("Content-Length", str(len(dati)))
        for nome, valore in intestazioni.items():
            self.send_header(nome, valore)
        self.end_headers()
        self.wfile.write(dati)

    def do_POST(self):
        corpo = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        with self.server.blocco:
            self._manda(*self.server.api("POST", self.path, self.headers, corpo))

    def do_GET(self):
        with self.server.blocco:
            if self.headers.get("Host", "").split(":")[0] == API:
                self._manda(*self.server.api("GET", self.path, self.headers, b""))
                return
            parti = urlsplit(self.path)
            ordine = self.server.ordini.get(parse_qs(parti.query).get("token", [""])[0])
            if not ordine:
                self._manda(404, "<h1>Pagamento sconosciuto</h1>", "text/html")
            elif parti.path == "/approva":
                ordine["status"] = "APPROVED"
                self._manda(302, "", "text/html", Location=ordine["ritorno"])
            else:
                valore = ordine["importo"]["value"].replace(".", ",")
                self._manda(200, "<!doctype html><html lang=it><title>Finto PayPal</title><link rel=icon href='data:,'>"
                                 "<meta name=viewport content='width=device-width'>"
                                 f"<h1>Finto PayPal</h1><p>{escape(ordine['descrizione'])}</p><p>Totale {valore} EUR</p>"
                                 f"<p><a href='/approva?token={ordine['id']}'>Paga ora</a></p>"
                                 f"<p><a href='{escape(ordine['annulla'])}'>Annulla e torna</a></p>", "text/html")


class FintoPayPal(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, certificato: Path, chiave: Path):
        super().__init__(("127.0.0.1", 0), _Risposte)
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(certificato, chiave)
        # La stretta di mano avviene nel filo della singola richiesta: una connessione muta non blocca le altre.
        self.socket = tls.wrap_socket(self.socket, server_side=True, do_handshake_on_connect=False)
        self.certificato = certificato
        self.cliente, self.parola, self.gettone, self.avviso, self.firma = (secrets.token_urlsafe(18) for _ in range(5))
        self.blocco = threading.RLock()
        self.ordini: dict[str, dict] = {}
        self.richieste: dict[str, str] = {}
        self.guasto = ""
        self.attesa = 0.0
        threading.Thread(target=self.serve_forever, daemon=True).start()

    def handle_error(self, request, client_address):
        return  # Il browser apre anche connessioni che poi non usa.

    def variabili(self) -> dict[str, str]:
        """Variabili dell'app avviata nella CI."""
        return {
            "PYTHONPATH": str(Path(__file__).resolve().parent / "avvio_di_prova"),
            "PROVE_PAYPAL_PORTA": str(self.server_address[1]),
            "REQUESTS_CA_BUNDLE": str(self.certificato),
            "PAYPAL_CLIENT_ID": self.cliente,
            "PAYPAL_SECRET": self.parola,
            "PAYPAL_WEBHOOK_ID": self.avviso,
            "QRFACILE_INVOICE_TO": UFFICIO,
        }

    def api(self, metodo: str, via: str, intestazioni, corpo: bytes):
        if via == "/v1/oauth2/token":
            attesa = "Basic " + base64.b64encode(f"{self.cliente}:{self.parola}".encode()).decode()
            giusta = intestazioni.get("Authorization") == attesa and corpo == b"grant_type=client_credentials"
            return (200, {"access_token": self.gettone}) if giusta else (401, {"error": "invalid_client"})
        if intestazioni.get("Authorization") != f"Bearer {self.gettone}":
            return 401, {"error": "invalid_token"}
        dati = json.loads(corpo) if corpo else {}
        if via == "/v1/notifications/verify-webhook-signature":
            valida = dati["transmission_sig"] == self.firma and dati["webhook_id"] == self.avviso
            return 200, {"verification_status": "SUCCESS" if valida else "FAILURE"}
        if via == "/v2/checkout/orders" and metodo == "POST":
            return self._crea(intestazioni["PayPal-Request-Id"], dati)
        trovato = re.fullmatch(r"/v2/checkout/orders/([A-Z0-9]+)(/capture)?", via)
        ordine = self.ordini.get(trovato.group(1)) if trovato else None
        if not ordine:
            return 404, {"name": "RESOURCE_NOT_FOUND"}
        if not trovato.group(2):
            return 200, self._stato(ordine)
        return self._incassa(ordine)

    def _crea(self, richiesta: str, dati: dict):
        time.sleep(self.attesa)
        if self.guasto == "crea":
            return 503, {"name": "SERVICE_UNAVAILABLE"}
        if richiesta not in self.richieste:
            voce, contesto = dati["purchase_units"][0], dati["application_context"]
            importo, parti = voce["amount"], voce["amount"].get("breakdown")
            if parti:
                centesimi = [round(float(x["value"]) * 100) for x in (*parti.values(), importo)]
                if sum(centesimi[:-1]) != centesimi[-1]:
                    return 422, {"name": "AMOUNT_MISMATCH"}
            codice = "FINTO" + secrets.token_hex(6).upper()
            self.richieste[richiesta] = codice
            self.ordini[codice] = {
                "id": codice, "status": "CREATED", "importo": importo, "descrizione": voce["description"],
                "numero": int(voce["custom_id"]), "incassi": [], "tentativi": 0,
                "ritorno": f"{contesto['return_url']}&token={codice}&PayerID=PROVA",
                "annulla": f"{contesto['cancel_url']}&token={codice}",
            }
        codice = self.richieste[richiesta]
        return 201, {"id": codice, "status": "CREATED",
                     "links": [{"rel": "approve", "href": f"https://{SITO}/checkoutnow?token={codice}"}]}

    def _incassa(self, ordine: dict):
        ordine["tentativi"] += 1
        if self.guasto == "rifiuta" or ordine["status"] == "CREATED":
            nome = "INSTRUMENT_DECLINED" if ordine["status"] == "APPROVED" else "ORDER_NOT_APPROVED"
            return 422, {"name": "UNPROCESSABLE_ENTITY", "details": [{"issue": nome}]}
        if not ordine["incassi"]:
            ordine["incassi"].append("INCASSO" + secrets.token_hex(5).upper())
            ordine["status"] = "COMPLETED"
        if self.guasto == "risposta persa":
            return 504, {"name": "GATEWAY_TIMEOUT"}
        return 201, self._stato(ordine)

    @staticmethod
    def _stato(ordine: dict) -> dict:
        importo = {k: ordine["importo"][k] for k in ("currency_code", "value")}
        incassi = [{"id": i, "status": "COMPLETED", "amount": importo} for i in ordine["incassi"]]
        return {"id": ordine["id"], "status": ordine["status"], "purchase_units": [{"payments": {"captures": incassi}}]}

    def di(self, numero: int) -> dict:
        """L'unico ordine creato su PayPal per un ordine dell'app."""
        with self.blocco:
            trovati = [o for o in self.ordini.values() if o["numero"] == numero]
        assert len(trovati) == 1, f"ordini PayPal per l'ordine {numero}: {len(trovati)}"
        return trovati[0]

    def avvisa(self, ordine: dict, *, evento="", valore="", firma="") -> tuple[int, dict]:
        """Avviso (webhook) di incasso, come lo spedisce PayPal."""
        importo = {"currency_code": ordine["importo"]["currency_code"], "value": valore or ordine["importo"]["value"]}
        corpo = {"id": evento or "WH-" + secrets.token_hex(8), "event_type": "PAYMENT.CAPTURE.COMPLETED",
                 "resource": {"id": ordine["incassi"][0], "status": "COMPLETED", "amount": importo,
                              "supplementary_data": {"related_ids": {"order_id": ordine["id"]}}}}
        richiesta = urllib.request.Request(f"{BASE}/paypal/webhook", data=json.dumps(corpo).encode(), headers={
            "Content-Type": "application/json", "PayPal-Transmission-Id": secrets.token_hex(8),
            "PayPal-Transmission-Time": "2026-12-28T10:00:00Z", "PayPal-Auth-Algo": "SHA256withRSA",
            "PayPal-Cert-Url": f"https://{API}/v1/notifications/certs/CERT-prova",
            "PayPal-Transmission-Sig": firma or self.firma})
        try:
            with urllib.request.urlopen(richiesta, timeout=20) as risposta:
                return risposta.status, json.load(risposta)
        except urllib.error.HTTPError as errore:
            return errore.code, json.load(errore)


@lru_cache(maxsize=1)
def avvia() -> FintoPayPal:
    cartella = Path(tempfile.mkdtemp(prefix="finto-paypal-"))
    certificato, chiave = cartella / "cert.pem", cartella / "chiave.pem"
    subprocess.run(
        ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", f"/CN={API}",
         "-addext", f"subjectAltName=DNS:{API},DNS:{SITO}", "-keyout", str(chiave), "-out", str(certificato)],
        check=True, capture_output=True,
    )
    return FintoPayPal(certificato, chiave)


def regole_del_browser() -> list[str]:
    """Come in ambiente.py, piu' la pagina di pagamento finta. Tutto il resto non si risolve."""
    regole = (f"MAP {SITO} 127.0.0.1:{avvia().server_address[1]}, "
              f"MAP {urlsplit(SITO_FINTO).hostname} 127.0.0.1:{PORTA_SITO}, MAP * ~NOTFOUND, EXCLUDE 127.0.0.1")
    # Il certificato finto non e' firmato da nessuno: il browser puo' raggiungere solo questo computer.
    return [f"--host-resolver-rules={regole}", "--ignore-certificate-errors"]


@pytest.fixture(scope="session")
def chromium(sito_finto):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch(args=regole_del_browser())
        yield browser
        browser.close()


@pytest.fixture
def paypal(nav):
    """Finto PayPal funzionante, raggiungibile dal contesto della prova."""
    finto = avvia()
    finto.guasto, finto.attesa = "", 0.0
    apri_a_paypal(nav.contesto)
    yield finto
    finto.guasto, finto.attesa = "", 0.0


def apri_a_paypal(contesto) -> None:
    contesto.route(re.compile(rf"^https://{re.escape(SITO)}/"), lambda rotta: rotta.continue_())


def dai_profilo_fiscale(db, cantina: dict) -> None:
    db.execute(
        """UPDATE wineries SET vat=%s, sdi='ABC1234', billing_address='Via delle Prove 1', city='Benevento',
           billing_cap='82100', province='BN', billing_country='IT' WHERE id=%s""", (PARTITA_IVA, cantina["cantina_id"]))


def dai_dati_fattura(db, account: dict) -> None:
    db.execute(
        """INSERT INTO billing_profiles (user_id, customer_type, country, name, vat_number, sdi, address, postcode, city, province)
           VALUES (%s,'company','IT',%s,%s,'ABC1234','Via delle Prove 1','82100','Benevento','BN')""",
        (account["id"], f"Ditta Prova {account['codice']}", PARTITA_IVA))


def entra(nav, account: dict) -> None:
    nav.entra(account["email"], account["parola"])
    nav.page.wait_for_url(re.compile("/(app|studio)"))


def ordini(db, account: dict) -> list[dict]:
    return db.execute("SELECT * FROM orders WHERE user_id=%s ORDER BY id", (account["id"],)).fetchall()


def saldo(db, account: dict, tipo: str) -> int:
    return db.execute("SELECT COALESCE(sum(delta),0) AS n FROM available_credit_ledger WHERE user_id=%s AND credit_type=%s",
                      (account["id"], tipo)).fetchone()["n"]


def accrediti(db, numero: int) -> list[tuple]:
    righe = db.execute("SELECT credit_type, delta FROM credit_ledger WHERE ref_table='orders' AND ref_id=%s", (numero,)).fetchall()
    return [(r["credit_type"], r["delta"]) for r in righe]


def due_clic_lenti(page, pulsante) -> None:
    """Due clic a tre decimi di secondo, mentre la prima richiesta e' ancora in corso."""
    pulsante.scroll_into_view_if_needed()
    riquadro = pulsante.bounding_box()
    punto = riquadro["x"] + riquadro["width"] / 2, riquadro["y"] + riquadro["height"] / 2
    page.mouse.click(*punto)
    page.wait_for_timeout(300)
    page.mouse.click(*punto)


def su_paypal(page, totale: str) -> None:
    expect(page).to_have_url(re.compile(rf"^https://{re.escape(SITO)}/checkoutnow"))
    expect(page.get_by_text(f"Totale {totale} EUR", exact=True)).to_be_visible()


def fatture(posta, numero: int, attese: int = 1) -> list:
    """Messaggi all'ufficio per un ordine; con zero attese aspetta un poco che non arrivi nulla."""
    def trovate():
        return [m for m in posta.per(UFFICIO) if f"ordine {numero} -" in m["Subject"]]

    scadenza = time.monotonic() + (10 if attese else 1)
    while time.monotonic() < scadenza and len(trovate()) < max(attese, 1):
        time.sleep(0.1)
    assert len(trovate()) == attese, f"messaggi all'ufficio per l'ordine {numero}: {len(trovate())}"
    return trovate()


def testo_xml(messaggio) -> str:
    allegati = list(messaggio.iter_attachments())
    assert len(allegati) == 1 and allegati[0].get_filename().startswith("TEST-NON-IMPORTARE-")
    return allegati[0].get_payload(decode=True).decode()
