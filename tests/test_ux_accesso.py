"""Registrazione, verifica email e login: nessun dato perso, esito sempre visibile.

Nessuna email reale: lo SMTP è sempre finto.
"""
from __future__ import annotations

import base64
import json
import secrets
from contextlib import contextmanager
from html.parser import HTMLParser
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import psycopg
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from psycopg import sql

from qrfacile_app import auth_routes, email_verification_ui, studio_register_routes, winery_register_routes
from qrfacile_app.legal_core import REQUIRED_LEGAL_DOCUMENTS
from qrfacile_app.services import email_verification, transactional_email

PAROLA = secrets.token_urlsafe(18)
HOSTILE = "\"><script>alert('x')</script>"
CONSENSI = {
    "terms_accepted": REQUIRED_LEGAL_DOCUMENTS["terms"],
    "privacy_acknowledged": REQUIRED_LEGAL_DOCUMENTS["privacy"],
}
CANTINA = {
    "email": "nuova@cantina.example", "password": PAROLA, "password_confirm": PAROLA,
    "name": "Cantina Prova", "phone": "0824 123", "invite": "", "next": "", **CONSENSI,
}
FISCALI = {
    "vat": "01234567897", "sdi": "ABC1234", "billing_address": "Via Roma 1",
    "city": "Benevento", "billing_cap": "82100", "province": "BN",
}
STUDIO = {
    "email": "nuovo@studio.example", "password": PAROLA, "password_confirm": PAROLA,
    "company_name": "Studio Prova", "vat": "IT01234567897", "sdi": "ABC1234", "pec": "studio@pec.example",
    "contact_name": "Ada Neri", "contact_phone": "0824 456", "billing_address": "Via Po 2",
    "billing_city": "Torino", "billing_cap": "10100", "billing_province": "TO",
    "invite": "", "next": "", **CONSENSI,
}
MODULI = [("/register-winery", CANTINA, "name"), ("/register-studio", STUDIO, "company_name")]


class Pagina(HTMLParser):
    def __init__(self, testo):
        super().__init__()
        self.testo, self.campi, self.nel_modulo, self.etichette = testo, {}, set(), set()
        self.id, self.titoli, self.link = {}, 0, {}
        self._modulo = False
        self._aperti = []
        self.feed(testo)

    def handle_starttag(self, tag, attrs):
        dati = dict(attrs)
        if tag == "form":
            self._modulo = True
        if tag == "label" and dati.get("for"):
            self.etichette.add(dati["for"])
        if tag == "h1":
            self.titoli += 1
        if tag == "input" and dati.get("name"):
            self.campi[dati["name"]] = dati
            if self._modulo:
                self.nel_modulo.add(dati["name"])
        if tag not in {"input", "br", "img", "meta", "link", "hr"}:
            self._aperti.append((tag, dati))
        if dati.get("id"):
            self.id[dati["id"]] = ""

    def handle_endtag(self, tag):
        if tag == "form":
            self._modulo = False
        while self._aperti:
            if self._aperti.pop()[0] == tag:
                break

    def handle_data(self, data):
        for tag, dati in self._aperti:
            if dati.get("id") in self.id:
                self.id[dati["id"]] += data
            if tag == "a":
                self.link[dati.get("href")] = self.link.get(dati.get("href"), "") + data.strip()

    def errore_di(self, nome):
        campo = self.campi[nome]
        assert campo.get("aria-invalid") == "true", campo
        return self.id[campo["aria-describedby"]]


def _browser():
    from qrfacile_app.main import app

    return TestClient(app, base_url="https://testserver", follow_redirects=False)


@pytest.fixture
def browser(monkeypatch):
    def niente_database():
        raise AssertionError("questa prova non deve usare il database")

    for modulo in (winery_register_routes, studio_register_routes):
        monkeypatch.setattr(modulo, "pg", niente_database)
        monkeypatch.setattr(modulo, "create_verification", lambda **k: None)
    return _browser()


def _invia(browser, percorso, dati):
    risposta = browser.post(percorso, data=dati)
    assert risposta.status_code == 303, risposta.text[:300]
    arrivo = risposta.headers["location"]
    assert arrivo.startswith(percorso + "?"), arrivo
    assert dati["password"] not in str(risposta.headers)
    return risposta, Pagina(browser.get(arrivo).text)


# --- voce 8: modulo rimostrato compilato ---------------------------------------


@pytest.mark.parametrize("percorso,dati,nome", MODULI)
def test_un_errore_rimostra_i_valori_scritti_ma_mai_la_password(browser, percorso, dati, nome):
    risposta, pagina = _invia(browser, percorso, {**dati, "password_confirm": PAROLA + "x"})
    for campo, valore in dati.items():
        if campo in {"password", "password_confirm", "invite", "next", *CONSENSI}:
            continue
        assert pagina.campi[campo]["value"] == valore, campo
    assert not pagina.campi["password"].get("value") and not pagina.campi["password_confirm"].get("value")
    assert PAROLA not in pagina.testo
    assert "Le password non coincidono" in pagina.errore_di("password_confirm")
    assert "autofocus" in pagina.campi["password_confirm"]
    assert sum("autofocus" in campo for campo in pagina.campi.values()) == 1
    # I dati personali non passano nell'indirizzo, che finisce nei registri.
    assert dati["email"].split("@")[0] not in risposta.headers["location"]


@pytest.mark.parametrize("percorso,dati,nome", MODULI)
def test_i_valori_temporanei_sono_protetti_e_mostrati_una_volta_sola(browser, percorso, dati, nome):
    risposta, _ = _invia(browser, percorso, {**dati, "email": "senza-chiocciola"})
    cookie = risposta.headers["set-cookie"]
    for parte in ("HttpOnly", "Secure", "SameSite=lax", f"Path={percorso}", "Max-Age=600"):
        assert parte in cookie, parte
    grezzo = cookie.split("=", 1)[1].split(";", 1)[0].split(".")[0]
    contenuto = json.loads(base64.urlsafe_b64decode(grezzo + "=" * (-len(grezzo) % 4)))
    assert not {"password", "password_confirm", *CONSENSI} & set(contenuto)
    assert PAROLA not in json.dumps(contenuto)
    di_nuovo = Pagina(browser.get(percorso).text)
    assert not di_nuovo.campi[nome].get("value")


@pytest.mark.parametrize("percorso,dati,nome", MODULI)
def test_la_pagina_compilata_non_resta_in_memoria_condivisa(browser, percorso, dati, nome):
    arrivo = browser.post(percorso, data={**dati, "email": "sbagliata"}).headers["location"]
    assert "no-store" in browser.get(arrivo).headers.get("cache-control", "")


@pytest.mark.parametrize("percorso,dati,nome", MODULI)
def test_i_valori_rimostrati_non_inseriscono_html(browser, percorso, dati, nome):
    _, pagina = _invia(browser, percorso, {**dati, "email": HOSTILE, nome: HOSTILE, "sdi": HOSTILE})
    assert "<script>alert" not in pagina.testo
    assert pagina.campi[nome]["value"] == HOSTILE
    assert "Email non valida" in pagina.errore_di("email")


@pytest.mark.parametrize("percorso,dati,nome", MODULI)
def test_un_cookie_manomesso_non_rompe_e_non_riempie_la_password(browser, percorso, dati, nome):
    falso = {"password": "indovinata", "invite": "altro", nome: 7, "email": HOSTILE}  # pragma: allowlist secret
    for valore in ("%%%", "e30", base64.urlsafe_b64encode(json.dumps(falso).encode()).decode().rstrip("="),
                   base64.urlsafe_b64encode(b"[1]").decode().rstrip("=")):
        risposta = browser.get(percorso, headers={"cookie": f"register_form={valore}"})
        assert risposta.status_code == 200
        assert "indovinata" not in risposta.text and "<script>alert" not in risposta.text


@pytest.mark.parametrize("percorso,dati,nome", MODULI)
@pytest.mark.parametrize("sbaglio", [
    {"email": "sbagliata"}, {"password": "corta"}, {"password_confirm": "diversa"},  # pragma: allowlist secret
    {"terms_accepted": ""}, {"privacy_acknowledged": "2020-01-01"}, {"NOME": "   "},
])
def test_ogni_errore_conserva_invito_e_destinazione_interna(browser, percorso, dati, nome, sbaglio):
    sbaglio = {nome if chiave == "NOME" else chiave: valore for chiave, valore in sbaglio.items()}
    risposta, pagina = _invia(browser, percorso, {**dati, "invite": "inv&ito", "next": "/app/invite/resume?a=1&b=2", **sbaglio})
    indirizzo = parse_qs(urlsplit(risposta.headers["location"]).query)
    assert indirizzo["invite"] == ["inv&ito"] and indirizzo["next"] == ["/app/invite/resume?a=1&b=2"]
    assert pagina.campi["invite"]["value"] == "inv&ito"
    assert pagina.campi["next"]["value"] == "/app/invite/resume?a=1&b=2"
    campo = next(iter(sbaglio))
    assert pagina.errore_di(campo).strip()


@pytest.mark.parametrize("percorso,dati,nome", MODULI)
@pytest.mark.parametrize("esterna", ["https://elsewhere.example.test/", "//elsewhere.example.test", "/\\elsewhere.example.test"])
def test_le_destinazioni_esterne_vengono_scartate(browser, percorso, dati, nome, esterna):
    risposta, pagina = _invia(browser, percorso, {**dati, "email": "sbagliata", "next": esterna})
    assert "elsewhere" not in risposta.headers["location"]
    assert not pagina.campi["next"].get("value")
    assert not Pagina(browser.get(percorso, params={"next": esterna}).text).campi["next"].get("value")


@pytest.mark.parametrize("percorso,dati,nome", MODULI)
def test_i_consensi_stanno_nel_modulo_e_non_sono_mai_preselezionati(browser, percorso, dati, nome):
    _, dopo_errore = _invia(browser, percorso, {**dati, "email": "sbagliata"})
    for pagina in (Pagina(browser.get(percorso).text), dopo_errore):
        for casella in CONSENSI:
            assert casella in pagina.nel_modulo, "la casella è fuori dal modulo: non viene inviata"
            assert "checked" not in pagina.campi[casella] and "required" in pagina.campi[casella]


@pytest.mark.parametrize("percorso,dati,nome", MODULI)
def test_ogni_campo_visibile_ha_la_sua_etichetta(browser, percorso, dati, nome):
    pagina = Pagina(browser.get(percorso).text)
    for campo, attributi in pagina.campi.items():
        if attributi.get("type") not in {"hidden", "checkbox"}:
            assert attributi["id"] in pagina.etichette, campo


@pytest.mark.parametrize("sbagliato,valore", [
    ("vat", "123"), ("billing_cap", "1"), ("province", "Benevento"), ("sdi", "x"), ("city", ""), ("billing_address", ""),
])
def test_errore_fiscale_della_cantina_apre_la_sezione_sul_campo(browser, sbagliato, valore):
    _, pagina = _invia(browser, "/register-winery", {**CANTINA, **FISCALI, sbagliato: valore})
    assert pagina.errore_di(sbagliato).strip()
    assert "autofocus" in pagina.campi[sbagliato]
    assert '<details class="register-fiscal" open' in pagina.testo


def _codifica(contenuto):
    return base64.urlsafe_b64encode(json.dumps(contenuto).encode()).decode().rstrip("=")


def _valore(risposta):
    return risposta.headers["set-cookie"].split("=", 1)[1].split(";", 1)[0]


@pytest.mark.parametrize("percorso,dati,nome", MODULI)
@pytest.mark.parametrize("valore", [
    _codifica({"email": "\ud800"}), _codifica({"email": "x"}) + ".1.1", "[" * 2000, "é", ".", "..", "a.b.c.d", "=",
    _codifica({"email": "x"}) + "." + "9" * 5000 + ".x",
])
def test_un_cookie_non_valido_viene_ignorato_e_cancellato(percorso, dati, nome, valore):
    risposta = _browser().get(percorso, headers={"cookie": f"register_form={valore}".encode()})
    assert risposta.status_code == 200
    assert not Pagina(risposta.text).campi["email"].get("value")
    assert "Max-Age=0" in risposta.headers["set-cookie"] and f"Path={percorso}" in risposta.headers["set-cookie"]


@pytest.mark.parametrize("percorso,dati,nome", MODULI)
def test_il_cookie_vale_solo_se_firmato_dal_sito_per_quella_pagina_e_per_dieci_minuti(browser, monkeypatch, percorso, dati, nome):
    valore = _valore(browser.post(percorso, data={**dati, "email": "sbagliata"}))
    altra = next(p for p, _, _ in MODULI if p != percorso)

    def email(pagina, contenuto):
        risposta = _browser().get(pagina, headers={"cookie": f"register_form={contenuto}"})
        return Pagina(risposta.text).campi["email"].get("value")

    assert email(percorso, valore) == "sbagliata"
    corpo, resto = valore.split(".", 1)
    assert not email(percorso, _codifica({"email": "altro@example.test"}) + "." + resto)
    assert not email(percorso, corpo)
    assert not email(altra, valore)
    adesso = auth_routes.now()
    monkeypatch.setattr(auth_routes, "now", lambda: adesso + 601)
    assert not email(percorso, valore)


@pytest.mark.parametrize("percorso,dati,nome", MODULI)
@pytest.mark.parametrize("intestazioni", [
    {"origin": "https://elsewhere.example.test"}, {"origin": "null"}, {"origin": "https://testserver.example.test"},
    {"referer": "https://elsewhere.example.test/https://testserver/"}, {"referer": "https://testserver.example.test/"},
])
def test_un_invio_da_un_altro_sito_non_precompila_il_modulo(browser, percorso, dati, nome, intestazioni):
    risposta = browser.post(percorso, data={**dati, "email": "sbagliata"}, headers=intestazioni)
    assert risposta.status_code == 303 and "err=" in risposta.headers["location"]
    assert "set-cookie" not in risposta.headers
    assert not Pagina(browser.get(risposta.headers["location"]).text).campi[nome].get("value")


@pytest.mark.parametrize("percorso,dati,nome", MODULI)
@pytest.mark.parametrize("intestazioni", [{}, {"origin": "https://testserver"}, {"referer": "https://testserver/register"}])
def test_un_invio_dal_sito_o_senza_origine_conserva_i_dati(browser, percorso, dati, nome, intestazioni):
    risposta = browser.post(percorso, data={**dati, "email": "sbagliata"}, headers=intestazioni)
    assert Pagina(browser.get(risposta.headers["location"]).text).campi[nome]["value"] == dati[nome]


@pytest.mark.parametrize("percorso,dati,nome", MODULI)
@pytest.mark.parametrize("testo", ["x" * 5000, "è" * 200, "😀" * 200, '"' * 250])
def test_testi_molto_lunghi_non_gonfiano_le_intestazioni(browser, percorso, dati, nome, testo):
    enormi = {campo: testo for campo in dati if campo not in {"email", "password", "password_confirm", *CONSENSI}}
    enormi["next"] = "/app/" + testo
    risposta = browser.post(percorso, data={**dati, **enormi, "password_confirm": "diversa"})  # pragma: allowlist secret
    assert risposta.status_code == 303
    assert sum(len(k) + len(v) + 4 for k, v in risposta.headers.multi_items()) < 4096
    assert len(risposta.headers["set-cookie"]) <= 2048
    pagina = Pagina(browser.get(risposta.headers["location"]).text)
    assert pagina.campi["email"]["value"] == dati["email"]
    assert "Le password non coincidono" in pagina.errore_di("password_confirm")


@pytest.mark.parametrize("percorso", [percorso for percorso, _, _ in MODULI])
def test_un_solo_blocco_dei_consensi(browser, percorso):
    testo = browser.get(percorso).text
    for casella in CONSENSI:
        assert testo.count(f'name="{casella}"') == 1


def _database_che_fallisce(monkeypatch, modulo, errore):
    class Cursore:
        def __enter__(self): return self
        def __exit__(self, *_): return False
        def execute(self, comando, _parametri=None):
            if "INSERT INTO users" in comando:
                raise errore
        def fetchone(self): return None

    class Connessione(Cursore):
        def cursor(self, **_): return Cursore()
        def rollback(self): raise psycopg.OperationalError("the connection is closed")
        def commit(self): raise AssertionError("niente da salvare")

    monkeypatch.setattr(modulo, "pg", Connessione)


COPPIE = [(*MODULI[0], winery_register_routes), (*MODULI[1], studio_register_routes)]


@pytest.mark.parametrize("percorso,dati,nome,modulo", COPPIE)
def test_email_gia_registrata_offre_accesso_e_recupero(browser, monkeypatch, percorso, dati, nome, modulo):
    _database_che_fallisce(monkeypatch, modulo, psycopg.errors.UniqueViolation("doppione"))
    _, pagina = _invia(browser, percorso, {**dati, "next": "/app/invite/resume"})
    assert "Email già registrata" in pagina.errore_di("email")
    assert pagina.link["/login?next=/app/invite/resume"] == "Accedi"
    assert pagina.link["/forgot-password"] == "Password dimenticata?"  # pragma: allowlist secret
    assert pagina.campi[nome]["value"] == dati[nome]


@pytest.mark.parametrize("percorso,dati,nome,modulo", COPPIE)
def test_un_guasto_del_database_non_diventa_email_gia_registrata(browser, monkeypatch, percorso, dati, nome, modulo):
    _database_che_fallisce(monkeypatch, modulo, psycopg.OperationalError("dettaglio interno"))
    _, pagina = _invia(browser, percorso, dati)
    assert "già registrata" not in pagina.testo and "dettaglio interno" not in pagina.testo
    assert "Non siamo riusciti a creare l’account" in pagina.testo
    assert pagina.campi[nome]["value"] == dati[nome]


@pytest.mark.parametrize("percorso,dati,nome,modulo", COPPIE)
def test_database_irraggiungibile_rimostra_il_modulo(browser, monkeypatch, percorso, dati, nome, modulo):
    def irraggiungibile():
        raise psycopg.OperationalError("dettaglio interno")

    monkeypatch.setattr(modulo, "pg", irraggiungibile)
    _, pagina = _invia(browser, percorso, dati)
    assert "Non siamo riusciti a creare l’account" in pagina.testo and "dettaglio interno" not in pagina.testo
    assert pagina.campi[nome]["value"] == dati[nome]


# --- voce 5: esito del nuovo invio ----------------------------------------------


@pytest.fixture
def in_attesa(monkeypatch):
    utente = {"id": 7, "email": "nuova@cantina.example", "role": "winery",
              "email_verified": False, "email_verification_required": True}
    monkeypatch.setattr(email_verification_ui, "get_current_user", lambda _r: utente)
    monkeypatch.setattr(email_verification_ui, "write_audit_event", lambda **_k: None)
    browser = _browser()
    browser.headers["origin"] = "https://testserver"
    return SimpleNamespace(browser=browser, utente=utente)


@pytest.mark.parametrize("esito,atteso,ruolo", [
    ({"email_sent": True}, "Email di verifica inviata di nuovo. Può servire qualche minuto.", "status"),
    ({"email_sent": False, "email_error": "smtp_delivery_failed"},
     "Non siamo riusciti a inviare l’email. Riprova tra poco o scrivi all’assistenza.", "alert"),
])
def test_il_nuovo_invio_dice_come_e_andata(in_attesa, monkeypatch, esito, atteso, ruolo):
    monkeypatch.setattr(email_verification_ui, "create_verification", lambda **_k: esito)
    risposta = in_attesa.browser.post("/api/me/email-verification/resend", data={"next": "/app/new-wine?a=1&b=2"})
    assert risposta.status_code == 303
    assert risposta.headers["location"].startswith("/verify-email-required?")
    testo = in_attesa.browser.get(risposta.headers["location"]).text
    assert atteso in testo and f"role='{ruolo}'" in testo
    assert "smtp_" not in testo
    pagina = Pagina(testo)
    assert pagina.campi["next"]["value"] == "/app/new-wine?a=1&b=2"
    assert pagina.titoli == 1 and "/support" in pagina.link


def test_troppi_invii_restano_nella_stessa_pagina(in_attesa, monkeypatch):
    def troppi(**_k):
        raise HTTPException(429, "Troppi invii di verifica: riprova tra un'ora")

    monkeypatch.setattr(email_verification_ui, "create_verification", troppi)
    risposta = in_attesa.browser.post("/api/me/email-verification/resend", data={"next": "/app/new-wine"})
    assert risposta.status_code == 429
    assert "Verifica il tuo indirizzo email" in risposta.text and "role='alert'" in risposta.text
    assert "Riprova tra un’ora" in risposta.text
    assert Pagina(risposta.text).campi["next"]["value"] == "/app/new-wine"


def test_la_verifica_non_porta_fuori_dal_sito(in_attesa):
    in_attesa.utente["email_verified"] = True
    for esterna in ("https://elsewhere.example.test/", "//elsewhere.example.test", "/\\elsewhere.example.test"):
        risposta = in_attesa.browser.get("/verify-email-required", params={"next": esterna})
        assert risposta.headers["location"] == "/app/start"


@pytest.mark.parametrize("codice,dettaglio,atteso", [
    (410, "Collegamento scaduto", "Il link vale 24 ore. Accedi e chiedi una nuova email."),
    (404, "Collegamento non valido", "Collegamento non valido"),
])
def test_un_collegamento_non_utilizzabile_dice_cosa_fare(monkeypatch, codice, dettaglio, atteso):
    def rifiuta(_token):
        raise HTTPException(codice, dettaglio)

    monkeypatch.setattr(email_verification_ui, "verify_email", rifiuta)
    risposta = _browser().get("/verify-email/prova")
    pagina = Pagina(risposta.text)
    assert risposta.status_code == codice
    assert atteso in risposta.text and pagina.titoli == 1
    assert pagina.link["/verify-email-required"] == "Accedi e chiedi una nuova email"


# --- voci 19 e 23 ----------------------------------------------------------------


def test_le_pagine_di_accesso_parlano_italiano(browser, monkeypatch):
    accesso = browser.get("/login").text
    assert "Label Solution" not in accesso and "QR code export" not in accesso
    assert "Etichette digitali" in accesso and "QR per la stampa" in accesso

    class Connessione:
        def __enter__(self): return self
        def __exit__(self, *_): return False
        def cursor(self, **_): return self

    invito = {"inviter_user_id": 3, "studio_email": "a@example.test", "can_view": True, "can_edit": True, "can_create": True}
    monkeypatch.setattr(winery_register_routes, "pg", Connessione)
    monkeypatch.setattr(winery_register_routes, "_invite_get", lambda _c, _t: invito)
    testo = browser.get("/register-winery?invite=prova").text
    assert "vedere, modificare, creare" in testo and "view, edit" not in testo


def test_mostra_password_sui_moduli_con_password(browser):
    pagine = [browser.get(p).text for p in ("/login", "/register-winery", "/register-studio")]
    pagine.append(auth_routes._reset_password_body("gettone"))
    for testo in pagine:
        assert "Mostra password" in testo and "Nascondi password" in testo
        for nome, campo in Pagina(testo).campi.items():
            if nome.startswith("password"):
                assert campo["type"] == "password"


def test_reimposta_password_ha_un_titolo_vero():
    assert Pagina(auth_routes._reset_password_body("gettone")).titoli == 1


# --- PostgreSQL vero, SMTP finto ---------------------------------------------------


@contextmanager
def _schema(url):
    nome = "ux_accesso_" + uuid4().hex
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(nome)))
        try:
            conn.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(nome)))
            conn.execute("""
                CREATE TABLE users(id bigserial PRIMARY KEY, email text NOT NULL UNIQUE CHECK (email NOT LIKE 'guasto%'),
                  pass_hash text, role text, created_at bigint, email_verified int DEFAULT 0,
                  email_verification_required bool, last_qr_type text, pref_lock_qr_type int,
                  email_verified_at timestamptz, verification_sent_at timestamptz, verification_attempts int DEFAULT 0);
                CREATE TABLE email_verification_tokens(id bigserial PRIMARY KEY, user_id bigint, token_hash text,
                  expires_at timestamptz, send_attempts int, used_at timestamptz, revoked_at timestamptz,
                  sent_at timestamptz, last_error text);
                CREATE TABLE wineries(id bigserial PRIMARY KEY, owner_user_id bigint, name text, vat text, sdi text,
                  pec text, phone text, city text, province text, billing_address text, billing_cap text,
                  billing_country text, created_at bigint);
                CREATE TABLE studios(user_id bigint, company_name text, vat text, sdi text, pec text,
                  contact_name text, contact_phone text, billing_address text, billing_city text, billing_cap text,
                  billing_province text, billing_country text, created_at bigint);
                CREATE TABLE credit_ledger(user_id bigint, credit_type text, delta int, reason text,
                  ref_table text, ref_id bigint, created_at bigint);
            """)
            yield conn, lambda: psycopg.connect(url, options=f"-c search_path={nome}")
        finally:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(nome)))


class FintoSmtp:
    spedite: list = []
    guasto = False

    def __init__(self, *_a, **_k): pass
    def __enter__(self): return self
    def __exit__(self, *_a): return False
    def login(self, *_a): pass

    def send_message(self, messaggio):
        if self.guasto:
            raise transactional_email.smtplib.SMTPDataError(451, b"guasto finto")
        self.spedite.append(messaggio)
        return {}


@pytest.fixture
def vero(monkeypatch, local_test_database_url):
    for nome, valore in {"SMTP_HOST": "smtp.example.test", "SMTP_PORT": "465", "SMTP_USER": "prova",
                         "SMTP_PASS": "finta", "SMTP_FROM": "prova@example.test"}.items():  # pragma: allowlist secret
        monkeypatch.setenv(nome, valore)
    monkeypatch.setattr(FintoSmtp, "spedite", [])
    monkeypatch.setattr(FintoSmtp, "guasto", False)
    monkeypatch.setattr(transactional_email.smtplib, "SMTP_SSL", FintoSmtp)
    monkeypatch.setattr(transactional_email.smtplib, "SMTP", FintoSmtp)
    with _schema(local_test_database_url) as (conn, pg):
        for modulo in (winery_register_routes, studio_register_routes, email_verification):
            monkeypatch.setattr(modulo, "pg", pg)
        for modulo in (winery_register_routes, studio_register_routes):
            monkeypatch.setattr(modulo, "record_registration_acceptances", lambda *_a, **_k: None)
        yield SimpleNamespace(db=conn, browser=_browser())


@pytest.mark.integration
@pytest.mark.parametrize("percorso,dati,nome", MODULI)
def test_registrazione_corretta_dopo_un_errore_su_postgresql(vero, percorso, dati, nome):
    _invia(vero.browser, percorso, {**dati, "password_confirm": "diversa"})  # pragma: allowlist secret
    risposta = vero.browser.post(percorso, data={**dati, "next": "/app/invite/resume?a=1&b=2"})
    arrivo = parse_qs(urlsplit(risposta.headers["location"]).query)
    assert arrivo == {"created": ["1"], "next": ["/app/invite/resume?a=1&b=2"]}
    assert len(FintoSmtp.spedite) == 1
    conteggio = "SELECT count(*) FROM users"
    assert vero.db.execute(conteggio).fetchone() == (1,)

    _, pagina = _invia(vero.browser, percorso, dati)
    assert "Email già registrata" in pagina.errore_di("email")
    _, pagina = _invia(vero.browser, percorso, {**dati, "email": "guasto@example.test"})
    assert "già registrata" not in pagina.testo and "Non siamo riusciti a creare l’account" in pagina.testo
    assert vero.db.execute(conteggio).fetchone() == (1,)
    assert len(FintoSmtp.spedite) == 1


@pytest.mark.integration
@pytest.mark.parametrize("percorso,dati,nome", MODULI)
def test_connessione_caduta_durante_la_registrazione(vero, percorso, dati, nome):
    vero.db.execute("""
        CREATE FUNCTION cade() RETURNS trigger LANGUAGE plpgsql AS
          $$ BEGIN PERFORM pg_terminate_backend(pg_backend_pid()); PERFORM pg_sleep(1); RETURN NEW; END $$;
        CREATE TRIGGER cade BEFORE INSERT ON users FOR EACH ROW EXECUTE FUNCTION cade();
    """)
    _, pagina = _invia(vero.browser, percorso, dati)
    assert "Non siamo riusciti a creare l’account" in pagina.testo
    assert pagina.campi[nome]["value"] == dati[nome]
    assert vero.db.execute("SELECT count(*) FROM users").fetchone() == (0,)
    assert not FintoSmtp.spedite


@pytest.mark.integration
def test_nuovo_invio_e_limite_invariato_su_postgresql(vero, monkeypatch):
    utente = vero.db.execute("""INSERT INTO users(email,role,email_verification_required)
        VALUES ('attesa@example.test','winery',TRUE) RETURNING id""").fetchone()[0]
    dati = {"id": utente, "email": "attesa@example.test", "role": "winery", "email_verified": 0,
            "email_verification_required": True}
    monkeypatch.setattr(email_verification_ui, "get_current_user", lambda _r: dati)
    monkeypatch.setattr(email_verification_ui, "write_audit_event", lambda **_k: None)

    def rinvia():
        risposta = vero.browser.post("/api/me/email-verification/resend", headers={"origin": "https://testserver"})
        return risposta if risposta.status_code != 303 else vero.browser.get(risposta.headers["location"])

    for numero in range(1, email_verification.MAX_SEND_ATTEMPTS):
        assert "Email di verifica inviata di nuovo" in rinvia().text
        assert len(FintoSmtp.spedite) == numero
    monkeypatch.setattr(FintoSmtp, "guasto", True)
    assert "Non siamo riusciti a inviare l’email" in rinvia().text
    monkeypatch.setattr(FintoSmtp, "guasto", False)
    bloccato = rinvia()
    assert bloccato.status_code == 429 and "Verifica il tuo indirizzo email" in bloccato.text
    assert len(FintoSmtp.spedite) == email_verification.MAX_SEND_ATTEMPTS - 1

@pytest.mark.parametrize("percorso,dati,nome", MODULI)
def test_esempio_partita_iva_valido(browser, percorso, dati, nome):
    from qrfacile_app.annual_packages import italian_vat_is_well_formed

    pagina = Pagina(browser.get(percorso).text)
    assert italian_vat_is_well_formed(pagina.campi["vat"]["placeholder"])


@pytest.mark.parametrize("valore,frammento", [
    ("1234567897", "zeri iniziali"), ("01234567890", "controllo finale"), ("01234-567897", "solo le 11"),
])
def test_errore_iva_specifico(browser, valore, frammento):
    _, pagina = _invia(browser, "/register-winery", {**CANTINA, **FISCALI, "vat": valore})
    assert frammento in pagina.errore_di("vat")
    assert "autofocus" in pagina.campi["vat"]


INLINE = {"X-QRFacile-Registration": "inline"}


@pytest.mark.parametrize("percorso,dati,nome", MODULI)
def test_inline_errore_senza_cookie_o_dati(browser, percorso, dati, nome):
    response = browser.post(percorso, headers=INLINE, data={**dati, "password_confirm": PAROLA + "x"})
    assert response.status_code == 422
    assert response.json()["field"] == "password_confirm"
    assert response.headers["cache-control"] == "no-store"
    assert auth_routes.REGISTER_FORM_COOKIE not in response.cookies
    assert PAROLA not in response.text and dati["email"] not in response.text
    assert "location" not in response.headers


@pytest.mark.parametrize("percorso,dati,nome", MODULI)
@pytest.mark.parametrize("documento", ["terms_accepted", "privacy_acknowledged"])
def test_inline_documenti_modificati(browser, percorso, dati, nome, documento):
    response = browser.post(percorso, headers=INLINE, data={**dati, documento: "old"})
    assert response.status_code == 422
    assert response.json()["updated"] is True
    assert response.json()["field"] == documento
    assert response.headers["cache-control"] == "no-store"
    assert PAROLA not in response.text and dati["email"] not in response.text
    cookie = response.cookies[auth_routes.REGISTER_FORM_COOKIE]
    saved = auth_routes._read_register_form(cookie, percorso)
    assert saved["email"] == dati["email"] and saved[nome] == dati[nome]
    assert not {"password", "password_confirm", *CONSENSI} & saved.keys()
    assert PAROLA not in json.dumps(saved)
    page = browser.get(percorso)
    assert page.headers["cache-control"] == "no-store"
    assert dati["email"] in page.text and PAROLA not in page.text
    assert dati["email"] not in browser.get(percorso).text


@pytest.mark.integration
@pytest.mark.parametrize("percorso,dati,nome", MODULI)
def test_inline_creazione_e_doppione(vero, percorso, dati, nome):
    response = vero.browser.post(percorso, headers=INLINE, data=dati)
    assert response.status_code == 200 and response.json()["login"].startswith("/login?created=1")
    assert response.headers["cache-control"] == "no-store"
    duplicate = vero.browser.post(percorso, headers=INLINE, data=dati)
    assert duplicate.status_code == 422 and duplicate.json()["existing"]
    assert duplicate.json()["field"] == "email"
    assert vero.db.execute("SELECT count(*) FROM users").fetchone() == (1,)
    assert len(FintoSmtp.spedite) == 1


@pytest.mark.parametrize("percorso", ["/register-winery", "/register-studio"])
def test_la_pagina_chiesta_non_esce_dall_attributo_del_modulo(browser, percorso):
    chiesta = "/app/billing?a=\"'<b>&c"
    moduli = []

    class Moduli(HTMLParser):
        def handle_starttag(self, tag, attrs):
            if tag == "form" and dict(attrs).get("action") == percorso:
                moduli.append(dict(attrs))

    testo = browser.get(percorso, params={"next": chiesta}).text
    Moduli().feed(testo)
    assert [m["data-login-next"] for m in moduli] == [chiesta]
    assert "<b>&c" not in testo
