"""Pagina d'errore unica: testo chiaro in italiano, codici HTTP invariati, JSON per i programmi."""

import ast
import errno
import logging
import os
import re
from pathlib import Path

import pytest
from fastapi import FastAPI, Form, HTTPException
from fastapi.testclient import TestClient

from qrfacile_app import main, uploads_routes
from qrfacile_app.services import storage

INTERNAL = "dettaglio-interno-di-prova"
BROWSER = {"accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"}
JSON = {"accept": "application/json"}


@pytest.fixture
def client():
    """Rotte di prova con gli stessi gestori degli errori dell'applicazione."""
    app = FastAPI(exception_handlers=main.app.exception_handlers)

    @app.get("/errore/{code}")
    @app.get("/api/errore/{code}")
    @app.get("/internal/v1/errore/{code}")
    def fail(code: int, detail: str | None = None):
        raise HTTPException(code, detail, headers={"X-Prova": "1"})

    @app.post("/modulo")
    def form(nome: str = Form(...)):
        return nome

    @app.post("/paypal/webhook")
    def webhook():
        raise HTTPException(400, "Firma webhook PayPal non valida")

    @app.get("/guasto")
    @app.get("/api/guasto")
    def broken():
        raise RuntimeError(INTERNAL)

    with TestClient(app, raise_server_exceptions=False, follow_redirects=False) as http:
        yield http


def assert_page(response, code):
    assert response.status_code == code
    assert response.headers["content-type"].startswith("text/html")
    assert '<html lang="it">' in response.text
    assert response.text.count("<h1") == 1
    assert "Torna indietro" in response.text
    assert re.search(r'<a [^>]*href="/support"[^>]*>Assistenza</a>', response.text)


@pytest.mark.parametrize("code", [400, 401, 403, 404, 405, 409, 410, 413, 418, 422, 429, 500, 501, 502, 503])
@pytest.mark.parametrize("headers", [BROWSER, {"accept": "*/*"}, {"accept": ""}])
def test_every_error_uses_the_same_page(client, code, headers):
    response = client.get(f"/errore/{code}", headers=headers)
    assert_page(response, code)
    assert response.headers["x-prova"] == "1"


def test_validation_error_is_a_readable_page(client):
    response = client.post("/modulo", data={}, headers=BROWSER)
    assert_page(response, 422)
    assert "manca un campo o un valore non è valido" in response.text
    assert "Field required" not in response.text and "missing" not in response.text


@pytest.mark.parametrize("path", ["/api/errore/404", "/internal/v1/errore/404"])
def test_programs_keep_json(client, path):
    response = client.get(path, params={"detail": "Vino non trovato"}, headers=BROWSER)
    assert (response.status_code, response.json()) == (404, {"detail": "Vino non trovato"})
    assert response.headers["x-prova"] == "1"


def test_webhook_keeps_json(client):
    response = client.post("/paypal/webhook")
    assert (response.status_code, response.json()) == (400, {"detail": "Firma webhook PayPal non valida"})


@pytest.mark.parametrize("accept,is_json", [
    ("application/json", True),
    ("application/json, text/plain, */*", True),
    ("text/html, application/json;q=0.5", False),
])
def test_accept_header_chooses_the_format(client, accept, is_json):
    for response in (client.get("/errore/409", headers={"accept": accept}),
                     client.post("/modulo", data={}, headers={"accept": accept}),
                     client.get("/guasto", headers={"accept": accept})):
        assert (response.headers["content-type"] == "application/json") == is_json


def test_json_validation_keeps_the_field_list(client):
    response = client.post("/modulo", data={}, headers=JSON)
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "nome"]


@pytest.mark.parametrize("path", ["/guasto", "/api/guasto"])
def test_unexpected_error_reaches_the_server_log_but_not_the_page(client, path):
    response = client.get(path, headers=BROWSER)
    assert response.status_code == 500
    assert INTERNAL not in response.text and "RuntimeError" not in response.text
    assert "Qualcosa non ha funzionato" in response.text
    assert response.headers["x-content-type-options"] == "nosniff"
    # Il server registra ciò che l'applicazione rilancia dopo aver risposto.
    with pytest.raises(RuntimeError, match=INTERNAL):
        TestClient(client.app).get(path, headers=BROWSER)


@pytest.mark.parametrize("path", ["/errore/503", "/api/errore/500"])
def test_server_details_go_to_the_log_only(client, caplog, path):
    with caplog.at_level(logging.ERROR):
        response = client.get(path, params={"detail": INTERNAL})
    assert INTERNAL not in response.text
    assert INTERNAL in caplog.text


@pytest.mark.parametrize("code,detail,shown", [
    (404, "Legacy page not found", "Questa pagina non esiste o è stata spostata."),
    (404, None, "Questa pagina non esiste o è stata spostata."),
    (403, "Forbidden", "Se lavori per una cantina, chiedi che ti dia il permesso."),
    (403, "Permesso edit non concesso", "Se lavori per una cantina, chiedi che ti dia il permesso."),
    (403, "Richiesta non valida o sessione scaduta", "La pagina è rimasta aperta troppo a lungo."),
    (409, "Invito pending", "ricarica la pagina"),
    (400, "Payload webhook non valido", "manca un campo o un valore non è valido"),
])
def test_technical_words_become_plain_italian(client, code, detail, shown):
    params = {"detail": detail} if detail else {}
    response = client.get(f"/errore/{code}", params=params)
    assert_page(response, code)
    assert shown in response.text
    assert detail is None or detail not in response.text


def test_useful_messages_are_kept(client):
    text = "Quantità superiore alla giacenza disponibile."
    assert text in client.get("/errore/409", params={"detail": text}).text


def test_no_english_message_of_the_code_reaches_a_page(client):
    english = re.compile(r"\b(?:not|found|forbidden|invalid|required|missing|error|unauthorized)\b", re.I)
    details = set()
    for path in Path(main.__file__).parent.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8-sig"))):
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "HTTPException":
                values = [*node.args[1:2], *(k.value for k in node.keywords if k.arg == "detail")]
                details.update(v.value for v in values if isinstance(v, ast.Constant) and isinstance(v.value, str))
    english_details = {detail for detail in details if english.search(detail)}
    assert len(details) > 100 and english_details
    for detail in english_details:
        assert detail not in client.get("/errore/400", params={"detail": detail}).text


def test_redirects_are_unchanged(client):
    response = client.get("/errore/303")
    assert (response.status_code, response.content, response.headers["x-prova"]) == (303, b"", "1")


def test_real_application_uses_the_page():
    http = TestClient(main.app, raise_server_exceptions=False, follow_redirects=False)
    assert_page(http.get("/app/wine/abc/images", headers=BROWSER), 422)
    assert_page(http.get("/pagina/inesistente", headers=BROWSER), 404)
    assert_page(http.get("/uploads/modules/x", headers=BROWSER), 404)
    wrong_method = http.put("/login", headers=BROWSER)
    assert_page(wrong_method, 405)
    assert wrong_method.headers["allow"]
    assert isinstance(http.get("/api/wines/abc/access").json()["detail"], list)


@pytest.mark.parametrize("method", ["GET", "HEAD"])
@pytest.mark.parametrize("mounted", [True, False])
def test_very_long_upload_name_is_not_found(tmp_path, monkeypatch, mounted, method):
    if mounted and os.name == "nt":
        pytest.skip("il limite sui nomi riguarda i file system Linux, dove gira la CI")
    app = FastAPI()
    if mounted:
        app.mount("/uploads", uploads_routes.VersionedUploadStaticFiles(directory=tmp_path))
    else:
        app.include_router(uploads_routes.router)
    monkeypatch.setattr(storage, "get_uploads_dir", lambda: tmp_path.resolve())
    with TestClient(app, raise_server_exceptions=False) as http:
        for name in ("a" * 256, "é" * 128, "cartella/" + "a" * 300 + ".png", "b/" * 2500 + "c"):
            assert http.request(method, "/uploads/" + name).status_code == 404


def test_other_disk_errors_are_not_hidden(tmp_path, monkeypatch):
    def broken(self):
        raise OSError(errno.EIO, "disco")

    monkeypatch.setattr(storage, "get_uploads_dir", lambda: tmp_path.resolve())
    monkeypatch.setattr(Path, "is_file", broken)
    with pytest.raises(OSError):
        uploads_routes._serve_upload("foto.png")


def test_repeated_purchase_page_links_to_the_orders():
    app = FastAPI(exception_handlers=main.app.exception_handlers)

    @app.post("/paypal/start")
    @app.post("/altro")
    def busy():
        raise HTTPException(409, "Pagamento già avviato.")

    with TestClient(app) as http:
        assert '<a class="btn" href="/app/billing">Vai ai tuoi ordini</a>' in http.post("/paypal/start").text
        assert "/app/billing" not in http.post("/altro").text
