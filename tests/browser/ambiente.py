"""Ambiente delle prove con il browser: database, finta posta, app e registro.

Si carica con ``pytest -c tests/browser/pytest.ini -p ambiente`` e PYTHONPATH su
questa cartella. Gira solo in GitHub Actions: richiede PostgreSQL locale e il
gruppo di sistema senza uscita di rete creato dal workflow.
"""
from __future__ import annotations

import importlib
import importlib.util
import json
import os
import re
import secrets
import subprocess
import sys
import threading
import time
import urllib.request
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

import psycopg
import pytest
from finto_smtp import FintoSmtp
from g8_motori import adatta_permessi, avvia, controlla_motore, file_esiti, motore_scelto, opzioni_vista
from passlib.hash import pbkdf2_sha256
from playwright.sync_api import expect, sync_playwright
from psycopg.rows import dict_row

RADICE = Path(__file__).resolve().parents[2]
QUI = Path(__file__).resolve().parent
USCITA = Path(os.environ.get("PROVE_USCITA", RADICE / "prove-uscita")).resolve()
MOTORE = motore_scelto()
PORTA = 8000
BASE = f"http://127.0.0.1:{PORTA}"
# Unico sito "esterno" raggiungibile dal browser: e' un server locale finto.
SITO_FINTO = "http://listino.example.test"
PORTA_SITO = 8100
VINO = "Falanghina Colle Alto"
VISTE = {
    "telefono-390": {"viewport": {"width": 390, "height": 844}, "is_mobile": True, "has_touch": True},
    "desktop": {"viewport": {"width": 1366, "height": 900}},
}

# Migrazioni vere, nell'ordine richiesto dalle loro dipendenze. Restano fuori
# quelle che accettano solo il nome del database di staging o di produzione
# (AI, smartcard, pass dei moduli) e Shield, spento per default: queste aree non le usano.
MIGRAZIONI = (
    "unified_invitations", "invitation_lifecycle", "invitation_acceptance_hardening",
    "collaboration_access_hardening", "email_verification", "email_verification_enforcement",
    "login_rate_limit", "winery_fiscal_profile", "legal_ai_compliance",
    "legal_acceptance_constraints", "sell_ready_legal_documents", "terms_single_reference_qr",
    "terms_registration_version", "legal_privacy_accessibility", "terms_commercial_wine",
    "privacy_requests", "annual_wine_packages", "orders_payment_environment",
    "paypal_capture_reservation", "paypal_webhook_events", "order_invoice_handoff",
    "vertical_modules_base", "vertical_editors", "vertical_operations",
    "wine_compliance_replays", "gs1_print", "wine_ingredient_position",
)

def particolari_area(nome: str):
    """Valore scritto in ``area_<AREA>.py``, facoltativo: migrazioni e variabili che servono solo a un'area."""
    area = os.environ.get("AREA", "")
    if not area or importlib.util.find_spec(f"area_{area}") is None:
        return None
    return getattr(importlib.import_module(f"area_{area}"), nome, None)


expect.set_options(timeout=10_000)

# Annota ogni clic vero dell'utente: testo esatto, pagina, destinazione e posizione, cioe' i tag che
# lo contengono con id e classi, dal piu' esterno, senza numeri d'ordine: cosi' una riga in piu' non la cambia. Passa dalla
# console, che arriva anche quando il clic cambia subito pagina.
SEGNO_CLIC = "prove-clic:"
SPIA_DEI_CLIC = """
document.addEventListener('click', evento => {
  if (!evento.isTrusted) return;
  const e = evento.target.closest('button, a[href], input[type=submit], summary');
  if (!e) return;
  const testo = (e.getAttribute('aria-label') || e.innerText || e.value || '').replace(/\\s+/g, ' ').trim();
  let metodo = '', url = '';
  // Gli attributi e non le proprieta': un campo di nome "action" o "method" copre quelle del modulo.
  const assoluto = a => a ? new URL(a, document.baseURI).href : document.URL;
  if (e.matches('a')) { metodo = 'GET'; url = e.href; }
  else if (e.form && e.type === 'submit') {
    metodo = (e.getAttribute('formmethod') || e.form.getAttribute('method') || 'get').toUpperCase();
    url = assoluto(e.hasAttribute('formaction') ? e.getAttribute('formaction') : e.form.getAttribute('action'));
  }
  const posizione = [];
  for (let n = e; n && n !== document.body && n !== document.documentElement; n = n.parentElement)
    posizione.unshift({tag: n.localName, id: n.getAttribute('id') || '', classi: [...n.classList]});
  console.debug('SEGNO' + JSON.stringify({testo, metodo, url, pagina: location.href, posizione}));
}, true);
""".replace("SEGNO", SEGNO_CLIC)


def percorso(url: str) -> str:
    """Percorso senza query, con "…" al posto di numeri, slug e codici."""
    parti = urlsplit(url).path.split("/")
    prima = [""] + parti[:-1]
    return "/".join("…" if re.fullmatch(r"\d+|[\w-]{24,}", p) or (p and a in ("e", "d", "preview")) else p
                    for a, p in zip(prima, parti))


def dominio(url: str) -> str:
    sito = urlsplit(url).netloc
    return "" if sito == urlsplit(BASE).netloc else sito


def mascherata(coppie) -> list[list[str]]:
    """Le coppie di una query, con "…" al posto di numeri e codici, come nel percorso."""
    return [[k, "…" if re.fullmatch(r"\d+|[\w-]{24,}", v) else v] for k, v in coppie]


class Registro:
    """Una riga per ogni elemento premuto e per l'effetto controllato."""

    def __init__(self) -> None:
        self.righe: list[dict] = []

    @contextmanager
    def controllo(self, pagina: str, elemento: str, atteso: str, *, vista: str, prova: str, ruolo: str = "cantina",
                  destinazione: str = "", clic: list | None = None, risposte: list | None = None):
        clic, risposte = [] if clic is None else clic, [] if risposte is None else risposte
        inizio, prima = len(clic), len(risposte)
        riga = {"pagina": pagina, "elemento": elemento, "ruolo": ruolo, "vista": vista,
                "prova": prova, "atteso": atteso, "esito": "fallita", "ottenuto": "",
                # "destinazione" e' il testo della matrice, scritto nella prova solo dove serve a distinguere
                # due voci uguali; "destinazione_reale" e "pulsante" sono osservati nel browser.
                "destinazione": destinazione, "pulsante": "", "destinazione_reale": "", "premuti": [],
                # Che cosa ha risposto l'app durante il controllo: distingue un'azione riuscita da una rifiutata.
                "risposte": []}
        self.righe.append(riga)
        try:
            yield riga
        except BaseException as errore:
            riga["ottenuto"] = str(errore).strip()[:1500] or type(errore).__name__
            raise
        finally:
            riga["premuti"], riga["risposte"] = clic[inizio:], risposte[prima:]
            if riga["premuti"]:
                riga["pulsante"], riga["destinazione_reale"] = (riga["premuti"][-1][k] for k in ("pulsante", "destinazione"))
        riga["esito"] = "riuscita"
        riga["ottenuto"] = riga["ottenuto"] or "come atteso"


REGISTRO = Registro()


def pytest_configure(config):
    config.addinivalue_line("markers", "area(nome): area dell'app coperta dalla prova")
    USCITA.mkdir(parents=True, exist_ok=True)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item, call):
    rapporto = yield
    setattr(item, f"esito_{rapporto.when}", rapporto)
    return rapporto


def pytest_sessionfinish(session, exitstatus):
    (USCITA / file_esiti(MOTORE)).write_text(
        json.dumps({"commit": os.environ.get("GITHUB_SHA", ""), "uscita_pytest": int(exitstatus), "motore": MOTORE,
                    "schema": "schema di prova, non quello di produzione",
                    "controlli": REGISTRO.righe}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


@pytest.fixture(scope="session")
def dsn():
    indirizzo = os.environ["PROVE_DATABASE_URL"]
    parti = urlsplit(indirizzo)
    if parti.hostname != "127.0.0.1" or not parti.path.startswith("/qrfacile_test_"):
        pytest.exit("Le prove usano solo un database locale qrfacile_test_*", returncode=3)
    with psycopg.connect(indirizzo, autocommit=True) as db:
        db.execute((QUI / "schema_base_di_prova.sql").read_text(encoding="utf-8"))
        for nome in (*MIGRAZIONI, *(particolari_area("MIGRAZIONI") or ())):
            try:
                db.execute((RADICE / "sql" / f"2026_{nome}.sql").read_text(encoding="utf-8"))
            except psycopg.Error as errore:
                pytest.exit(f"Migrazione {nome} non applicabile allo schema di prova: {errore}", returncode=3)
    return indirizzo


@pytest.fixture
def db(dsn):
    with psycopg.connect(dsn, autocommit=True, row_factory=dict_row) as connessione:
        yield connessione


@pytest.fixture(scope="session")
def posta(tmp_path_factory):
    cartella = tmp_path_factory.mktemp("tls")
    certificato, chiave = cartella / "cert.pem", cartella / "chiave.pem"
    subprocess.run(
        ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", "/CN=127.0.0.1",
         "-addext", "subjectAltName=IP:127.0.0.1", "-keyout", str(chiave), "-out", str(certificato)],
        check=True, capture_output=True,
    )
    certificato.chmod(0o644)
    cartella.chmod(0o755)
    server = FintoSmtp(str(certificato), str(chiave), ("prove", secrets.token_urlsafe(18)))
    server.certificato = str(certificato)
    yield server
    server.shutdown()
    server.server_close()


@pytest.fixture(scope="session")
def app(dsn, posta):
    """Avvia uvicorn in un gruppo di sistema che puo' usare solo la rete locale."""
    gruppo = os.environ["PROVE_GRUPPO_SENZA_RETE"]
    carichi = USCITA.parent / "prove-uploads"
    carichi.mkdir(parents=True, exist_ok=True)
    variabili = {
        "PATH": os.environ["PATH"],
        "PYTHONUNBUFFERED": "1",
        "APP_ENV": "test",
        "APP_ROOT": str(RADICE),
        "UPLOADS_DIR": str(carichi),
        "TEMPLATES_DIR": str(RADICE / "templates"),
        "STATIC_DIR": str(RADICE / "static"),
        "APP_BASE_URL": BASE,
        "DATABASE_URL": dsn,
        "CSRF_SECRET": secrets.token_urlsafe(32),
        "SMTP_HOST": "127.0.0.1",
        "SMTP_PORT": str(posta.porta),
        "SMTP_USER": posta.credenziali[0],
        "SMTP_PASS": posta.credenziali[1],
        "SMTP_FROM": "prove@example.invalid",
        # L'app si fida solo del certificato del finto SMTP: nessun HTTPS vero.
        "SSL_CERT_FILE": posta.certificato,
        "PAYPAL_MODE": "sandbox",
    }
    # Un'area aggiunge variabili (per esempio un finto PayPal locale) ma non cambia quelle di base.
    aggiunte = particolari_area("VARIABILI") or {}
    assert not set(aggiunte) & set(variabili), "un'area non puo' cambiare le variabili di base"
    variabili |= aggiunte
    registro_app = (USCITA / "app.log").open("wb")
    processo = subprocess.Popen(
        ["sudo", "-n", "setpriv", f"--reuid={os.getuid()}", f"--regid={gruppo}", "--clear-groups", "env", "-i",
         *(f"{nome}={valore}" for nome, valore in variabili.items()),
         sys.executable, "-m", "uvicorn", "qrfacile_app.main:app", "--host", "127.0.0.1", "--port", str(PORTA)],
        cwd=RADICE, stdout=registro_app, stderr=subprocess.STDOUT,
    )
    try:
        for _ in range(60):
            if processo.poll() is not None:
                break
            try:
                with urllib.request.urlopen(f"{BASE}/healthz", timeout=2) as risposta:
                    if risposta.status == 200:
                        break
            except OSError:
                time.sleep(0.5)
        else:
            pytest.exit("L'app non risponde su /healthz: vedi app.log", returncode=3)
        if processo.poll() is not None:
            pytest.exit("L'app si e' chiusa all'avvio: vedi app.log", returncode=3)
        yield carichi
    finally:
        # sudo e' di root: si ferma l'app avviata qui, che gira con l'utente della CI.
        subprocess.run(["pkill", "-TERM", "-u", str(os.getuid()), "-f", "uvicorn qrfacile_app.main:app"], check=False)
        try:
            processo.wait(timeout=15)
        except subprocess.TimeoutExpired:
            pass
        registro_app.close()


@pytest.fixture(scope="session")
def sito_finto():
    """Pagina di destinazione dei QR Link, servita in locale."""
    class Pagina(BaseHTTPRequestHandler):
        def do_GET(self):
            corpo = f"<!doctype html><title>Listino</title><link rel=icon href='data:,'><h1>Listino {self.path}</h1>".encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(corpo)))
            self.end_headers()
            self.wfile.write(corpo)

        def log_message(self, *_args):
            return

    server = ThreadingHTTPServer(("127.0.0.1", PORTA_SITO), Pagina)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield SITO_FINTO
    server.shutdown()
    server.server_close()


@pytest.fixture(scope="session")
def chromium(sito_finto):
    """Il browser delle prove: nonostante il nome, che alcune aree ridefiniscono, e' quello scelto con PROVE_MOTORE."""
    # Le regole DNS coprono anche i reindirizzamenti, che le rotte di Playwright non vedono.
    regole = f"MAP {urlsplit(SITO_FINTO).hostname} 127.0.0.1:{PORTA_SITO}, MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"
    with sync_playwright() as p:
        browser = avvia(p, MOTORE, regole)
        yield browser
        browser.close()


@pytest.fixture(params=list(VISTE))
def vista(request):
    return request.param


class Navigazione:
    """Contesto del browser con controllo di console, rete esterna e finestre."""

    def __init__(self, browser, vista: str, prova: str):
        self.vista, self.prova = vista, prova
        self.browser = browser
        self.problemi: list[str] = []
        self.finestre: list[tuple[str, str]] = []
        self.ammessi: list[str] = []
        self.clic: list[dict] = []
        self.risposte: list[dict] = []
        self.contesti = []
        self.contesto = self.nuovo_contesto()
        self.page = self.contesto.new_page()

    def nuovo_contesto(self):
        controlla_motore(self.browser, MOTORE)
        contesto = self.browser.new_context(locale="it-IT", base_url=BASE, accept_downloads=True,
                                            **opzioni_vista(VISTE[self.vista], MOTORE))
        adatta_permessi(contesto, MOTORE)
        contesto.route(re.compile(r"^https?://(?!127\.0\.0\.1:8000/|listino\.example\.test/)"), self._esterna)
        contesto.add_init_script(SPIA_DEI_CLIC)
        contesto.on("page", self._ascolta)
        contesto.on("response", self._risposta)
        contesto.tracing.start(screenshots=True, snapshots=True)
        self.contesti.append(contesto)
        return contesto

    def _esterna(self, route):
        self.problemi.append(f"richiesta esterna bloccata: {route.request.url}")
        route.abort()

    def _ascolta(self, page):
        page.on("console", lambda m: self._console(page, m))
        page.on("pageerror", lambda e: self.problemi.append(f"errore JavaScript su {page.url}: {e}"))
        page.on("response", lambda r: self.problemi.append(f"risposta {r.status}: {r.url}") if r.status >= 500 else None)
        page.on("requestfailed", self._non_riuscita)
        if MOTORE == "firefox":  # Chromium e WebKit scrivono in console le risorse negate o assenti; Firefox no.
            page.on("response", lambda r: self.problemi.append(f"console su {page.url}: risposta {r.status}: {r.url}")
                    if 400 <= r.status < 500 else None)
        page.on("dialog", self._finestra)

    def _risposta(self, risposta):
        """Annota pagine e richieste degli script; di un reindirizzamento tiene il percorso e i soli nomi dei parametri."""
        richiesta = risposta.request
        if not risposta.url.startswith(BASE + "/") or richiesta.resource_type not in ("document", "xhr", "fetch"):
            return
        verso = risposta.headers.get("location", "") if 300 <= risposta.status < 400 else ""
        nomi = "&".join(k for k, _ in parse_qsl(urlsplit(verso).query, keep_blank_values=True))
        self.risposte.append({"richiesta": f"{richiesta.method} {percorso(risposta.url)}", "stato": risposta.status,
                              "verso": percorso(verso) + (f"?{nomi}" if nomi else "") if verso else ""})

    def _console(self, page, messaggio):
        if messaggio.type == "error":
            self.problemi.append(f"console su {page.url}: {messaggio.text}")
        elif messaggio.text.startswith(SEGNO_CLIC):
            dati = json.loads(messaggio.text.removeprefix(SEGNO_CLIC))
            destinazione = f"{dati['metodo']} {percorso(dati['url'])}" if dati["metodo"] else ""
            url = urlsplit(dati["url"])
            self.clic.append({"pulsante": dati["testo"], "destinazione": destinazione, "pagina": percorso(dati["pagina"]),
                              # "dominio" della destinazione e "sito" della pagina sono vuoti quando e' l'app
                              "schema": url.scheme, "dominio": dominio(dati["url"]), "sito": dominio(dati["pagina"]),
                              "query": mascherata(parse_qsl(url.query, keep_blank_values=True)), "ancora": url.fragment,
                              "posizione": dati["posizione"]})

    def _non_riuscita(self, richiesta):
        if not richiesta.url.startswith((BASE, SITO_FINTO, "data:", "blob:")):
            self.problemi.append(f"richiesta esterna non riuscita: {richiesta.url}")

    def _finestra(self, dialogo):
        self.finestre.append((dialogo.type, dialogo.message))
        dialogo.accept()

    def ammetti(self, testo: str) -> None:
        """Errore di console previsto dalla prova (per esempio una pagina 404 voluta)."""
        self.ammessi.append(testo)

    def imprevisti(self) -> list[str]:
        return [p for p in self.problemi if not any(a in p for a in self.ammessi)]

    def controllo(self, pagina: str, elemento: str, atteso: str, ruolo: str = "cantina", destinazione: str = ""):
        """``elemento`` e' il testo esatto del pulsante premuto; il caso provato va in ``atteso``."""
        return REGISTRO.controllo(pagina, elemento, atteso, vista=self.vista, prova=self.prova, ruolo=ruolo,
                                  destinazione=destinazione, clic=self.clic, risposte=self.risposte)

    def entra(self, email: str, parola: str, page=None) -> None:
        page = page or self.page
        # Con una sessione aperta /login porta all'area di chi e' gia' entrato: qui entra una persona precisa.
        page.context.clear_cookies(name="session_token")
        page.goto("/login")
        page.get_by_label("Email", exact=True).fill(email)
        page.get_by_label("Password", exact=True).fill(parola)
        page.get_by_role("button", name="Entra", exact=True).click()

    def altro_accesso(self, account: dict):
        """Seconda persona, in un contesto separato, gia' entrata."""
        page = self.nuovo_contesto().new_page()
        self.entra(account["email"], account["parola"], page)
        expect(page).to_have_url(re.compile("/(app|studio)"))
        return page

    def chiudi(self, fallita: bool) -> None:
        for numero, contesto in enumerate(self.contesti):
            base = USCITA / "fallimenti" / f"{self.prova}-{numero}"
            if fallita:
                base.parent.mkdir(exist_ok=True)
                for indice, page in enumerate(contesto.pages):
                    try:
                        page.screenshot(path=f"{base}-{indice}.png", full_page=True, timeout=10_000)
                    except Exception as errore:  # la schermata non deve coprire il vero errore
                        print("schermata non riuscita:", errore)
                contesto.tracing.stop(path=f"{base}-trace.zip")
            else:
                contesto.tracing.stop()
            contesto.close()


@pytest.fixture
def nav(app, chromium, vista, request):
    prova = re.sub(r"[^A-Za-z0-9_-]+", "-", request.node.name).strip("-")
    navigazione = Navigazione(chromium, vista, prova)
    yield navigazione
    esito = getattr(request.node, "esito_call", None)
    problemi = navigazione.imprevisti()
    navigazione.chiudi(fallita=bool(problemi) or esito is None or esito.failed)
    with navigazione.controllo("tutte le pagine aperte", "console e rete", "nessun errore e nessuna richiesta esterna"):
        assert not problemi, "\n".join(problemi)


def crea_account(db, ruolo: str) -> dict:
    codice, parola, adesso = secrets.token_hex(5), secrets.token_urlsafe(16), int(time.time())
    email = f"{ruolo}-{codice}@example.test"
    utente = db.execute(
        "INSERT INTO users (email, pass_hash, role, created_at, email_verified) VALUES (%s,%s,%s,%s,1) RETURNING id",
        (email, pbkdf2_sha256.hash(parola), ruolo, adesso),
    ).fetchone()["id"]
    # Un trigger azzera la verifica dei nuovi studi: qui si simula la verifica gia' fatta.
    db.execute("UPDATE users SET email_verified=1 WHERE id=%s", (utente,))
    return {"id": utente, "email": email, "parola": parola, "codice": codice}


@pytest.fixture
def cantina(db):
    """Cantina inventata gia' verificata, con i 3 crediti iniziali."""
    account, adesso = crea_account(db, "winery"), int(time.time())
    nome = f"Cantina Colle {account['codice']}"
    cantina_id = db.execute(
        "INSERT INTO wineries (owner_user_id, name, created_at) VALUES (%s,%s,%s) RETURNING id",
        (account["id"], nome, adesso),
    ).fetchone()["id"]
    db.execute(
        """INSERT INTO credit_ledger (user_id, credit_type, delta, reason, ref_table, ref_id, created_at)
           VALUES (%s,'wine',3,'seed','users',%s,%s)""", (account["id"], account["id"], adesso),
    )
    return {**account, "cantina_id": cantina_id, "nome": nome}


@pytest.fixture
def nuovo_studio(db):
    def crea() -> dict:
        account = crea_account(db, "studio")
        nome = f"Studio Segno {account['codice']}"
        db.execute("INSERT INTO studios (user_id, company_name, created_at) VALUES (%s,%s,%s)",
                   (account["id"], nome, int(time.time())))
        return {**account, "nome": nome}
    return crea


@pytest.fixture
def bozza(db, cantina):
    """Lotto vuoto inserito nel database, per le prove che partono da una bozza."""
    adesso = int(time.time())
    slug = f"PROVA{cantina['id']:05d}"
    qr = db.execute(
        """INSERT INTO qr_items (owner_user_id, winery_id, qr_type, status, slug, title, has_back, public_path, created_at, updated_at)
           VALUES (%s,%s,'cantina','bozza',%s,%s,1,%s,%s,%s) RETURNING id""",
        (cantina["id"], cantina["cantina_id"], slug, VINO, f"/e/{slug}", adesso, adesso),
    ).fetchone()["id"]
    return db.execute(
        """INSERT INTO qr_wines (qr_item_id, winery_id, wine_name, vintage, lot, alcohol, volume_ml, expires_at, created_at, updated_at)
           VALUES (%s,%s,%s,'2025','L01','13,5',750,%s,%s,%s) RETURNING id""",
        (qr, cantina["cantina_id"], VINO, adesso + 10 * 365 * 86400, adesso, adesso),
    ).fetchone()["id"]


@pytest.fixture
def vino_completo(db, bozza):
    """La stessa bozza con tutti i dati obbligatori gia' salvati, da pubblicare."""
    db.execute("INSERT INTO wine_ingredients (wine_id, ingredient_id) SELECT %s, id FROM ingredients_master WHERE name='Uva'", (bozza,))
    db.execute("INSERT INTO wine_allergens (wine_id, custom_text) VALUES (%s,'Solfiti')", (bozza,))
    db.execute("INSERT INTO wine_nutrition (wine_id, energy_kj, energy_kcal) VALUES (%s,312,75)", (bozza,))
    db.execute("INSERT INTO wine_recycle_items (wine_id, component, product, code) VALUES (%s,'bottle','Vetro verde','GL 71')", (bozza,))
    return bozza
