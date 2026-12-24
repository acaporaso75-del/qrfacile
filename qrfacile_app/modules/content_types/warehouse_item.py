"""Private item metadata and preview; no balances or public renderer."""
from __future__ import annotations

from qrfacile_app.modules.content_types.base import ContentError, bounded_text
from qrfacile_app.modules.content_types.page import draft_preview_page, field, private_content_page
from qrfacile_app.ui_shell import esc

_FIELDS = (
    ("title", "Nome dell’articolo", 100, "Indica il nome dell’articolo."),
    ("code", "Codice interno", 48, "Indica il codice interno."),
    ("location", "Scaffale o zona", 80, ""),
    ("note", "Indicazione per ritrovarlo", 220, ""),
)


class WarehouseItemType:
    key = "warehouse_item"
    label = "Scheda articolo"

    def editor_values(self, form) -> dict:
        return {key: str(form.get(f"warehouse_{key}") or "") for key, *_ in _FIELDS}

    def parse(self, form, files, previous, *, qr_item_id: int) -> dict:
        values = self.editor_values(form)
        content = {}
        for key, label, limit, missing in _FIELDS:
            value = bounded_text(values[key], limit, label)
            if missing and not value:
                raise ContentError(missing)
            if "\x00" in value:
                raise ContentError(f"Il campo «{label}» contiene un carattere non valido.")
            content[key] = value
        return content

    def is_complete(self, content: dict) -> bool:
        for key, _, limit, missing in _FIELDS:
            value = content.get(key, "")
            if not isinstance(value, str) or "\x00" in value or len(value) > limit or (missing and not value.strip()):
                return False
        return True

    def editor_html(self, content: dict | None) -> str:
        content = content or {}
        return "".join(
            field(
                f"warehouse_{key}", f"{label} ({'obbligatorio' if missing else 'facoltativo'})",
                content.get(key, ""), maxlength=limit,
                hint="Usa il codice che hai già in magazzino, per esempio 0007-AB." if key == "code" else "",
            )
            for key, label, limit, missing in _FIELDS
        )

    def _render(self, content: dict) -> str:
        if not self.is_complete(content):
            raise ContentError("Completa la scheda prima di aprirla.")
        details = "".join(
            f'<dt><strong>{esc(label)}</strong></dt><dd style="margin:0 0 12px">{esc(content[key])}</dd>'
            for key, label, _, _ in _FIELDS
            if key != "title" and content.get(key)
        )
        return f'<div style="overflow-wrap:anywhere"><h1>{esc(content["title"])}</h1><dl>{details}</dl></div>'

    def draft_response(self, content: dict, *, return_href: str):
        body = self._render(content)
        return draft_preview_page(
            content["title"], body, return_href=return_href,
            note="Anteprima privata. La scheda non è pubblicata.",
        )

    def internal_response(self, content: dict, *, return_href: str, item_id=None):
        body = self._render(content)
        if item_id is not None:
            body += f'<a class="button" href="/app/warehouse/{int(item_id)}/stock">Giacenza e movimenti</a>'
        return private_content_page(
            content["title"], body, return_href=return_href, return_label="Torna alle schede",
            note="Scheda interna. Visibile solo nel tuo account.",
        )
