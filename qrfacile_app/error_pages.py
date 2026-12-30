"""Pagina d'errore unica in italiano; JSON per i programmi. I codici HTTP non cambiano."""
from __future__ import annotations

import logging
import re
from http import HTTPStatus
from typing import Mapping

from fastapi import Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException

from qrfacile_app.ui_shell import esc

logger = logging.getLogger("qrfacile.errors")

_CHECK_DATA = ("Controlla i dati", "Controlla i dati inseriti: manca un campo o un valore non è valido.")
_FAILURE = ("Qualcosa non ha funzionato", "Qualcosa non ha funzionato. Riprova tra poco.")
_MESSAGES = {
    400: _CHECK_DATA,
    401: ("Devi accedere", "Per continuare accedi con il tuo account."),
    403: ("Accesso non consentito",
          "Non hai accesso a questa pagina. Se lavori per una cantina, chiedi che ti dia il permesso."),
    404: ("Pagina non trovata", "Questa pagina non esiste o è stata spostata."),
    405: ("Operazione non disponibile", "Questa pagina non si può aprire in questo modo. Torna indietro e riprova."),
    409: ("Operazione non completata",
          "Nel frattempo qualcosa è cambiato. Torna indietro, ricarica la pagina e riprova."),
    410: ("Collegamento non più valido", "Questo collegamento non è più valido. Chiedine uno nuovo."),
    413: ("File troppo grande", "Il file o i dati inviati sono troppo grandi."),
    422: _CHECK_DATA,
    429: ("Troppi tentativi", "Hai fatto troppi tentativi in poco tempo. Aspetta e riprova più tardi."),
}
_OTHER = ("Operazione non riuscita", "Non è stato possibile completare l'operazione. Torna indietro e riprova.")
_EXPIRED = ("Pagina scaduta", "La pagina è rimasta aperta troppo a lungo. Tornaci e riprova.")

_EXPIRED_DETAIL = re.compile(r"sessione scaduta|^Origine richiesta ", re.IGNORECASE)
# Testi utili a chi sviluppa o troppo generici: al loro posto si usa la spiegazione del codice.
_UNCLEAR_DETAIL = re.compile(
    r"\b(?:not|found|forbidden|invalid|required|missing|error|unauthorized|webhook|payload|token|json|schema"
    r"|kind|ids|slug|replay|override|snapshot|knowledge|gate|pending|accepted|expired|revoked|rejected)\b"
    r"|_|^Permesso \w+ non concesso$|^(?:Accesso|Operazione|Non) (?:negato|(?:non )?autorizzat[oa])$",
    re.IGNORECASE,
)

# Of the 503 details only a plain sentence that ends asking to try again is meant for people:
# no digits, symbols or technical words. Everything else goes to the log only.
_RETRY_SENTENCE = re.compile(r"[A-ZÀ-Ý][^\W\d_]*(?:[ ,.:’'][ ]?[^\W\d_]+){0,30}[.] Riprova(?: tra poco| più tardi)?[.]")


def wants_json(request: Request) -> bool:
    path = request.scope["path"]
    if path == "/paypal/webhook" or path.startswith(("/api/", "/internal/")):
        return True
    before, found, _ = request.headers.get("accept", "").lower().partition("application/json")
    return bool(found) and "text/html" not in before


def _explain(code: int, detail: object) -> tuple[str, str]:
    text = detail.strip() if isinstance(detail, str) else ""
    if code >= 500:
        if code == 503 and _RETRY_SENTENCE.fullmatch(text) and not _UNCLEAR_DETAIL.search(text):
            return _FAILURE[0], text
        return _FAILURE
    title, message = _MESSAGES.get(code, _OTHER)
    if code == 403 and _EXPIRED_DETAIL.search(text):
        return _EXPIRED
    default = HTTPStatus(code).phrase if code in HTTPStatus._value2member_map_ else ""
    if not text or text == default or _UNCLEAR_DETAIL.search(text):
        return title, message
    return title, text


def error_response(request: Request, code: int, detail: object = None,
                   headers: Mapping[str, str] | None = None) -> Response:
    title, message = _explain(code, detail)
    if wants_json(request):
        content = detail if detail and code < 500 else message
        return JSONResponse({"detail": content}, status_code=code, headers=headers)
    orders = ""
    if code == 409 and request.scope["path"].startswith("/paypal/"):
        orders = '<a class="btn" href="/app/billing">Vai ai tuoi ordini</a>'
    html = f"""<!doctype html><html lang="it"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta name="robots" content="noindex"><title>QRFACILE · {esc(title)}</title><link rel="stylesheet" href="/static/app.css"></head><body><div class="shell" style="grid-template-columns:1fr;max-width:980px"><main class="content">
        <div class="card" style="margin-top:14px;max-width:860px">
          <h1 class="h2">{esc(title)}</h1><p class="p">{esc(message)}</p>
          <div class="row" style="margin-top:14px">
            <a class="btn btn-primary" href="/" onclick="if(history.length>1){{history.back();return false}}">Torna indietro</a>{orders}
            <a class="btn" href="/support">Assistenza</a>
          </div>
        </div></main></div></body></html>"""
    return HTMLResponse(html, status_code=code, headers=headers)


async def http_error(request: Request, exc: StarletteHTTPException) -> Response:
    if 300 <= exc.status_code < 400:
        return Response(status_code=exc.status_code, headers=dict(exc.headers or {}))
    if exc.status_code >= 500:
        logger.error("Errore HTTP %s: %r", exc.status_code, exc.detail)
    return error_response(request, exc.status_code, exc.detail, exc.headers)


async def validation_error(request: Request, exc: RequestValidationError) -> Response:
    if wants_json(request):
        return await request_validation_exception_handler(request, exc)
    return error_response(request, 422)


async def unexpected_error(request: Request, exc: Exception) -> Response:
    """Starlette rilancia l'eccezione dopo la risposta: il server la registra una volta, come prima.

    Questa risposta non attraversa i middleware, quindi porta da sé le intestazioni di base.
    """
    return error_response(request, 500, headers={
        "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY", "Referrer-Policy": "strict-origin-when-cross-origin",
    })
