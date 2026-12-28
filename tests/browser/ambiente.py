"""Ambiente delle prove con il browser: database, finta posta, app e registro.

Si carica con ``pytest -c tests/browser/pytest.ini -p ambiente`` e PYTHONPATH su
questa cartella. Gira solo in GitHub Actions: richiede PostgreSQL locale e il
gruppo di sistema senza uscita di rete creato dal workflow.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import subprocess
import sys
import time
import urllib.request
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

import psycopg
import pytest
from finto_smtp import FintoSmtp
from passlib.hash import pbkdf2_sha256
from playwright.sync_api import expect, sync_playwright
from psycopg.rows import dict_row

RADICE = Path(__file__).resolve().parents[2]
QUI = Path(__file__).resolve().parent
USCITA = Path(os.environ.get("PROVE_USCITA", RADICE / "prove-uscita")).resolve()
PORTA = 8000
BASE = f"http://127.0.0.1:{PORTA}"
VISTE = {
    "telefono-390": {"viewport": {"width": 390, "height": 844}, "is_mobile": True, "has_touch": True},
    "desktop": {"viewport": {"width": 1366, "height": 900}},
}

# Migrazioni vere, nell'ordine richiesto dalle loro dipendenze. Restano fuori
# quelle che accettano solo il nome del database di staging o di produzione
# (AI, smartcard, pass dei moduli) e i moduli spenti: le aree 1 e 2 non le usano.
MIGRAZIONI = (
    "unified_invitations", "invitation_lifecycle", "invitation_acceptance_hardening",
    "collaboration_access_hardening", "email_verification", "email_verification_enforcement",
    "login_rate_limit", "winery_fiscal_profile", "legal_ai_compliance",
    "legal_acceptance_constraints", "sell_ready_legal_documents", "terms_single_reference_qr",
    "terms_registration_version", "legal_privacy_accessibility", "terms_commercial_wine",
    "privacy_requests", "annual_wine_packages", "orders_payment_environment",
    "paypal_capture_reservation", "paypal_webhook_events", "order_invoice_handoff",
    "vertical_modules_base", "vertical_editors", "vertical_operations",
    "wine_compliance_replays", "gs1_print",
)

expect.set_options(timeout=10_000)


class Registro:
    """Una riga per ogni elemento premuto e per l'effetto controllato."""

    def __init__(self) -> None:
        self.righe: list[dict] = []

    @contextmanager
    def controllo(self, pagina: str, elemento: str, atteso: str, *, vista: str, prova: str, ruolo: str = "cantina"):
        riga = {"pagina": pagina, "elemento": elemento, "ruolo": ruolo, "vista": vista,
                "prova": prova, "atteso": atteso, "esito": "fallita", "ottenuto": ""}
        self.righe.append(riga)
        try:
            yield riga
        except BaseException as errore:
            riga["ottenuto"] = str(errore).strip()[:1500] or type(errore).__name__
            raise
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
    (USCITA / "results.json").write_text(
        json.dumps({"commit": os.environ.get("GITHUB_SHA", ""), "uscita_pytest": int(exitstatus),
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
        for nome in MIGRAZIONI:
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
def chromium():
    with sync_playwright() as p:
        browser = p.chromium.launch()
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
        self.contesti = []
        self.contesto = self.nuovo_contesto()
        self.page = self.contesto.new_page()

    def nuovo_contesto(self):
        contesto = self.browser.new_context(locale="it-IT", base_url=BASE, accept_downloads=True, **VISTE[self.vista])
        contesto.route(re.compile(r"^https?://(?!127\.0\.0\.1:8000/)"), self._esterna)
        contesto.on("page", self._ascolta)
        contesto.tracing.start(screenshots=True, snapshots=True)
        self.contesti.append(contesto)
        return contesto

    def _esterna(self, route):
        self.problemi.append(f"richiesta esterna bloccata: {route.request.url}")
        route.abort()

    def _ascolta(self, page):
        page.on("console", lambda m: self.problemi.append(f"console su {page.url}: {m.text}") if m.type == "error" else None)
        page.on("pageerror", lambda e: self.problemi.append(f"errore JavaScript su {page.url}: {e}"))
        page.on("response", lambda r: self.problemi.append(f"risposta {r.status}: {r.url}") if r.status >= 500 else None)
        page.on("dialog", self._finestra)

    def _finestra(self, dialogo):
        self.finestre.append((dialogo.type, dialogo.message))
        dialogo.accept()

    def ammetti(self, testo: str) -> None:
        """Errore di console previsto dalla prova (per esempio una pagina 404 voluta)."""
        self.ammessi.append(testo)

    def controllo(self, pagina: str, elemento: str, atteso: str, ruolo: str = "cantina"):
        return REGISTRO.controllo(pagina, elemento, atteso, vista=self.vista, prova=self.prova, ruolo=ruolo)

    def entra(self, email: str, parola: str) -> None:
        self.page.goto("/login")
        self.page.get_by_label("Email", exact=True).fill(email)
        self.page.get_by_label("Password", exact=True).fill(parola)
        self.page.get_by_role("button", name="Entra", exact=True).click()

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
    problemi = [p for p in navigazione.problemi if not any(a in p for a in navigazione.ammessi)]
    navigazione.chiudi(fallita=bool(problemi) or esito is None or esito.failed)
    with navigazione.controllo("tutte le pagine aperte", "console e rete", "nessun errore e nessuna richiesta esterna"):
        assert not problemi, "\n".join(problemi)


@pytest.fixture
def cantina(db):
    """Cantina inventata gia' verificata, con i 3 crediti iniziali."""
    codice, parola, adesso = secrets.token_hex(5), secrets.token_urlsafe(16), int(time.time())
    email = f"cantina-{codice}@example.test"
    utente = db.execute(
        """INSERT INTO users (email, pass_hash, role, created_at, email_verified, email_verification_required)
           VALUES (%s,%s,'winery',%s,1,TRUE) RETURNING id""",
        (email, pbkdf2_sha256.hash(parola), adesso),
    ).fetchone()["id"]
    cantina_id = db.execute(
        "INSERT INTO wineries (owner_user_id, name, created_at) VALUES (%s,%s,%s) RETURNING id",
        (utente, f"Cantina Colle {codice}", adesso),
    ).fetchone()["id"]
    db.execute(
        """INSERT INTO credit_ledger (user_id, credit_type, delta, reason, ref_table, ref_id, created_at)
           VALUES (%s,'wine',3,'seed','users',%s,%s)""", (utente, utente, adesso),
    )
    return {"id": utente, "email": email, "parola": parola, "cantina_id": cantina_id,
            "nome": f"Cantina Colle {codice}"}
