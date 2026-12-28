from __future__ import annotations

import json
import logging
import os
import re
from typing import Any, Mapping

from fastapi import Request
from psycopg.rows import dict_row

from qrfacile_app.db import pg

logger = logging.getLogger("qrfacile.audit")


MAX_USER_AGENT = 200
_PERSONAL_KEY = re.compile(r"(^|_)(e?mail|name|phone|pec|address)$", re.IGNORECASE)
_EMAIL = re.compile(r"[^\s@<>,;:\"']+@[^\s@<>,;:\"']+")


def _client_ip(request: Request | None) -> str | None:
    """Address resolved by the server, which honours proxy headers only from declared trusted proxies."""
    if request is None or not request.client:
        return None
    return (request.client.host or "")[:80] or None


def client_details(request: Request | None) -> tuple[str | None, str | None]:
    """Address and browser of the caller, or nothing.

    Off unless AUDIT_CLIENT_DETAILS=1: storing them waits for the privacy review.
    """
    if request is None or os.getenv("AUDIT_CLIENT_DETAILS") != "1":
        return None, None
    return _client_ip(request), (request.headers.get("user-agent") or "")[:MAX_USER_AGENT] or None


def _minimise(value: Any) -> Any:
    """Keep identifiers and outcomes; leave out contact details and names."""
    if isinstance(value, Mapping):
        return {str(k): _minimise(v) for k, v in value.items() if not _PERSONAL_KEY.search(str(k))}
    if isinstance(value, (list, tuple, set)):
        return [_minimise(item) for item in value]
    if isinstance(value, str):
        return _EMAIL.sub("[email]", value)
    return value


def write_audit_event(
    *,
    action: str,
    resource_type: str,
    actor: Mapping[str, Any] | None = None,
    resource_id: str | int | None = None,
    outcome: str = "success",
    request: Request | None = None,
    metadata: Mapping[str, Any] | None = None,
) -> None:
    """Write an event using QRFacile's pre-existing audit_log schema.

    Audit logging is best-effort: a logging failure must not roll back the
    business operation that triggered it. The failure is reported in the
    application log, without the event data or the database message: both can
    contain personal data.
    """
    try:
        entity_id: int | None = None
        if resource_id is not None:
            try:
                entity_id = int(resource_id)
            except (TypeError, ValueError):
                entity_id = None

        event_meta = _minimise(metadata or {})
        event_meta.setdefault("outcome", outcome)
        if resource_id is not None and entity_id is None:
            event_meta.setdefault("resource_id_text", _minimise(str(resource_id)))
        if request:
            request_id = request.headers.get("x-request-id")
            if request_id:
                event_meta.setdefault("request_id", _minimise(request_id[:100]))

        with pg() as conn:
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute("SELECT to_regclass('public.audit_log') AS name")
                row = cur.fetchone()
                if not row or not row["name"]:
                    logger.error("audit event not written: action=%s resource_type=%s reason=missing_table",
                                 action, resource_type)
                    return

                cur.execute(
                    """
                    INSERT INTO audit_log (
                        user_id, role, action, entity_type, entity_id,
                        ip, user_agent, meta
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb)
                    """,
                    (
                        int(actor["id"]) if actor and actor.get("id") else None,
                        str(actor.get("role") or "") if actor else None,
                        action,
                        resource_type,
                        entity_id,
                        *client_details(request),
                        json.dumps(event_meta, ensure_ascii=False),
                    ),
                )
            conn.commit()
    except Exception as exc:
        logger.error("audit event not written: action=%s resource_type=%s reason=%s sqlstate=%s",
                     action, resource_type, type(exc).__name__, getattr(exc, "sqlstate", None))
