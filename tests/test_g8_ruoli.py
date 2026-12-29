"""Testata predefinita: chi è già entrato non trova mai «Accedi» e «Registrati».

scripts/build_button_matrix.py (TOLTE_A) e tests/g5_voci_irraggiungibili.tsv rimandano qui: se una pagina torna
a mostrarli, o una pagina nuova usa la testata predefinita, queste prove falliscono.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest
from fastapi import HTTPException

from qrfacile_app import auth_routes, email_verification_ui, invitations_ui, ui_shell
from tests.test_button_matrix import vera  # noqa: F401 - la matrice dell'app vera
from tests.test_g6_ruoli_ai_inviti import invite
from tests.test_g6_sito_accesso import AREA, AREE, SITO, browser, stato, utente  # noqa: F401 - fixture compresa

CODICE = Path(__file__).resolve().parents[1] / "qrfacile_app"
DA_VISITATORE = [("/login", "Accedi"), ("/register-winery", "Registrati come Cantina"), ("/register-studio", "Registrati come Studio Grafico")]
DA_VERIFICARE = [("/", "Home"), ("/support", "Assistenza")]
RINVIO = "/api/me/email-verification/resend"
FINITI = ("accepted", "rejected", "expired", "revoked")


def in_alto(html):
    """[(indirizzo, testo)] dei pulsanti in alto."""
    (alto,) = re.findall(r'<div class="row topbar-actions">(.*?)</div>', html, re.S)
    return re.findall(r"""<a class=["'][^"']*["'] href=["']([^"']*)["']>([^<]*)</a>""", alto)


def rifiuta(codice):
    def fai(*_a, **_k):
        raise HTTPException(codice, "Collegamento non valido")
    return fai


# --- link di verifica già usato o scaduto -----------------------------------------------------


@pytest.mark.parametrize("codice", [404, 410])
@pytest.mark.parametrize("ruolo, area", AREE.items())
def test_dal_link_gia_usato_chi_e_entrato_torna_alla_sua_area(stato, monkeypatch, ruolo, area, codice):  # noqa: F811
    monkeypatch.setattr(email_verification_ui, "verify_email", rifiuta(codice))
    stato.utente = utente(ruolo)
    risposta = browser("buona").get("/verify-email/prova")
    assert risposta.status_code == codice and "Verifica non riuscita" in risposta.text
    assert in_alto(risposta.text) == [(area, AREA)]
    assert risposta.headers["vary"] == "Cookie" and risposta.headers["cache-control"] == "private, no-store"


@pytest.mark.parametrize("sessione", ["", "scaduta"])
def test_dal_link_gia_usato_il_visitatore_puo_accedere_o_registrarsi(stato, monkeypatch, sessione):  # noqa: F811
    monkeypatch.setattr(email_verification_ui, "verify_email", rifiuta(404))
    risposta = browser(sessione).get("/verify-email/prova")
    assert in_alto(risposta.text) == DA_VISITATORE and risposta.headers["vary"] == "Cookie"


# --- email da verificare ----------------------------------------------------------------------


@pytest.mark.parametrize("ruolo", AREE)
def test_con_l_email_da_verificare_si_puo_chiedere_aiuto_e_uscire(stato, monkeypatch, ruolo):  # noqa: F811
    monkeypatch.setattr(email_verification_ui, "create_verification", rifiuta(429))
    stato.utente = utente(ruolo, email_verified=0)
    persona = browser("buona")
    for risposta, codice in ((persona.get("/verify-email-required"), 200), (persona.post(RINVIO, headers={"origin": SITO}), 429)):
        assert risposta.status_code == codice and "Verifica il tuo indirizzo email" in risposta.text
        assert in_alto(risposta.text) == DA_VERIFICARE
        corpo = risposta.text.split("<main", 1)[1]
        assert corpo.count('action="/logout"') == 1 and ">Esci</button>" in corpo
        assert risposta.text.count(">Assistenza</a>") == 1  # due pulsanti uguali non servono


# --- tutte le pagine con la testata predefinita -----------------------------------------------


def puo_essere_vuota(nodo, funzione):
    """La pagina può non passare pulsanti suoi: argomento assente, "" oppure un nome che a volte vale ""."""
    if nodo is None:
        return True
    if isinstance(nodo, ast.Name):
        valori = [x.value for x in ast.walk(funzione) if isinstance(x, (ast.Assign, ast.AnnAssign)) and x.value is not None
                  and any(isinstance(t, ast.Name) and t.id == nodo.id for t in (x.targets if isinstance(x, ast.Assign) else [x.target]))]
        return not valori or any(puo_essere_vuota(v, funzione) for v in valori)
    if isinstance(nodo, ast.IfExp):
        return puo_essere_vuota(nodo.body, funzione) or puo_essere_vuota(nodo.orelse, funzione)
    return isinstance(nodo, ast.Constant) and not nodo.value


def con_testata_predefinita():
    """{(file, funzione, ha un ruolo)} di ogni page() e page_public() che può finire nella testata predefinita."""
    trovate = set()
    for file in CODICE.rglob("*.py"):
        albero = ast.parse(file.read_text(encoding="utf-8-sig"))
        importati = {a.asname or a.name: a.name for x in ast.walk(albero) if isinstance(x, ast.ImportFrom) and (x.module or "").endswith("ui_shell") for a in x.names}
        if file.name == "ui_shell.py":
            importati = {"page_public": "page_public"}
        for f in (x for x in ast.walk(albero) if isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef))):
            for x in ast.walk(f):
                nome = importati.get(getattr(x.func, "id", "")) if isinstance(x, ast.Call) else None
                if nome not in ("page", "page_public"):
                    continue
                argomenti = {k.arg: k.value for k in x.keywords}
                assert None not in argomenti and not any(isinstance(a, ast.Starred) for a in x.args), (file.name, x.lineno)
                if len(x.args) > 3:  # titolo, sottotitolo, corpo, pulsanti
                    argomenti["actions_html"] = x.args[3]
                if puo_essere_vuota(argomenti.get("actions_html"), f):
                    trovate.add((file.name, f.name, nome == "page" and "role" in argomenti))
    return trovate


def test_le_pagine_con_la_testata_predefinita_sono_queste():
    # page() la usa solo senza ruolo: chi passa il ruolo dell'utente ottiene la pagina riservata
    assert {(file, nome) for file, nome, con_ruolo in con_testata_predefinita() if not con_ruolo} == {
        ("ui_shell.py", "page"), ("pricing_ui.py", "pricing_page"), ("email_verification_ui.py", "verify_email_page"),
        ("invitations_ui.py", "_landing"), ("invitations_ui.py", "invitation_center")}
    for ruolo in AREE:
        assert "public-topbar" not in ui_shell.page("Titolo", "Sotto", "Corpo", role=ruolo)


def pagine_viste(monkeypatch, cliente):
    """(nome, HTML) di ogni stato delle pagine che possono usare la testata predefinita."""
    for modalita in ("sandbox", "live"):
        monkeypatch.setenv("PAYPAL_MODE", modalita)
        yield f"prezzi {modalita}", cliente.get("/pricing").text
    for stato_invito in FINITI:
        monkeypatch.setattr(invitations_ui, "get_invitation", lambda _t, s=stato_invito: {**invite("winery"), "status": s})
        yield f"invito {stato_invito}", cliente.get("/app/invite/winery/accept/prova").text
    for codice in (404, 410):
        monkeypatch.setattr(email_verification_ui, "verify_email", rifiuta(codice))
        yield f"verifica {codice}", cliente.get("/verify-email/prova").text
    monkeypatch.setattr(email_verification_ui, "write_audit_event", lambda **_k: None)
    for chi in (7, 8):
        monkeypatch.setattr(email_verification_ui, "verify_email", lambda _t, n=chi: {"user_id": n})
        yield f"email verificata {chi}", cliente.get("/verify-email/prova").text


@pytest.mark.parametrize("verificata", [1, 0])
@pytest.mark.parametrize("ruolo", AREE)
def test_chi_e_entrato_non_trova_mai_accedi_e_registrati(stato, monkeypatch, ruolo, verificata):  # noqa: F811
    viste = dict(pagine_viste(monkeypatch, browser()))
    assert len(viste) == 10 and all(in_alto(html) == DA_VISITATORE for html in viste.values())
    stato.utente = utente(ruolo, email_verified=verificata)
    dentro = dict(pagine_viste(monkeypatch, browser("buona")))
    if ruolo == "business" and verificata:  # agli altri il Centro inviti si apre come pagina riservata
        dentro["centro inviti"] = browser("buona").get("/app/invitations").text
    if not verificata:
        dentro["da verificare"] = browser("buona").get("/verify-email-required").text
    for nome, html in dentro.items():
        assert in_alto(html) and not set(in_alto(html)) & set(DA_VISITATORE), nome


def test_l_area_in_testata_non_dipende_da_una_pagina_chiesta():
    """area= riceve sempre page_after_login(utente), senza pagina chiesta: la verifica dell'email torna solo a un'area scritta nel codice."""
    passate = [ast.unparse(k.value) for file in CODICE.rglob("*.py") for x in ast.walk(ast.parse(file.read_text(encoding="utf-8-sig")))
               if isinstance(x, ast.Call) and getattr(x.func, "id", "") == "page_public" for k in x.keywords if k.arg == "area"]
    assert len(passate) == 4
    assert set(passate) <= {"page_after_login(user) if user else ''", "page_after_login(get_current_user(request))"}
    case = {"/app/start", *auth_routes.MODULE_HOMES.values()}
    for ruolo in AREE:
        for modulo in (None, "", "altro", *auth_routes.MODULE_HOMES):
            area = auth_routes.page_after_login({"role": ruolo, "last_module": modulo, "email_verification_required": True, "email_verified": 0})
            assert area in case if ruolo == "admin" else area.removeprefix("/verify-email-required?next=") in case and area not in case


def test_la_matrice_da_quei_pulsanti_solo_a_chi_li_vede(vera):  # noqa: F811
    voci = [e for e in vera["elementi"] if e["funzione"] == "_public_actions" and e["in_uso"] == "si"]
    per_testo = {testo: [e for e in voci if e["testo"] == testo] for testo in {e["testo"] for e in voci}}
    assert set(per_testo) == {AREA, *(testo for _, testo in DA_VISITATORE)}
    for via, testo in DA_VISITATORE:
        assert [(e["destinazione"], e["ruoli"]) for e in per_testo[testo]] == [(via, ["visitatore"])]
    ruoli = {e["destinazione"]: e["ruoli"] for e in per_testo[AREA]}
    dentro = ["cantina", "studio", "collaboratore", "admin", "business"]
    assert ruoli == {
        "/app/start": [r for r in dentro if r != "cantina"], "/app/dashboard": [r for r in dentro if r != "business"], "/app/link": dentro,
        **{f"/verify-email-required?next={via}": [r for r in dentro if r not in ("admin", *senza)]
           for via, senza in (("/app/start", ["cantina"]), ("/app/dashboard", ["business"]), ("/app/link", []))}}
