from __future__ import annotations

import hashlib
import json
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping

from fastapi import HTTPException
from psycopg.rows import dict_row

from qrfacile_app.db import pg

INVITE_TYPES = {"studio", "winery", "collaborator", "label", "wine"}
TERMINAL_STATES = {"accepted", "rejected", "revoked", "expired"}
TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{32,128}$")
MAX_SENDS = 10


def token_hash(raw: str) -> str:
    return hashlib.sha256((raw or "").encode()).hexdigest()


def validate_token(raw: str) -> str:
    if not TOKEN_RE.fullmatch(raw or ""):
        raise HTTPException(404, "Invito non valido")
    return token_hash(raw)


def normalize_permissions(value: Mapping[str, Any] | None) -> dict[str, bool]:
    source = value or {}
    view = bool(source.get("can_view", True))
    edit = view and bool(source.get("can_edit", False))
    create = view and bool(source.get("can_create", False))
    return {
        "can_view": view,
        "can_edit": edit,
        "can_create": create,
        "can_manage_labels": view and bool(source.get("can_manage_labels", edit)),
        # Publication and delegation are never granted by an invitation.
        "can_publish": False,
        "can_delegate": False,
    }


def _audit(cur, action: str, actor_id: int | None, invite_id: int, metadata: dict | None = None) -> None:
    cur.execute("SELECT role FROM users WHERE id=%s", (actor_id,)) if actor_id else None
    row = cur.fetchone() if actor_id else None
    cur.execute(
        """INSERT INTO audit_log(user_id,role,action,entity_type,entity_id,meta)
           VALUES (%s,%s,%s,'invite',%s,%s::jsonb)""",
        (actor_id, (row or {}).get("role"), action, invite_id,
         json.dumps(metadata or {}, ensure_ascii=False)),
    )


def create_invitation(*, invite_type: str, inviter: Mapping[str, Any], recipient_email: str,
                      winery_id: int | None, wine_id: int | None = None, label_id: int | None = None,
                      studio_id: int | None = None, permissions: Mapping[str, Any] | None = None,
                      ttl_days: int = 14) -> dict[str, Any]:
    kind = (invite_type or "").strip().lower()
    email = "".join((recipient_email or "").split()).lower()
    if kind not in INVITE_TYPES or "@" not in email:
        raise HTTPException(422, "Dati invito non validi")
    if not 1 <= int(ttl_days) <= 30:
        raise HTTPException(422, "Scadenza invito non valida")
    perms = normalize_permissions(permissions)
    raw = secrets.token_urlsafe(32)
    digest = token_hash(raw)
    now = datetime.now(timezone.utc)
    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            actor_id, role = int(inviter.get("id") or 0), str(inviter.get("role") or "").lower()
            winery = None
            if winery_id is not None:
                cur.execute("SELECT owner_user_id FROM wineries WHERE id=%s FOR SHARE", (winery_id,)); winery=cur.fetchone()
            if kind == "winery" and role == "studio" and winery_id is None:
                pass
            elif not winery:
                raise HTTPException(404, "Cantina non trovata")
            elif role != "winery" or actor_id != int(winery["owner_user_id"]):
                raise HTTPException(403, "Solo la cantina proprietaria può creare questo invito")
            cur.execute("SELECT count(*) n FROM invites WHERE inviter_user_id=%s AND created_at>now()-interval '1 hour'",(actor_id,))
            if int(cur.fetchone()["n"]) >= 20: raise HTTPException(429,"Troppi inviti: riprova più tardi")
            if label_id:
                cur.execute("SELECT 1 FROM wine_labels WHERE id=%s AND winery_id=%s", (label_id, winery_id))
                if not cur.fetchone(): raise HTTPException(404, "Etichetta non trovata")
            if wine_id:
                cur.execute("SELECT 1 FROM wine_labels WHERE wine_id=%s AND winery_id=%s LIMIT 1", (wine_id, winery_id))
                if not cur.fetchone(): raise HTTPException(404, "Vino non trovato")
            cur.execute(
                """UPDATE invites SET status='revoked',revoked_at=now(),revoked_by_user_id=%s
                   WHERE inviter_user_id=%s AND lower(invitee_email)=%s AND invite_type=%s
                     AND winery_id=%s AND label_id IS NOT DISTINCT FROM %s
                     AND wine_id IS NOT DISTINCT FROM %s AND status='pending'""",
                (actor_id, actor_id, email, kind, winery_id, label_id, wine_id),
            )
            cur.execute(
                """INSERT INTO invites(legacy_token,token_hash,invite_type,inviter_user_id,inviter_role,
                       invitee_email,target_role,winery_id,wine_id,label_id,studio_id,permissions_json,
                       status,expires_at,created_at,send_attempts)
                   VALUES(NULL,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,'pending',%s,%s,1)
                   RETURNING id,token_hash,invite_type,invitee_email,status,expires_at""",
                (digest, kind, actor_id, role, email,
                 "winery" if kind == "winery" else ("studio" if kind in {"studio","label","wine"} else "collaborator"),
                 winery_id, wine_id, label_id, studio_id, json.dumps(perms), now + timedelta(days=ttl_days), now),
            )
            result = dict(cur.fetchone())
            _audit(cur, "invitation_created", actor_id, result["id"], {"type": kind, "winery_id": winery_id})
        conn.commit()
    result["raw_token"] = raw
    return result


def get_invitation(raw: str, *, lock: bool = False, include_terminal: bool = True) -> dict[str, Any]:
    digest = validate_token(raw)
    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """SELECT i.*, w.name winery_name, u.email inviter_email
                   FROM invites i LEFT JOIN wineries w ON w.id=i.winery_id
                   JOIN users u ON u.id=i.inviter_user_id WHERE i.token_hash=%s LIMIT 1""" + (" FOR UPDATE OF i" if lock else ""),
                (digest,),
            )
            row = cur.fetchone()
    if not row: raise HTTPException(404, "Invito non valido")
    item = dict(row)
    if item["status"] == "pending" and item["expires_at"] <= datetime.now(timezone.utc):
        item["status"] = "expired"
    if not include_terminal and item["status"] != "pending":
        raise HTTPException(410 if item["status"] in {"expired","revoked"} else 409, f"Invito {item['status']}")
    return item


def _grant(cur, invite: dict, user_id: int) -> tuple[str, int]:
    perms = normalize_permissions(invite.get("permissions_json"))
    kind = invite["invite_type"]
    if kind in {"studio", "winery", "collaborator"}:
        if kind == "winery" and not invite.get("winery_id"):
            cur.execute("SELECT id FROM wineries WHERE owner_user_id=%s FOR UPDATE",(user_id,)); owned=cur.fetchone()
            if not owned: raise HTTPException(409,"Completa prima la registrazione della cantina")
            invite["winery_id"]=owned["id"]
            cur.execute("UPDATE invites SET winery_id=%s WHERE id=%s",(owned["id"],invite["id"]))
        scope_type, scope_id = "winery", int(invite["winery_id"])
        if kind == "studio":
            cur.execute(
            """INSERT INTO studio_clients(studio_user_id,winery_id,can_view,can_edit,can_create,created_at)
               VALUES(%s,%s,%s,%s,%s,extract(epoch from now())::bigint)
               ON CONFLICT(studio_user_id,winery_id) DO UPDATE SET
                 can_view=excluded.can_view,can_edit=excluded.can_edit,can_create=excluded.can_create""",
                (user_id, scope_id, perms["can_view"], perms["can_edit"], perms["can_create"]),
            )
        elif kind == "winery":
            cur.execute("""INSERT INTO studio_clients(studio_user_id,winery_id,can_view,can_edit,can_create,created_at)
                VALUES(%s,%s,%s,%s,%s,extract(epoch from now())::bigint)
                ON CONFLICT(studio_user_id,winery_id) DO UPDATE SET can_view=excluded.can_view,
                can_edit=excluded.can_edit,can_create=excluded.can_create""",
                (invite["inviter_user_id"],scope_id,perms["can_view"],perms["can_edit"],perms["can_create"]))
    elif kind == "label":
        scope_type, scope_id = "label", int(invite["label_id"])
        cur.execute(
            """INSERT INTO label_collaborators(wine_label_id,collaborator_user_id,role,can_view,can_edit,
                 can_media,can_publish,can_export,commission_rate,active,created_at,updated_at)
               VALUES(%s,%s,'studio',%s,%s,%s,FALSE,%s,0,TRUE,now(),now())
               ON CONFLICT(wine_label_id,collaborator_user_id) WHERE active=TRUE DO UPDATE SET
                 can_view=excluded.can_view,can_edit=excluded.can_edit,can_media=excluded.can_media,
                 can_publish=FALSE,can_export=excluded.can_export,updated_at=now()""",
            (scope_id,user_id,perms["can_view"],perms["can_edit"],perms["can_edit"],perms["can_view"]),
        )
    else:
        scope_type, scope_id = "wine", int(invite["wine_id"])
    cur.execute(
        """INSERT INTO invitation_grants(invitation_id,user_id,scope_type,scope_id,permissions)
           VALUES(%s,%s,%s,%s,%s::jsonb)""",
        (invite["id"], user_id, scope_type, scope_id, json.dumps(perms)),
    )
    return scope_type, scope_id


def decide_invitation(*, raw: str, user: Mapping[str, Any], decision: str) -> dict[str, Any]:
    digest = validate_token(raw)
    return _decide(user=user, decision=decision, token_digest=digest)


def decide_invitation_by_id(*, invite_id: int, user: Mapping[str, Any], decision: str) -> dict[str, Any]:
    return _decide(user=user, decision=decision, invite_id=int(invite_id))


def _decide(*, user: Mapping[str, Any], decision: str,
            token_digest: str | None = None, invite_id: int | None = None) -> dict[str, Any]:
    if decision not in {"accept", "reject"}:
        raise HTTPException(422, "Decisione non valida")
    actor_id, email = int(user.get("id") or 0), str(user.get("email") or "").strip().lower()
    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            if invite_id is not None:
                cur.execute("SELECT * FROM invites WHERE id=%s FOR UPDATE", (invite_id,))
            else:
                cur.execute("SELECT * FROM invites WHERE token_hash=%s FOR UPDATE", (token_digest,))
            invite = cur.fetchone()
            if not invite: raise HTTPException(404, "Invito non valido")
            invite = dict(invite)
            if invite["status"] != "pending": raise HTTPException(409, f"Invito {invite['status']}")
            if invite["expires_at"] <= datetime.now(timezone.utc):
                cur.execute("UPDATE invites SET status='expired' WHERE id=%s", (invite["id"],)); conn.commit()
                raise HTTPException(410, "Invito scaduto")
            if email != str(invite["invitee_email"]).lower():
                raise HTTPException(403, "Accedi con l’indirizzo email destinatario dell’invito")
            cur.execute("SELECT email_verified,role FROM users WHERE id=%s",(actor_id,)); account=cur.fetchone()
            if not account or not int(account.get("email_verified") or 0):
                raise HTTPException(403,"Verifica l’indirizzo email prima di accettare")
            expected_role = str(invite.get("target_role") or "")
            if expected_role and str(account.get("role") or "") not in {expected_role,"admin"}:
                raise HTTPException(403,"Il ruolo dell’account non è compatibile con questo invito")
            if decision == "reject":
                cur.execute("UPDATE invites SET status='rejected',rejected_at=now() WHERE id=%s", (invite["id"],))
                _audit(cur,"invitation_rejected",actor_id,invite["id"]); conn.commit()
                return {**invite,"status":"rejected"}
            scope_type, scope_id = _grant(cur, invite, actor_id)
            cur.execute("""UPDATE invites SET status='accepted',accepted_at=now(),accepted_by_user_id=%s,
                           recipient_user_id=%s WHERE id=%s AND status='pending' RETURNING *""",
                        (actor_id,actor_id,invite["id"]))
            accepted = dict(cur.fetchone())
            _audit(cur,"invitation_accepted",actor_id,invite["id"],{"scope_type":scope_type,"scope_id":scope_id})
            cur.execute("SELECT 1 FROM invitation_grants WHERE invitation_id=%s AND user_id=%s AND active", (invite["id"],actor_id))
            if not cur.fetchone(): raise RuntimeError("Verifica grant invito fallita")
        conn.commit()
    return accepted


def revoke_or_resend(*, invite_id: int, actor: Mapping[str, Any], resend: bool = False) -> dict[str, Any]:
    actor_id = int(actor.get("id") or 0)
    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("SELECT * FROM invites WHERE id=%s FOR UPDATE", (invite_id,)); old = cur.fetchone()
            if not old or int(old["inviter_user_id"]) != actor_id: raise HTTPException(404,"Invito non trovato")
            if old["status"] == "accepted": raise HTTPException(409,"Un invito accettato non può essere reinviato")
            if old["status"] != "pending" and not resend: raise HTTPException(409,"Invito non revocabile")
            cur.execute("UPDATE invites SET status='revoked',revoked_at=now(),revoked_by_user_id=%s WHERE id=%s",(actor_id,invite_id))
            _audit(cur,"invitation_revoked",actor_id,invite_id)
        conn.commit()
    if not resend: return {"id":invite_id,"status":"revoked"}
    return create_invitation(invite_type=old["invite_type"], inviter=actor,
        recipient_email=old["invitee_email"], winery_id=old["winery_id"], wine_id=old["wine_id"],
        label_id=old["label_id"], studio_id=old["studio_id"], permissions=old["permissions_json"])


# Accettazione e creazione del collegamento sono contemporanee, salvo arrotondamento al secondo.
SAME_MOMENT_SECONDS = 5
NOTHING_REVOKED = "Questo invito non concede più alcun accesso. Controlla gli studi collegati in Impostazioni cantina."


def _from_studio_invites(invite: Mapping[str, Any]) -> bool:
    """Inviti copiati dalla vecchia tabella: accettarli collegava sempre lo studio all'intera cantina."""
    return (invite.get("audit_metadata") or {}).get("legacy_table") == "studio_invites"


def _linked_studio(invite: Mapping[str, Any]) -> int:
    """Lo studio è chi ha accettato, oppure chi ha invitato se l'invito è partito dallo studio."""
    from_studio = invite["invite_type"] == "winery" or invite.get("inviter_role") == "studio"
    return int((invite["inviter_user_id"] if from_studio else invite.get("accepted_by_user_id")) or 0)


def _remaining_permissions(rows: list) -> dict[str, bool] | None:
    """Unione dei permessi degli altri inviti validi; None se nessuno concede accesso."""
    valid = [p for p in (normalize_permissions(row["permissions_json"]) for row in rows) if p["can_view"]]
    return {key: any(p[key] for p in valid) for key in valid[0]} if valid else None


def close_studio_invitation_grants(cur, *, winery_id: int, studio_id: int, actor_id: int) -> None:
    """Dopo la chiusura del legame con la cantina nessun invito di quello studio deve risultare attivo.

    Usata da entrambe le revoche (Centro inviti e impostazioni cantina). Gli inviti storici senza
    concessione ricevono una riga già chiusa, così non possono toccare collegamenti successivi.
    """
    party = """i.status='accepted' AND i.winery_id=%s
               AND CASE WHEN i.invite_type='winery' OR i.inviter_role='studio' THEN i.inviter_user_id
                        ELSE i.accepted_by_user_id END=%s"""
    cur.execute(
        f"""UPDATE invitation_grants g SET active=FALSE,revoked_at=now(),revoked_by_user_id=%s
            FROM invites i WHERE g.invitation_id=i.id AND g.active AND {party}""",
        (actor_id, winery_id, studio_id),
    )
    cur.execute(
        f"""INSERT INTO invitation_grants(invitation_id,user_id,scope_type,scope_id,permissions,
                                          active,revoked_at,revoked_by_user_id)
            SELECT i.id,i.accepted_by_user_id,
                   CASE WHEN i.invite_type IN ('label','wine') THEN i.invite_type ELSE 'winery' END,
                   CASE i.invite_type WHEN 'label' THEN i.label_id WHEN 'wine' THEN i.wine_id ELSE i.winery_id END,
                   COALESCE(i.permissions_json,'{{}}'::jsonb),FALSE,now(),%s
            FROM invites i WHERE {party} AND i.accepted_by_user_id IS NOT NULL
              AND NOT EXISTS (SELECT 1 FROM invitation_grants g WHERE g.invitation_id=i.id)""",
        (actor_id, winery_id, studio_id),
    )


def _close_winery_link(cur, *, actor_id: int, invite: Mapping[str, Any], winery_id: int, studio_id: int,
                       only_if_created_by_invite: bool = False) -> tuple[bool, bool]:
    """Chiude cantina ed etichette come le impostazioni cantina. Restituisce (chiuso, mantenuto da altri inviti)."""
    # Il blocco della riga precede la ricerca degli altri inviti: un'accettazione contemporanea resta visibile.
    cur.execute("SELECT * FROM studio_clients WHERE winery_id=%s AND studio_user_id=%s FOR UPDATE", (winery_id, studio_id))
    link = cur.fetchone()
    if not link:
        return False, False
    created_at = link.get("created_at")
    if only_if_created_by_invite and (
        created_at is None or not invite.get("accepted_at")
        or abs(invite["accepted_at"].timestamp() - created_at) > SAME_MOMENT_SECONDS
    ):
        return False, False
    # Un invito accettato prima che il collegamento attuale nascesse era già stato chiuso.
    cur.execute(
        """SELECT i.permissions_json FROM invites i
           WHERE i.id<>%s AND i.status='accepted' AND i.winery_id=%s
             AND CASE WHEN i.invite_type='winery' OR i.inviter_role='studio' THEN i.inviter_user_id=%s
                      ELSE i.accepted_by_user_id=%s
                       AND (i.invite_type='studio' OR i.audit_metadata->>'legacy_table'='studio_invites') END
             AND (EXISTS (SELECT 1 FROM invitation_grants g WHERE g.invitation_id=i.id AND g.active)
                  OR NOT EXISTS (SELECT 1 FROM invitation_grants g WHERE g.invitation_id=i.id))
             AND (%s::bigint IS NULL OR extract(epoch FROM i.accepted_at) >= %s::bigint - %s)""",
        (invite["id"], winery_id, studio_id, studio_id, created_at, created_at, SAME_MOMENT_SECONDS),
    )
    remaining = _remaining_permissions(cur.fetchall())
    if remaining:
        # Restano solo i permessi degli altri inviti: mai più di quelli attuali.
        cur.execute(
            """UPDATE studio_clients SET can_edit=can_edit AND %s, can_create=can_create AND %s
               WHERE winery_id=%s AND studio_user_id=%s""",
            (remaining["can_edit"], remaining["can_create"], winery_id, studio_id),
        )
        cur.execute(
            """UPDATE label_collaborators lc SET can_edit=lc.can_edit AND %s, can_media=lc.can_media AND %s, updated_at=now()
               FROM wine_labels wl WHERE lc.wine_label_id=wl.id AND wl.winery_id=%s
                 AND lc.collaborator_user_id=%s AND lc.active""",
            (remaining["can_edit"], remaining["can_edit"], winery_id, studio_id),
        )
        return False, True
    cur.execute(
        """UPDATE label_collaborators lc SET active=FALSE,can_view=FALSE,can_edit=FALSE,can_media=FALSE,
                  can_export=FALSE,can_publish=FALSE,updated_at=now()
           FROM wine_labels wl WHERE lc.wine_label_id=wl.id AND wl.winery_id=%s
             AND lc.collaborator_user_id=%s AND lc.active""",
        (winery_id, studio_id),
    )
    cur.execute("DELETE FROM studio_clients WHERE winery_id=%s AND studio_user_id=%s", (winery_id, studio_id))
    close_studio_invitation_grants(cur, winery_id=winery_id, studio_id=studio_id, actor_id=actor_id)
    return True, False


def _close_label(cur, *, invite: Mapping[str, Any], label_id: int, user_id: int) -> tuple[bool, bool]:
    cur.execute(
        "SELECT created_at FROM label_collaborators WHERE wine_label_id=%s AND collaborator_user_id=%s AND active FOR UPDATE",
        (label_id, user_id),
    )
    assignment = cur.fetchone()
    if not assignment:
        return False, False
    cur.execute(
        """SELECT i.permissions_json FROM invites i
           WHERE i.id<>%s AND i.status='accepted' AND i.invite_type='label' AND i.label_id=%s AND i.accepted_by_user_id=%s
             AND (EXISTS (SELECT 1 FROM invitation_grants g WHERE g.invitation_id=i.id AND g.active)
                  OR (NOT EXISTS (SELECT 1 FROM invitation_grants g WHERE g.invitation_id=i.id)
                      AND i.audit_metadata->>'legacy_table' IS DISTINCT FROM 'studio_invites'))
             AND (%s::timestamptz IS NULL OR i.accepted_at >= %s::timestamptz - make_interval(secs => %s))""",
        (invite["id"], label_id, user_id, assignment["created_at"], assignment["created_at"], SAME_MOMENT_SECONDS),
    )
    remaining = _remaining_permissions(cur.fetchall())
    if remaining:
        cur.execute(
            """UPDATE label_collaborators SET can_edit=can_edit AND %s,can_media=can_media AND %s,updated_at=now()
               WHERE wine_label_id=%s AND collaborator_user_id=%s AND active""",
            (remaining["can_edit"], remaining["can_edit"], label_id, user_id),
        )
        return False, True
    cur.execute(
        """UPDATE label_collaborators SET active=FALSE,can_view=FALSE,can_edit=FALSE,can_media=FALSE,
                  can_publish=FALSE,can_export=FALSE,updated_at=now()
           WHERE wine_label_id=%s AND collaborator_user_id=%s AND active""",
        (label_id, user_id),
    )
    return True, False


def _historic_scope(invite: Mapping[str, Any]) -> tuple[str, int] | None:
    """Ambito di un invito accettato prima di invitation_grants; None se non si può stabilire."""
    kind = invite["invite_type"]
    if not invite.get("accepted_by_user_id"):
        return None
    if kind in {"studio", "winery"} and invite.get("winery_id"):
        return "winery", int(invite["winery_id"])
    if kind == "label" and invite.get("label_id"):
        return "label", int(invite["label_id"])
    if kind == "wine" and invite.get("wine_id") and _from_studio_invites(invite):
        return "wine", int(invite["wine_id"])
    return None


def revoke_invitation_access(*, invite_id: int, actor: Mapping[str, Any]) -> dict[str, Any]:
    """Toglie gli accessi concessi dall'invito; 409 se non ce n'era nessuno da togliere.

    `access_retained` compare nel risultato quando un altro invito valido concede ancora l'accesso.
    """
    actor_id = int(actor.get("id") or 0)
    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("SELECT * FROM invites WHERE id=%s FOR UPDATE", (invite_id,))
            invite = cur.fetchone()
            if not invite or int(invite["inviter_user_id"]) != actor_id:
                raise HTTPException(404, "Invito non trovato")
            if invite["status"] != "accepted":
                raise HTTPException(409, "Accesso non attivo")
            cur.execute(
                """UPDATE invitation_grants SET active=FALSE,revoked_at=now(),revoked_by_user_id=%s
                   WHERE invitation_id=%s AND active RETURNING user_id,scope_type,scope_id""",
                (actor_id, invite_id),
            )
            grants = cur.fetchall()
            historic = not grants
            if historic:
                cur.execute("SELECT 1 FROM invitation_grants WHERE invitation_id=%s LIMIT 1", (invite_id,))
                scope = None if cur.fetchone() else _historic_scope(invite)
                if not scope:
                    raise HTTPException(409, NOTHING_REVOKED)
                # La riga già chiusa ricorda la revoca: un secondo clic non tocca collegamenti successivi.
                cur.execute(
                    """INSERT INTO invitation_grants(invitation_id,user_id,scope_type,scope_id,permissions,
                                                     active,revoked_at,revoked_by_user_id)
                       VALUES(%s,%s,%s,%s,%s::jsonb,FALSE,now(),%s) RETURNING user_id,scope_type,scope_id""",
                    (invite_id, invite["accepted_by_user_id"], *scope,
                     json.dumps(normalize_permissions(invite.get("permissions_json"))), actor_id),
                )
                grants = cur.fetchall()

            closed = retained = False
            for grant in grants:
                results = []
                if grant["scope_type"] == "label":
                    results.append(_close_label(cur, invite=invite, label_id=grant["scope_id"], user_id=grant["user_id"]))
                elif grant["scope_type"] == "winery" and invite["invite_type"] in {"studio", "winery"}:
                    results.append(_close_winery_link(cur, actor_id=actor_id, invite=invite, winery_id=grant["scope_id"],
                                                      studio_id=_linked_studio(invite) or int(grant["user_id"])))
                elif not historic:
                    # Collaboratore e singolo vino: la concessione è solo la riga appena chiusa.
                    results.append((True, False))
                if historic and grant["scope_type"] != "winery" and _from_studio_invites(invite) and invite.get("winery_id"):
                    results.append(_close_winery_link(cur, actor_id=actor_id, invite=invite, winery_id=int(invite["winery_id"]),
                                                      studio_id=_linked_studio(invite), only_if_created_by_invite=True))
                closed = closed or any(result[0] for result in results)
                retained = retained or any(result[1] for result in results)
            _audit(cur, "invitation_access_revoked" if closed or retained else "invitation_access_already_closed",
                   actor_id, invite_id, {"grant_count": len(grants), "access_retained": retained, "historic": historic})
        conn.commit()
    if not closed and not retained:
        raise HTTPException(409, NOTHING_REVOKED)
    result = {"id": invite_id, "grants_revoked": len(grants)}
    if retained:
        result["access_retained"] = True
    return result
