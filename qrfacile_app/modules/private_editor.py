"""Shared owner-only editor for switched-off-by-default vertical modules."""
from __future__ import annotations

import secrets
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from psycopg.rows import dict_row

from qrfacile_app.ai_design import design_link, resume_link
from qrfacile_app.auth_core import require_any_role
from qrfacile_app.csrf_core import CSRF_FIELD, csrf_input, require_csrf
from qrfacile_app.db import pg
from qrfacile_app.modules import switches
from qrfacile_app.modules.content_types.base import ContentError
from qrfacile_app.modules.drafts import ModuleDrafts, valid_module_slug
from qrfacile_app.ui_shell import esc, page


class EditableContent(Protocol):
    def parse(self, form, files, previous, *, qr_item_id: int) -> dict: ...
    def editor_values(self, form) -> dict: ...
    def editor_html(self, content: dict | None) -> str: ...
    def is_complete(self, content: dict) -> bool: ...


DetailActions = Callable[[Request, int, str, bool], str]


@dataclass(frozen=True)
class EditorCopy:
    module: str
    collection: str
    empty: str
    create: str
    draft: str
    preview: str
    back: str
    missing: str
    published: str = "Contenuto pubblicato"
    published_note: str = "Salvando, aggiorni il contenuto aperto dal QR."
    updated: str = "Contenuto aggiornato."
    published_status: str = "Pubblicato"


async def checked_fields(request: Request, *, max_fields: int = 20) -> dict[str, str]:
    async with request.form(max_files=0, max_fields=max_fields) as form:
        fields = {key: value for key, value in form.items() if isinstance(value, str)}
        require_csrf(request, fields.get(CSRF_FIELD))
    return fields


class PrivateEditor:
    def __init__(
        self, *, root: str, drafts: ModuleDrafts, content: EditableContent, copy: EditorCopy,
        preview: Callable[[Request, dict, str], Response], detail_actions: DetailActions | None = None,
    ):
        self.root, self.drafts, self.content, self.copy = root, drafts, content, copy
        self.preview = preview
        self.detail_actions = detail_actions
        self.router = APIRouter(prefix=root)
        self.router.add_api_route("", self.list_get, methods=["GET"])
        self.router.add_api_route("/new", self.new_get, methods=["GET"])
        self.router.add_api_route("/new", self.new_post, methods=["POST"])
        self.router.add_api_route("/{draft_id}", self.edit_get, methods=["GET"])
        self.router.add_api_route("/{draft_id}", self.edit_post, methods=["POST"])
        self.router.add_api_route("/{draft_id}/preview", self.preview_get, methods=["GET"])

    def owner(self, request: Request) -> dict:
        if not switches.is_enabled(self.drafts.module):
            raise HTTPException(404, "Not found")
        return require_any_role(request, ("business", "winery", "studio", "admin"))

    def read(self, user: dict, draft_id: int) -> dict:
        with pg() as conn, conn.cursor(row_factory=dict_row) as cur:
            row = self.drafts.get(cur, int(user["id"]), draft_id)
        allowed = {"bozza", "attiva"} if self.drafts.can_view_published else {"bozza"}
        if row is None or row.get("status") not in allowed:
            raise HTTPException(404, self.copy.missing)
        return row

    def read_preview(self, user: dict, draft_id: int) -> dict:
        row = self.read(user, draft_id)
        content = self.drafts.content(row)
        if row["status"] != "bozza" or not self.content.is_complete(content):
            raise HTTPException(404, "Anteprima non disponibile")
        return content

    def render(self, user: dict, title: str, body: str, *, msg: str = "", error: str = "") -> HTMLResponse:
        return HTMLResponse(
            page(title=title, subtitle=self.copy.module,
                 body_html='<link rel="stylesheet" href="/static/vertical-editors.css">'
                           '<div class="vertical"><a class="back-modules" href="/app/start">← Centro moduli</a>'
                           + body + '</div>', msg=msg, err=error,
                 role=user.get("role", ""), user_email=user.get("email", "")),
            status_code=422 if error else 200,
            headers={"Cache-Control": "no-store"},
        )

    def _editor(self, request: Request, user: dict, content: dict | None = None, *, draft_id: int | None = None,
                slug: str | None = None, published: bool = False, saved: bool = False, error: str = "") -> HTMLResponse:
        action = f"{self.root}/{draft_id}" if draft_id is not None else f"{self.root}/new"
        preview = (
            f'<a class="btn" href="{action}/preview">{esc(self.copy.preview)}</a>'
            if draft_id is not None and not published and self.content.is_complete(content or {}) else ""
        )
        title = self.copy.published if published else self.copy.draft
        note = self.copy.published_note if published else "La bozza è visibile solo nel tuo account."
        editable = not published or self.drafts.edit_published
        operation = f'<input type="hidden" name="operation" value="{secrets.token_hex(16)}">' if draft_id is None else ""
        if editable:
            action_label = "Salva le modifiche" if published else "Salva la bozza"
            fields = f"""
              <form method="post" action="{action}" style="display:grid;min-width:0;gap:12px">
                {csrf_input(request)}{operation}{self.content.editor_html(content)}
                <button class="btn btn-primary" type="submit">{action_label}</button>
              </form>
            """
        else:
            fields = f'<p><strong>{esc(str((content or {}).get("title") or ""))}</strong></p>'
        message = (self.copy.updated if published else "Bozza salvata.") if saved and editable else ""
        detail = ""
        if (self.detail_actions is not None and draft_id is not None and not error and valid_module_slug(slug)
                and self.content.is_complete(content or {})):
            detail = self.detail_actions(request, draft_id, slug, published)
            if published:
                detail += resume_link(self.drafts.module)
            if published and self.drafts.module == "events" and (content or {}).get("invites"):
                detail += f'<a class="btn" href="{action}/invites">Inviti, conferme e preferenze</a>'
        body = f"""
        <section class="card">
          <h2 class="h2">{esc(title)}</h2>
          <p class="p">{esc(note)}</p>
          {fields}
          <p class="row">{preview}<a href="{self.root}">{esc(self.copy.back)}</a></p>
          {detail}
        </section>
        """
        return self.render(user, title, body, msg=message, error=error)

    def list_get(self, request: Request):
        if self.root == "/app/menu" and self.detail_actions and not switches.is_enabled("menu"):
            # Historical alias for the module centre before Menu was introduced.
            return RedirectResponse("/app/start", status_code=303)
        user = self.owner(request)
        with pg() as conn, conn.cursor(row_factory=dict_row) as cur:
            items = self.drafts.list_owner(cur, int(user["id"]))
        links = "".join(
            f'<li><a href="{self.root}/{int(row["id"])}">{esc(row["title"])}</a> '
            f'· {esc(self.copy.published_status) if row["status"] == "attiva" else "Bozza"}</li>' for row in items
        )
        listing = f'<ul style="overflow-wrap:anywhere">{links}</ul>' if links else f"<p>{esc(self.copy.empty)}</p>"
        title = self.copy.collection
        return self.render(user, title, design_link(self.drafts.module) + f'<section class="card"><h2 class="h2">{esc(title)}</h2>'
                           f'{listing}<a class="btn btn-primary" href="{self.root}/new">'
                           f'{esc(self.copy.create)}</a></section>')

    def new_get(self, request: Request):
        return self._editor(request, self.owner(request))

    def edit_get(self, request: Request, draft_id: int, salvata: bool = False):
        user = self.owner(request)
        row = self.read(user, draft_id)
        return self._editor(request, user, self.drafts.content(row), draft_id=draft_id,
                            slug=row.get("slug"), published=row["status"] == "attiva", saved=salvata)

    def preview_get(self, request: Request, draft_id: int) -> Response:
        body = self.read_preview(self.owner(request), draft_id)
        return self.preview(request, body, f"{self.root}/{draft_id}")

    async def _save(self, request: Request, draft_id: int | None = None):
        user = self.owner(request)
        fields = await checked_fields(request, max_fields={"menu": 540, "quiz": 65, "events": 45}.get(self.drafts.module, 20))
        try:
            content = self.content.parse(fields, {}, None, qr_item_id=draft_id or 0)
        except ContentError as exc:
            published = draft_id is not None and self.read(user, draft_id)["status"] == "attiva"
            if published and not self.drafts.edit_published:
                raise HTTPException(404, self.copy.missing) from exc
            return self._editor(request, user, self.content.editor_values(fields), draft_id=draft_id,
                                published=published, error=str(exc))
        with pg() as conn, conn.cursor(row_factory=dict_row) as cur:
            owner_id = int(user["id"])
            if draft_id is None:
                draft_id = self.drafts.create(cur, owner_id, content, operation=fields.get("operation", ""))
                if draft_id is None:
                    raise HTTPException(503, "Non è stato possibile salvare la bozza. Riprova.")
            elif not self.drafts.update(cur, owner_id, draft_id, content):
                raise HTTPException(404, self.copy.missing)
            conn.commit()
        return RedirectResponse(f"{self.root}/{draft_id}?salvata=1", status_code=303)

    async def new_post(self, request: Request):
        return await self._save(request)

    async def edit_post(self, request: Request, draft_id: int):
        return await self._save(request, draft_id)
