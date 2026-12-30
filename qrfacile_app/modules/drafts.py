"""Owner-scoped drafts in qr_items for modules with an explicit QR type."""
from __future__ import annotations

import hashlib
import json
import re
import time
from dataclasses import dataclass

from qrfacile_app.util import new_slug


FORM_ALREADY_USED = ("Questo modulo ha già creato un QR, poi modificato. Controlla i tuoi QR: "
                     "per crearne un altro, compila di nuovo questa pagina.")


def valid_module_slug(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9]{1,64}", value) is not None


def form_slug(module: str, owner_id: int, operation: str) -> str | None:
    """QR address tied to one opened form: sending that form twice cannot create two drafts."""
    if not re.fullmatch("[a-f0-9]{32}", operation or ""):
        return None
    digest = hashlib.sha256(f"module-draft:{module}:{owner_id}:{operation}".encode()).digest()
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # pragma: allowlist secret - same as new_slug
    return "".join(alphabet[byte % len(alphabet)] for byte in digest[:8])


@dataclass(frozen=True)
class ModuleDrafts:
    module: str
    prefix: str
    kind: str
    edit_published: bool = False
    show_published: bool = False

    @property
    def can_view_published(self) -> bool:
        return self.show_published or self.edit_published

    def _payload(self, content: dict) -> str:
        return json.dumps({"type": self.kind, "content": {self.kind: content}})

    def content(self, row: dict) -> dict:
        payload = row.get("payload")
        if not isinstance(payload, dict) or payload.get("type") != self.kind:
            return {}
        contents = payload.get("content")
        value = contents.get(self.kind) if isinstance(contents, dict) else None
        return value if isinstance(value, dict) else {}

    def list_owner(self, cur, owner_id: int) -> list[dict]:
        cur.execute(
            """SELECT id, title, status FROM qr_items
               WHERE owner_user_id=%s AND module=%s AND qr_type=%s
                 AND (status='bozza' OR (%s AND status='attiva'))
               ORDER BY updated_at DESC, id DESC""",
            (owner_id, self.module, self.module, self.can_view_published),
        )
        return cur.fetchall()

    def get(self, cur, owner_id: int, draft_id: int) -> dict | None:
        cur.execute(
            """SELECT id, title, slug, payload, status FROM qr_items
               WHERE id=%s AND owner_user_id=%s AND module=%s AND qr_type=%s
                 AND (status='bozza' OR (%s AND status='attiva'))""",
            (draft_id, owner_id, self.module, self.module, self.can_view_published),
        )
        return cur.fetchone()

    def create(self, cur, owner_id: int, content: dict, *, operation: str = "") -> int | None:
        now = int(time.time())
        payload = self._payload(content)
        sent = form_slug(self.module, owner_id, operation)
        for slug in (*([sent] if sent else ()), *(new_slug() for _ in range(5))):
            cur.execute(
                """INSERT INTO qr_items (owner_user_id, winery_id, module, qr_type, stats_level, status,
                                         slug, title, has_back, public_path, payload, created_at, updated_at)
                   VALUES (%s, NULL, %s, %s, 'none', 'bozza', %s, %s, 0, %s, %s::jsonb, %s, %s)
                   ON CONFLICT (slug) DO NOTHING RETURNING id""",
                (owner_id, self.module, self.module, slug, content["title"], f"/{self.prefix}/{slug}",
                 payload, now, now),
            )
            row = cur.fetchone()
            if row:
                return int(row["id"])
            if slug == sent:
                # Same form and same content (double click, slow network): keep one draft.
                # Different content is a new draft, never a silent overwrite.
                cur.execute(
                    "SELECT id, payload FROM qr_items WHERE slug=%s AND owner_user_id=%s AND module=%s AND qr_type=%s",
                    (slug, owner_id, self.module, self.module),
                )
                row = cur.fetchone()
                if row and self.content(row) == content:
                    return int(row["id"])
        return None

    def update(self, cur, owner_id: int, draft_id: int, content: dict) -> bool:
        cur.execute(
            """UPDATE qr_items SET title=%s, payload=%s::jsonb, updated_at=%s
               WHERE id=%s AND owner_user_id=%s AND module=%s AND qr_type=%s
                 AND (status='bozza' OR (%s AND status='attiva'))""",
            (content["title"], self._payload(content), int(time.time()), draft_id, owner_id,
             self.module, self.module, self.edit_published),
        )
        return cur.rowcount == 1

    def get_for_publication(self, cur, owner_id: int, draft_id: int) -> dict | None:
        """Lock this owner's record for a complete-content check and state change."""
        cur.execute(
            """SELECT id, slug, status, payload FROM qr_items
               WHERE id=%s AND owner_user_id=%s AND module=%s AND qr_type=%s
                 AND status IN ('bozza', 'attiva')
               FOR UPDATE""",
            (draft_id, owner_id, self.module, self.module),
        )
        return cur.fetchone()

    def get_published(self, cur, owner_id: int, draft_id: int) -> dict | None:
        cur.execute(
            """SELECT id, slug, status, payload FROM qr_items
               WHERE id=%s AND owner_user_id=%s AND module=%s AND qr_type=%s AND status='attiva'""",
            (draft_id, owner_id, self.module, self.module),
        )
        return cur.fetchone()

    def get_published_by_slug(self, cur, owner_id: int, slug: str) -> dict | None:
        """Read a QR from an authenticated owner's module, not a public lookup."""
        cur.execute(
            """SELECT id, slug, status, payload FROM qr_items
               WHERE slug=%s AND owner_user_id=%s AND module=%s AND qr_type=%s AND status='attiva'""",
            (slug, owner_id, self.module, self.module),
        )
        return cur.fetchone()

    def mark_published(self, cur, owner_id: int, draft_id: int) -> bool:
        cur.execute(
            """UPDATE qr_items SET status='attiva', updated_at=%s
               WHERE id=%s AND owner_user_id=%s AND module=%s AND qr_type=%s AND status='bozza'""",
            (int(time.time()), draft_id, owner_id, self.module, self.module),
        )
        return cur.rowcount == 1
