"""Chi sta guardando la pagina: serve solo per scegliere le parole, mai per i permessi."""
from __future__ import annotations

from fastapi import HTTPException, Request

from qrfacile_app import auth_core

ADMIN_CHOOSE = "Apri /admin, cerca la cantina e premi «Imposta contesto»."
# Un account «studio» può essere anche un collaboratore registrato da un invito: qui non lo si sa con certezza.
ACCOUNT_NAMES = {"winery": "cantina", "studio": "studio o collaboratore", "collaborator": "collaboratore", "admin": "amministratore"}


def is_collaborator(request: Request) -> bool:
    """require_any_role restituisce «studio» anche per un collaboratore: qui si legge il ruolo vero dell'account."""
    try:
        user = auth_core.get_current_user(request)
    except HTTPException:
        return False
    return str(user.get("role") or "").strip().lower() == "collaborator"
