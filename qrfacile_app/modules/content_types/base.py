"""Common contract of the content types a module QR can show."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping, Protocol

from fastapi.responses import Response


class ContentError(ValueError):
    """Invalid customer input; the message is Italian and safe to show."""


def bounded_text(value: str | None, limit: int, label: str, *, multiline: bool = False) -> str:
    value = str(value or "")
    value = value.replace("\r\n", "\n").replace("\r", "\n").strip() if multiline else " ".join(value.split())
    if len(value) > limit:
        raise ContentError(f"Il campo «{label}» può avere al massimo {limit} caratteri.")
    return value


class ContentType(Protocol):
    key: str
    label: str

    def parse(
        self,
        form: Mapping[str, str],
        files: Mapping[str, Any],
        previous: dict | None,
        *,
        qr_item_id: int,
    ) -> dict: ...

    def public_response(self, content: dict, *, slug: str) -> Response: ...

    def is_complete(self, content: dict) -> bool: ...

    def editor_html(self, content: dict | None) -> str: ...


def read_limited(upload: Any, max_bytes: int) -> bytes | None:
    """Read at most max_bytes + 1 bytes; None when the upload is too big."""
    data = upload.file.read(max_bytes + 1)
    if len(data) > max_bytes:
        return None
    return data


def draft_asset_path(uploads_dir: str | Path, value: object, *, qr_item_id: int, suffix: str) -> Path:
    """Resolve a saved preview asset in this Link QR's own folder."""
    relative = Path(str(value or ""))
    folder = Path("modules", "link", str(qr_item_id))
    if relative.parent != folder or relative.suffix != suffix:
        raise FileNotFoundError("File di bozza non disponibile")
    uploads = Path(uploads_dir).resolve()
    path = (uploads / relative).resolve()
    if path.parent != uploads / folder or not path.is_file():
        raise FileNotFoundError("File di bozza non disponibile")
    return path
