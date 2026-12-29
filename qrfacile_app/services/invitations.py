from __future__ import annotations

import hashlib
import json
import logging
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping

from fastapi import HTTPException
from psycopg import Rollback, errors
from psycopg.rows import dict_row

from qrfacile_app.db import pg

INVITE_TYPES = {"studio", "winery", "collaborator", "label", "wine"}
TERMINAL_STATES = {"accepted", "rejected", "revoked", "expired"}
TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{32,128}$")
MAX_SENDS = 10
RESEND_INTERVAL = timedelta(seconds=60)
OUTDATED_INVITE = "Questo invito non è più valido: chiedi alla cantina di mandartene uno nuovo."
logger = logging.getLogger("qrfacile.invitations")

# ORDINE UNICO DEI BLOCCHI. Chi cambia accessi, etichette o approvazioni prende le righe che gli servono
# in quest'ordine, saltando quelle che non usa e senza mai tornare indietro:
#
#   1. cantina (wineries)             5. collegamenti (studio_clients), per persona
#   2. QR (qr_items)                  6. etichette (wine_labels), per id
#   3. inviti (invites), per id       7. affidamenti (label_collaborators)
#   4. vino (qr_wines)
#
# - Chi crea un invito tiene la cantina FOR SHARE, chi revoca o scollega FOR NO KEY UPDATE: durante una
#   revoca non nascono inviti che lei non ha visto. Il blocco più forte fermerebbe anche le nuove etichette.
# - Chi crea o reinvia inviti da questo modulo si mette anche in fila su chi invita (_lock_sender), dopo la cantina
#   e prima degli inviti: così i numeri degli inviti uguali seguono l'ordine in cui compaiono, e chi ne tiene alcuni,
#   revoche comprese, non ne vede arrivare da qui uno con un numero più basso, da prendere fuori ordine.
#   Non si mette in fila chi crea un'etichetta con invito (premium_ui.py): tiene la cantina e aggiunge solo il suo
#   invito, senza toccarne altri. Quell'invito può quindi comparire dopo, con un numero più basso.
# - Chi tocca gli affidamenti di una persona ne tiene il collegamento: FOR SHARE, o FOR UPDATE se lo cambia.
# - Gli inviti si prendono FOR UPDATE: FOR NO KEY UPDATE lascerebbe registrare nuove concessioni su un invito
#   che si sta revocando. Chi accetta un invito reinviato tiene prima, FOR KEY SHARE, quello sostituito.
# - Chi revoca un invito dello studio non accettato non ne conosce la cantina: se compare mentre aspetta, ricomincia.
# - FOR KEY SHARE, anche quello delle chiavi esterne, non basta a mettere in fila due operazioni: PostgreSQL può
#   perderlo se nello stesso istante un salvataggio sposta la riga. Perciò il lotto e la singola etichetta si
#   mettono in fila sul vino, e chi accetta un'etichetta la tiene FOR SHARE.
# - Se aspettando un blocco serve una riga che viene prima, si lasciano i blocchi e si ricomincia.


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


def lock_winery_for_invitation(cur, winery_id: int | None) -> dict | None:
    """Prima di creare un invito: aspetta le revoche in corso nella cantina e ferma quelle successive."""
    cur.execute("SELECT owner_user_id FROM wineries WHERE id=%s FOR SHARE", (winery_id,))
    return cur.fetchone()


def lock_qr(cur, qr_item_id: int) -> None:
    """Prima del vino: la nuova etichetta usa anche il suo QR."""
    cur.execute("SELECT id FROM qr_items WHERE id=%s FOR NO KEY UPDATE", (qr_item_id,))


def _lock_sender(cur, inviter_id: int) -> None:
    """Un solo nuovo invito o reinvio alla volta per chi invita, fino al commit. Va preso prima degli inviti, mai dopo."""
    cur.execute("SELECT pg_advisory_xact_lock(hashtextextended('qrf:invite-sender:' || %s::text, 0))", (int(inviter_id),))


def _lock_invites(cur, condition: str, params: tuple) -> None:
    cur.execute(f"SELECT id FROM invites WHERE {condition} ORDER BY id FOR UPDATE", params)
    cur.fetchall()


def create_invitation(*, invite_type: str, inviter: Mapping[str, Any], recipient_email: str,
                      winery_id: int | None, wine_id: int | None = None, label_id: int | None = None,
                      studio_id: int | None = None, permissions: Mapping[str, Any] | None = None,
                      ttl_days: int = 14) -> dict[str, Any]:
    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            result = _create(cur, invite_type=invite_type, inviter=inviter, recipient_email=recipient_email,
                             winery_id=winery_id, wine_id=wine_id, label_id=label_id, studio_id=studio_id,
                             permissions=permissions, ttl_days=ttl_days)
        conn.commit()
    return result


def _create(cur, *, invite_type: str, inviter: Mapping[str, Any], recipient_email: str,
            winery_id: int | None, wine_id: int | None, label_id: int | None, studio_id: int | None,
            permissions: Mapping[str, Any] | None, ttl_days: int = 14) -> dict[str, Any]:
    kind = (invite_type or "").strip().lower()
    email = "".join((recipient_email or "").split()).lower()
    if kind not in INVITE_TYPES or "@" not in email:
        raise HTTPException(422, "Dati invito non validi")
    if (kind == "label" and not label_id) or (kind == "wine" and not wine_id):
        raise HTTPException(422, "Indica il numero dell'etichetta" if kind == "label" else "Indica il numero del vino")
    if not 1 <= int(ttl_days) <= 30:
        raise HTTPException(422, "Scadenza invito non valida")
    perms = normalize_permissions(permissions)
    raw = secrets.token_urlsafe(32)
    digest = token_hash(raw)
    now = datetime.now(timezone.utc)
    actor_id, role = int(inviter.get("id") or 0), str(inviter.get("role") or "").lower()
    winery = None
    if winery_id is not None:
        winery = lock_winery_for_invitation(cur, winery_id)
    if kind == "winery" and role == "studio" and winery_id is None:
        pass
    elif not winery:
        raise HTTPException(404, "Cantina non trovata")
    elif role != "winery" or actor_id != int(winery["owner_user_id"]):
        raise HTTPException(403, "Solo la cantina proprietaria può creare questo invito")
    _lock_sender(cur, actor_id)
    cur.execute("SELECT count(*) n FROM invites WHERE inviter_user_id=%s AND created_at>now()-interval '1 hour'",(actor_id,))
    if int(cur.fetchone()["n"]) >= 20: raise HTTPException(429,"Troppi inviti: riprova più tardi")
    if label_id:
        cur.execute("SELECT 1 FROM wine_labels WHERE id=%s AND winery_id=%s", (label_id, winery_id))
        if not cur.fetchone(): raise HTTPException(404, "Etichetta non trovata")
    if wine_id:
        cur.execute("SELECT 1 FROM wine_labels WHERE wine_id=%s AND winery_id=%s LIMIT 1", (wine_id, winery_id))
        if not cur.fetchone(): raise HTTPException(404, "Vino non trovato")
    # Prima si prendono per id: UPDATE da solo le prenderebbe come le trova. Un reinvio le tiene già.
    cur.execute(
        """UPDATE invites SET status='revoked',revoked_at=now(),revoked_by_user_id=%s
           WHERE id IN (SELECT id FROM invites
             WHERE inviter_user_id=%s AND lower(invitee_email)=%s AND invite_type=%s
               AND winery_id IS NOT DISTINCT FROM %s AND label_id IS NOT DISTINCT FROM %s
               AND wine_id IS NOT DISTINCT FROM %s AND status='pending' ORDER BY id FOR UPDATE)""",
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


def _add_grant(cur, *, invite_id: int, user_id: int, scope_type: str, scope_id: int, perms: Mapping[str, Any]) -> None:
    cur.execute(
        """INSERT INTO invitation_grants(invitation_id,user_id,scope_type,scope_id,permissions)
           VALUES(%s,%s,%s,%s,%s::jsonb)""",
        (invite_id, user_id, scope_type, scope_id, json.dumps(perms)),
    )


def _assign_label(cur, *, invite_id: int, label_id: int, user_id: int, perms: Mapping[str, bool]) -> None:
    """Assegna l'etichetta aggiungendo i diritti dell'invito a quelli presenti, e registra la concessione.

    La concessione ricorda in `before` i diritti dati a mano dalla cantina: la revoca li rimette com'erano.
    """
    cur.execute(
        """SELECT lc.can_view,lc.can_edit,lc.can_media,lc.can_export,
                  (SELECT jsonb_build_object('before',g.permissions->'before') FROM invitation_grants g
                   WHERE g.scope_type='label' AND g.scope_id=lc.wine_label_id AND g.user_id=lc.collaborator_user_id
                     AND g.active AND (lc.created_at IS NULL OR g.created_at >= lc.created_at - make_interval(secs => %s))
                   ORDER BY g.id LIMIT 1) AS invited,
                  EXISTS (SELECT 1 FROM invites i WHERE i.status='accepted' AND i.invite_type='label' AND i.id<>%s
                            AND i.label_id=lc.wine_label_id AND i.accepted_by_user_id=lc.collaborator_user_id
                            AND i.audit_metadata->>'legacy_table' IS DISTINCT FROM 'studio_invites'
                            AND (lc.created_at IS NULL OR i.accepted_at >= lc.created_at - make_interval(secs => %s))
                            AND NOT EXISTS (SELECT 1 FROM invitation_grants g WHERE g.invitation_id=i.id)) AS historic
           FROM label_collaborators lc
           WHERE lc.wine_label_id=%s AND lc.collaborator_user_id=%s AND lc.active FOR UPDATE OF lc""",
        (SAME_MOMENT_SECONDS, invite_id, SAME_MOMENT_SECONDS, label_id, user_id),
    )
    current = cur.fetchone()
    before = None
    if current and current["invited"]:
        before = current["invited"]["before"]
    elif current and not current["historic"]:
        before = {key: bool(current[key]) for key in ("can_view", "can_edit", "can_media", "can_export")}
    _add_grant(cur, invite_id=invite_id, user_id=user_id, scope_type="label", scope_id=label_id,
               perms={**perms, "before": before} if before else perms)
    cur.execute(
        """INSERT INTO label_collaborators(wine_label_id,collaborator_user_id,role,can_view,can_edit,
             can_media,can_publish,can_export,commission_rate,active,created_at,updated_at)
           VALUES(%s,%s,'studio',%s,%s,%s,FALSE,%s,0,TRUE,now(),now())
           ON CONFLICT(wine_label_id,collaborator_user_id) WHERE active=TRUE DO UPDATE SET
             can_view=label_collaborators.can_view OR excluded.can_view,
             can_edit=label_collaborators.can_edit OR excluded.can_edit,
             can_media=label_collaborators.can_media OR excluded.can_media,
             can_export=label_collaborators.can_export OR excluded.can_export,
             can_publish=FALSE,updated_at=now()""",
        (label_id, user_id, perms["can_view"], perms["can_edit"], perms["can_edit"], perms["can_view"]),
    )


# Collegamento nato da inviti a etichette o vini, senza altre decisioni della cantina.
_BORN_FROM_INVITES = """NOT COALESCE(sc.can_create,FALSE)
             AND EXISTS (SELECT 1 FROM invites i WHERE i.accepted_by_user_id=sc.studio_user_id
                           AND i.audit_metadata->>'created_link_id'=sc.id::text)
             AND NOT EXISTS (SELECT 1 FROM invites i JOIN invitation_grants g ON g.invitation_id=i.id AND g.active
                             WHERE i.status='accepted' AND i.winery_id=sc.winery_id
                               AND ((i.invite_type IN ('studio','collaborator') AND i.accepted_by_user_id=sc.studio_user_id)
                                 OR (i.invite_type='winery' AND i.inviter_user_id=sc.studio_user_id)))"""


def _remember_link(cur, *, invite_id: int, link_id: int) -> None:
    """La revoca toglie anche il collegamento, ma solo se è nato da questi inviti."""
    cur.execute(
        """UPDATE invites SET audit_metadata=COALESCE(audit_metadata,'{}'::jsonb)
                                             ||jsonb_build_object('created_link_id',%s::bigint) WHERE id=%s""",
        (link_id, invite_id),
    )


def _require_current_inviter(cur, *, invite: Mapping[str, Any], winery_id: int) -> None:
    """Chi ha invitato deve essere ancora il titolare della cantina."""
    cur.execute(
        """SELECT 1 FROM wineries w JOIN users u ON u.id=%s
           WHERE w.id=%s AND (w.owner_user_id=u.id OR u.role='admin')""",
        (invite["inviter_user_id"], winery_id),
    )
    if not cur.fetchone():
        raise HTTPException(409, OUTDATED_INVITE)


def _link_for_labels(cur, *, invite: Mapping[str, Any], winery_id: int, user_id: int, perms: Mapping[str, bool]) -> None:
    """Un'etichetta si assegna solo a uno studio collegato: se manca, crea il collegamento minimo.

    Da solo non apre alcun vino e non permette di crearne. Un collegamento deciso dalla cantina non cambia;
    uno nato da un invito in sola lettura passa a modifica se il nuovo invito la concede.
    """
    held = "SELECT id,can_edit FROM studio_clients WHERE studio_user_id=%s AND winery_id=%s FOR UPDATE"
    cur.execute(held, (user_id, winery_id))
    link = cur.fetchone()
    if not link:
        _require_current_inviter(cur, invite=invite, winery_id=winery_id)
        cur.execute(
            """INSERT INTO studio_clients(studio_user_id,winery_id,can_view,can_edit,can_create,created_at)
               VALUES(%s,%s,%s,%s,FALSE,extract(epoch from now())::bigint)
               ON CONFLICT(studio_user_id,winery_id) DO NOTHING RETURNING id""",
            (user_id, winery_id, perms["can_view"], perms["can_edit"]),
        )
        created = cur.fetchone()
        if created:
            _remember_link(cur, invite_id=invite["id"], link_id=created["id"])
            return
        # Il collegamento è nato mentre aspettavamo: va tenuto come gli altri, così un cambio di profilo vede
        # questo affidamento, e segue la stessa regola di uno trovato subito, come se le risposte fossero in fila.
        cur.execute(held, (user_id, winery_id))
        link = cur.fetchone()
        if not link:
            raise HTTPException(409, "La cantina sta cambiando questo accesso: riprova tra poco")
    if perms["can_edit"] and not link["can_edit"]:
        cur.execute(
            f"""UPDATE studio_clients sc SET can_edit=TRUE WHERE sc.id=%s AND {_BORN_FROM_INVITES}
                  AND NOT EXISTS (SELECT 1 FROM invites i JOIN invitation_grants g ON g.invitation_id=i.id AND g.active
                                  WHERE i.accepted_by_user_id=sc.studio_user_id
                                    AND i.audit_metadata->>'created_link_id'=sc.id::text
                                    AND (g.permissions->>'can_edit')::boolean
                                    AND (g.scope_type='wine' OR EXISTS (
                                         SELECT 1 FROM label_collaborators lc WHERE lc.active
                                           AND lc.wine_label_id=g.scope_id AND lc.collaborator_user_id=g.user_id)))
                RETURNING id""",
            (link["id"],),
        )
        if cur.fetchone():
            _remember_link(cur, invite_id=invite["id"], link_id=link["id"])


def _wine_invitations(cur, wine_id: int) -> set[int]:
    cur.execute("SELECT DISTINCT invitation_id FROM invitation_grants WHERE scope_type='wine' AND scope_id=%s AND active",
                (wine_id,))
    return {int(row["invitation_id"]) for row in cur.fetchall()}


def lock_wine_for_new_label(cur, *, wine_id: int, winery_id: int, person_id: int = 0) -> None:
    """Ferma fino al commit ciò che la nuova etichetta legge: inviti al vino, vino, collegamenti.

    Segue l'ordine unico, dagli inviti in poi: il QR va già preso con lock_qr. Le modifiche in corso si
    aspettano, quelle successive aspettano noi. `person_id` è chi riceverà l'etichetta, oltre agli invitati.
    """
    # Questa lettura apre anche la transazione: senza, il blocco qui sotto lascerebbe subito tutte le righe.
    known = _wine_invitations(cur, wine_id)
    while True:
        with cur.connection.transaction():
            cur.execute("SELECT id FROM invites WHERE id=ANY(%s) ORDER BY id FOR SHARE", (sorted(known),))
            cur.execute("SELECT id FROM qr_wines WHERE id=%s FOR UPDATE", (wine_id,))
            current = _wine_invitations(cur, wine_id)
            if current <= known:
                break
            # Un invito è stato accettato mentre aspettavamo il vino: prenderlo adesso sarebbe fuori ordine.
            # Si lasciano i blocchi e si ricomincia; con il vino fermo non ne arrivano altri.
            raise Rollback()
        known = current
    cur.execute(
        """SELECT studio_user_id FROM studio_clients
           WHERE winery_id=%s AND (studio_user_id=%s OR studio_user_id IN (
               SELECT user_id FROM invitation_grants WHERE scope_type='wine' AND scope_id=%s AND active))
           ORDER BY studio_user_id FOR SHARE""",
        (winery_id, person_id, wine_id),
    )


def _require_locked(cur, table: str, condition: str, params: tuple, strength: str) -> None:
    """Errore se questa transazione non tiene già la riga con almeno questo blocco. Non aspetta mai.

    Chiedere un blocco che si ha già non cambia la riga; prenderlo adesso ne cambia `xmax`, e il punto di
    ripristino lo annulla. Un blocco condiviso può cambiare `xmax` anche se un altro lo prende nello stesso
    istante: per questo si riprova.
    """
    seen = f"SELECT xmax::text AS holder FROM {table} WHERE {condition}"
    try:
        for _ in range(5):
            with cur.connection.transaction():
                cur.execute(seen, params)
                before = cur.fetchone()
                cur.execute(f"SELECT 1 FROM {table} WHERE {condition} FOR {strength} NOWAIT", params)
                cur.execute(seen, params)
                if before and before == cur.fetchone():
                    return
                raise Rollback()
    except errors.LockNotAvailable:
        pass
    raise RuntimeError(f"Nuova etichetta senza i blocchi di lock_wine_for_new_label: {table}")


def assign_wine_invitees(cur, *, wine_id: int, label_id: int) -> None:
    """Una nuova etichetta spetta anche a chi è stato invitato a tutto il vino.

    Non vale se nel frattempo la cantina ha tolto allo studio le etichette di quel vino.
    Prima di creare l'etichetta va chiamata lock_wine_for_new_label: senza i blocchi su vino e collegamenti
    non si affida nulla. Qui non si prendono, sarebbe fuori ordine.
    """
    _require_locked(cur, "qr_wines", "id=%s", (wine_id,), "UPDATE")
    cur.execute(
        """SELECT g.invitation_id,g.user_id,g.permissions,sc.winery_id
           FROM invitation_grants g
           JOIN wine_labels wl ON wl.id=%s AND wl.wine_id=g.scope_id
           JOIN studio_clients sc ON sc.studio_user_id=g.user_id AND sc.winery_id=wl.winery_id AND sc.can_view
           WHERE g.scope_type='wine' AND g.scope_id=%s AND g.active
             AND (NOT EXISTS (SELECT 1 FROM wine_labels o WHERE o.wine_id=g.scope_id AND o.id<>wl.id)
                  OR EXISTS (SELECT 1 FROM wine_labels o JOIN label_collaborators lc ON lc.wine_label_id=o.id
                             WHERE o.wine_id=g.scope_id AND lc.collaborator_user_id=g.user_id AND lc.active))
           ORDER BY g.id""",
        (label_id, wine_id),
    )
    grants = cur.fetchall() or []
    for link in sorted({(grant["winery_id"], grant["user_id"]) for grant in grants}):
        _require_locked(cur, "studio_clients", "winery_id=%s AND studio_user_id=%s", link, "SHARE")
    for grant in grants:
        _assign_label(cur, invite_id=grant["invitation_id"], label_id=label_id, user_id=grant["user_id"],
                      perms=normalize_permissions(grant["permissions"]))


def _other_winery_invites(cur, *, invite_id: int, winery_id: int, studio_id: int, link: Mapping[str, Any]) -> list:
    """Altri inviti validi che reggono il collegamento attuale, con i diritti dati a mano che ricordano in `before`."""
    created_at = link.get("created_at")
    # Un invito accettato prima che il collegamento attuale nascesse era già stato chiuso.
    cur.execute(
        """SELECT i.permissions_json,
                  (SELECT g.permissions->'before' FROM invitation_grants g
                   WHERE g.invitation_id=i.id AND g.active AND g.scope_type='winery') AS before
           FROM invites i
           WHERE i.id<>%s AND i.status='accepted' AND i.winery_id=%s
             AND CASE WHEN i.invite_type='winery' OR i.inviter_role='studio' THEN i.inviter_user_id=%s
                      ELSE i.accepted_by_user_id=%s
                       AND (i.invite_type='studio' OR i.audit_metadata->>'legacy_table'='studio_invites'
                            OR (i.invite_type='collaborator' AND EXISTS (
                                SELECT 1 FROM invitation_grants g WHERE g.invitation_id=i.id AND g.active
                                  AND (g.permissions->>'link_id')::bigint=%s))) END
             AND (EXISTS (SELECT 1 FROM invitation_grants g WHERE g.invitation_id=i.id AND g.active)
                  OR NOT EXISTS (SELECT 1 FROM invitation_grants g WHERE g.invitation_id=i.id))
             AND (%s::bigint IS NULL OR extract(epoch FROM i.accepted_at) >= %s::bigint - %s)
           ORDER BY i.id""",
        (invite_id, winery_id, studio_id, studio_id, link.get("id"), created_at, created_at, SAME_MOMENT_SECONDS),
    )
    return cur.fetchall()


def _link_collaborator(cur, *, invite: Mapping[str, Any], winery_id: int, user_id: int,
                       perms: Mapping[str, bool]) -> dict[str, Any]:
    """Collega il collaboratore alla cantina e restituisce la concessione da registrare.

    Un collegamento già presente riceve i permessi dell'invito in aggiunta ai suoi. La concessione ricorda
    in `before` i diritti dati a mano dalla cantina: la revoca li rimette com'erano.
    """
    _require_current_inviter(cur, invite=invite, winery_id=winery_id)
    cur.execute(
        """INSERT INTO studio_clients(studio_user_id,winery_id,can_view,can_edit,can_create,created_at)
           VALUES(%s,%s,%s,%s,%s,extract(epoch from now())::bigint)
           ON CONFLICT(studio_user_id,winery_id) DO NOTHING RETURNING id""",
        (user_id, winery_id, perms["can_view"], perms["can_edit"], perms["can_create"]),
    )
    created = cur.fetchone()
    if created:
        return {**perms, "link_id": created["id"]}
    cur.execute("SELECT * FROM studio_clients WHERE studio_user_id=%s AND winery_id=%s FOR UPDATE", (user_id, winery_id))
    link = cur.fetchone()
    if not link:
        raise HTTPException(409, "La cantina sta cambiando questo accesso: riprova tra poco")
    others = _other_winery_invites(cur, invite_id=invite["id"], winery_id=winery_id, studio_id=user_id, link=link)
    if others:
        before = next((row["before"] for row in others if row["before"]), None)
    else:
        before = {key: bool(link[key]) for key in ("can_view", "can_edit", "can_create")}
    cur.execute(
        """UPDATE studio_clients SET can_view=can_view OR %s,can_edit=can_edit OR %s,can_create=can_create OR %s
           WHERE id=%s""",
        (perms["can_view"], perms["can_edit"], perms["can_create"], link["id"]),
    )
    return {**perms, "link_id": link["id"], **({"before": before} if before else {})}


def _grant(cur, invite: dict, user_id: int) -> tuple[str, int]:
    perms = normalize_permissions(invite.get("permissions_json"))
    kind = invite["invite_type"]
    if kind in {"studio", "winery", "collaborator"}:
        if kind == "winery" and not invite.get("winery_id"):
            cur.execute("SELECT id FROM wineries WHERE owner_user_id=%s FOR NO KEY UPDATE",(user_id,)); owned=cur.fetchone()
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
        else:
            perms = _link_collaborator(cur, invite=invite, winery_id=scope_id, user_id=user_id, perms=perms)
    elif kind == "label":
        scope_type, scope_id = "label", int(invite["label_id"])
        cur.execute("SELECT winery_id FROM wine_labels WHERE id=%s", (scope_id,))
        place = cur.fetchone()
    else:
        scope_type, scope_id = "wine", int(invite["wine_id"])
        # In fila con la creazione delle etichette: nessuna nuova etichetta resta esclusa.
        cur.execute("SELECT winery_id FROM qr_wines WHERE id=%s FOR UPDATE", (scope_id,))
        place = cur.fetchone()
    if scope_type != "winery":
        if not place or invite.get("winery_id") not in (None, place["winery_id"]):
            raise HTTPException(409, OUTDATED_INVITE)
        _link_for_labels(cur, invite=invite, winery_id=place["winery_id"], user_id=user_id, perms=perms)
    if scope_type == "label":
        # In fila con chi affida o ritira la stessa etichetta: vedi l'ordine dei blocchi in cima.
        cur.execute("SELECT 1 FROM wine_labels WHERE id=%s FOR SHARE", (scope_id,))
        _assign_label(cur, invite_id=invite["id"], label_id=scope_id, user_id=user_id, perms=perms)
        return scope_type, scope_id
    if scope_type == "wine":
        cur.execute("SELECT id FROM wine_labels WHERE wine_id=%s AND winery_id=%s ORDER BY id", (scope_id, place["winery_id"]))
        for label in cur.fetchall():
            _assign_label(cur, invite_id=invite["id"], label_id=label["id"], user_id=user_id, perms=perms)
    _add_grant(cur, invite_id=invite["id"], user_id=user_id, scope_type=scope_type, scope_id=scope_id, perms=perms)
    return scope_type, scope_id


def decide_invitation(*, raw: str, user: Mapping[str, Any], decision: str) -> dict[str, Any]:
    digest = validate_token(raw)
    return _decide(user=user, decision=decision, token_digest=digest)


def decide_invitation_by_id(*, invite_id: int, user: Mapping[str, Any], decision: str) -> dict[str, Any]:
    return _decide(user=user, decision=decision, invite_id=int(invite_id))


def _lock_own_winery(cur, *, invite: Mapping[str, Any] | None, user_id: int) -> None:
    """Un invito dello studio non dice ancora quale cantina: è quella di chi accetta, e viene prima dell'invito."""
    if invite and invite["invite_type"] == "winery" and not invite["winery_id"]:
        cur.execute("SELECT id FROM wineries WHERE owner_user_id=%s ORDER BY id FOR NO KEY UPDATE", (user_id,))


def _lock_replaced_invite(cur, *, invite: Mapping[str, Any] | None) -> None:
    """Un invito reinviato ricorda quello che sostituisce, che è nato prima: si ferma prima, in ordine di id.

    Accettando, la riga dell'invito cambia due volte e PostgreSQL ferma da sé anche quella sostituita:
    in quel momento sarebbe fuori ordine.
    """
    if invite and invite.get("supersedes_invite_id"):
        cur.execute("SELECT id FROM invites WHERE id=%s FOR KEY SHARE", (invite["supersedes_invite_id"],))


def _already_answered(cur, *, invite: Mapping[str, Any], actor_id: int, email: str, decision: str) -> bool:
    """La stessa persona ripete la stessa risposta, per esempio con un doppio clic: vale la prima.

    Un accesso nel frattempo revocato non risulta più accettato.
    """
    if decision == "reject":
        return invite["status"] == "rejected" and email == str(invite["invitee_email"]).lower()
    if invite["status"] != "accepted" or int(invite.get("accepted_by_user_id") or 0) != actor_id:
        return False
    cur.execute("SELECT 1 FROM invitation_grants WHERE invitation_id=%s AND user_id=%s AND active LIMIT 1",
                (invite["id"], actor_id))
    return cur.fetchone() is not None


def _decide(*, user: Mapping[str, Any], decision: str,
            token_digest: str | None = None, invite_id: int | None = None) -> dict[str, Any]:
    if decision not in {"accept", "reject"}:
        raise HTTPException(422, "Decisione non valida")
    actor_id, email = int(user.get("id") or 0), str(user.get("email") or "").strip().lower()
    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            if invite_id is None:
                cur.execute("SELECT * FROM invites WHERE token_hash=%s", (token_digest,))
            else:
                cur.execute("SELECT * FROM invites WHERE id=%s", (invite_id,))
            found = cur.fetchone()
            if decision == "accept":
                _lock_own_winery(cur, invite=found, user_id=actor_id)
                _lock_replaced_invite(cur, invite=found)
            cur.execute("SELECT * FROM invites WHERE id=%s FOR UPDATE", (found["id"] if found else None,))
            invite = cur.fetchone()
            if not invite: raise HTTPException(404, "Invito non valido")
            invite = dict(invite)
            if invite["status"] != "pending":
                if _already_answered(cur, invite=invite, actor_id=actor_id, email=email, decision=decision):
                    return invite
                raise HTTPException(409, f"Invito {invite['status']}")
            if invite["expires_at"] <= datetime.now(timezone.utc):
                cur.execute("UPDATE invites SET status='expired' WHERE id=%s", (invite["id"],)); conn.commit()
                raise HTTPException(410, "Invito scaduto")
            if email != str(invite["invitee_email"]).lower():
                raise HTTPException(403, "Accedi con l’indirizzo email destinatario dell’invito")
            cur.execute("SELECT email_verified,role FROM users WHERE id=%s",(actor_id,)); account=cur.fetchone()
            if not account or not int(account.get("email_verified") or 0):
                raise HTTPException(403,"Verifica l’indirizzo email prima di accettare")
            expected_role = str(invite.get("target_role") or "")
            allowed_roles = {expected_role, "admin"}
            if expected_role == "collaborator":
                # Chi si registra dall'invito ha un account studio, che nell'app ha gli stessi diritti di un collaboratore.
                allowed_roles.add("studio")
            if expected_role and str(account.get("role") or "") not in allowed_roles:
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


def _was_sent(invite: Mapping[str, Any]) -> bool:
    """Falso solo per un invito nato con un'etichetta o un vino e mai reinviato: nessuno ne ha visto il link.

    Gli inviti di prima dell'unificazione erano partiti, ma non hanno il conto degli invii.
    """
    return bool(invite["send_attempts"] or invite["last_sent_at"] or invite["legacy_token"] or _from_studio_invites(invite))


def revoke_or_resend(*, invite_id: int, actor: Mapping[str, Any], resend: bool = False) -> dict[str, Any]:
    """Annulla un invito in attesa o lo sostituisce. Tutto o niente: se il nuovo non nasce, il vecchio resta."""
    actor_id = int(actor.get("id") or 0)
    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("SELECT inviter_user_id FROM invites WHERE id=%s", (invite_id,))
            row = cur.fetchone()
            if not row or int(row["inviter_user_id"]) != actor_id:
                raise HTTPException(404, "Invito non trovato")
            if resend:
                cur.execute("SELECT winery_id FROM invites WHERE id=%s", (invite_id,))
                lock_winery_for_invitation(cur, (cur.fetchone() or {}).get("winery_id"))
                _lock_sender(cur, actor_id)
            _lock_invites(cur, """id=%s OR (status='pending' AND inviter_user_id=%s AND lower(invitee_email)=
                                  (SELECT lower(o.invitee_email) FROM invites o WHERE o.id=%s))""",
                          (invite_id, actor_id, invite_id))
            cur.execute("SELECT * FROM invites WHERE id=%s", (invite_id,))
            old = cur.fetchone()
            if not old:
                raise HTTPException(404, "Invito non trovato")
            if old["status"] not in ({"pending", "expired"} if resend else {"pending"}):
                raise HTTPException(409, "Questo invito non è più in attesa: potrebbe essere già stato reinviato, "
                                         "accettato o annullato. Se è stato reinviato, vale il link più recente.")
            last_sent = old.get("last_sent_at")
            if resend and last_sent and datetime.now(timezone.utc) - last_sent < RESEND_INTERVAL:
                raise HTTPException(429, "Email appena inviata: attendi un minuto prima di reinviarla. "
                                         "Il link già inviato resta valido.")
            cur.execute("UPDATE invites SET status='revoked',revoked_at=now(),revoked_by_user_id=%s WHERE id=%s",
                        (actor_id, invite_id))
            _audit(cur, "invitation_revoked", actor_id, invite_id)
            result = {"id": invite_id, "status": "revoked"}
            if resend:
                result = _create(cur, invite_type=old["invite_type"], inviter=actor,
                                 recipient_email=old["invitee_email"], winery_id=old["winery_id"],
                                 wine_id=old["wine_id"], label_id=old["label_id"], studio_id=old["studio_id"],
                                 permissions=old["permissions_json"])
                # Prenota l'invio; record_delivery lo conferma o lo libera.
                cur.execute("UPDATE invites SET last_sent_at=now(),supersedes_invite_id=%s WHERE id=%s",
                            (invite_id, result["id"]))
                result["previous_sent"] = _was_sent(old)
        conn.commit()
    return result


def record_delivery(*, invite_id: int, sent: bool) -> None:
    """Annota l'esito dell'email: un invio non riuscito si può ripetere subito. Non blocca mai l'utente."""
    try:
        with pg() as conn:
            with conn.cursor() as cur:
                cur.execute("UPDATE invites SET last_sent_at=CASE WHEN %s THEN now() END WHERE id=%s", (sent, invite_id))
            conn.commit()
    except Exception as exc:
        logger.error("invitation delivery not recorded: reason=%s", type(exc).__name__)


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


def lock_winery_invitations(cur, *, winery_id: int, studio_id: int) -> None:
    """Primo passo di ogni revoca: mette in fila revoche, nuovi inviti e accettazioni della stessa cantina."""
    cur.execute("SELECT id FROM wineries WHERE id=%s FOR NO KEY UPDATE", (winery_id,))
    _lock_invites(cur, "winery_id=%s OR (winery_id IS NULL AND inviter_user_id=%s)", (winery_id, studio_id))


def close_studio_invitations(cur, *, winery_id: int, studio_id: int, actor_id: int) -> list[int]:
    """Allinea gli inviti alla chiusura del legame con la cantina. Restituisce gli inviti in attesa annullati.

    Usata da entrambe le revoche (Centro inviti e impostazioni cantina), dopo lock_winery_invitations.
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
    cur.execute(
        """UPDATE invites SET status='revoked',revoked_at=now(),revoked_by_user_id=%s
           WHERE status='pending' AND expires_at>now()
             AND ((winery_id=%s AND lower(invitee_email)=(SELECT lower(u.email) FROM users u WHERE u.id=%s))
                  OR (invite_type='winery' AND inviter_user_id=%s
                      AND (winery_id=%s OR (winery_id IS NULL AND lower(invitee_email)=
                           (SELECT lower(u.email) FROM wineries w JOIN users u ON u.id=w.owner_user_id WHERE w.id=%s)))))
           RETURNING id""",
        (actor_id, winery_id, studio_id, studio_id, winery_id, winery_id),
    )
    return sorted(int(row["id"]) for row in cur.fetchall())


def _close_winery_link(cur, *, actor_id: int, invite: Mapping[str, Any], winery_id: int, studio_id: int,
                       only_if_created_by_invite: bool = False,
                       collaborator: Mapping[str, Any] | None = None) -> tuple[bool, bool, list[int]]:
    """Chiude cantina ed etichette come le impostazioni cantina.

    `collaborator` è la concessione di un invito da collaboratore: si toglie solo ciò che aveva dato.
    Restituisce (chiuso, mantenuto da altri inviti, inviti in attesa annullati).
    """
    cur.execute("SELECT * FROM studio_clients WHERE winery_id=%s AND studio_user_id=%s FOR UPDATE", (winery_id, studio_id))
    link = cur.fetchone()
    if not link or (collaborator and int(collaborator["link_id"]) != int(link["id"])):
        return False, False, []
    created_at = link.get("created_at")
    if only_if_created_by_invite and (
        created_at is None or not invite.get("accepted_at")
        or abs(invite["accepted_at"].timestamp() - created_at) > SAME_MOMENT_SECONDS
    ):
        return False, False, []
    others = _other_winery_invites(cur, invite_id=invite["id"], winery_id=winery_id, studio_id=studio_id, link=link)
    by_hand = [row["before"] for row in others] + [(collaborator or {}).get("before")]
    remaining = _remaining_permissions(others + [{"permissions_json": rights} for rights in by_hand if rights])
    if remaining and collaborator:
        # Un permesso che l'invito non dava è stato aggiunto dalla cantina: resta.
        remaining = {key: value or not collaborator.get(key) for key, value in remaining.items()}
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
        return False, True, []
    cur.execute(
        """UPDATE label_collaborators lc SET active=FALSE,can_view=FALSE,can_edit=FALSE,can_media=FALSE,
                  can_export=FALSE,can_publish=FALSE,updated_at=now()
           FROM wine_labels wl WHERE lc.wine_label_id=wl.id AND wl.winery_id=%s
             AND lc.collaborator_user_id=%s AND lc.active""",
        (winery_id, studio_id),
    )
    cur.execute("DELETE FROM studio_clients WHERE winery_id=%s AND studio_user_id=%s", (winery_id, studio_id))
    return True, False, close_studio_invitations(cur, winery_id=winery_id, studio_id=studio_id, actor_id=actor_id)


def _close_label(cur, *, actor_id: int, invite: Mapping[str, Any], label_id: int, user_id: int) -> tuple[bool, bool, list[int]]:
    cur.execute(
        "SELECT created_at FROM label_collaborators WHERE wine_label_id=%s AND collaborator_user_id=%s AND active FOR UPDATE",
        (label_id, user_id),
    )
    assignment = cur.fetchone()
    if not assignment:
        return False, False, []
    cur.execute(
        """SELECT i.permissions_json FROM invites i
           WHERE i.id<>%s AND i.status='accepted' AND i.accepted_by_user_id=%s AND ((i.invite_type='label' AND i.label_id=%s
             AND (EXISTS (SELECT 1 FROM invitation_grants g WHERE g.invitation_id=i.id AND g.active)
                  OR (NOT EXISTS (SELECT 1 FROM invitation_grants g WHERE g.invitation_id=i.id)
                      AND i.audit_metadata->>'legacy_table' IS DISTINCT FROM 'studio_invites'))
             AND (%s::timestamptz IS NULL OR i.accepted_at >= %s::timestamptz - make_interval(secs => %s)))
             OR (i.invite_type='wine' AND EXISTS (
                   SELECT 1 FROM invitation_grants g WHERE g.invitation_id=i.id AND g.active
                     AND g.scope_type='label' AND g.scope_id=%s
                     AND (%s::timestamptz IS NULL OR g.created_at >= %s::timestamptz - make_interval(secs => %s)))))""",
        (invite["id"], user_id, label_id, assignment["created_at"], assignment["created_at"], SAME_MOMENT_SECONDS,
         label_id, assignment["created_at"], assignment["created_at"], SAME_MOMENT_SECONDS),
    )
    invited = _remaining_permissions(cur.fetchall())
    cur.execute(
        """SELECT permissions->'before' AS before FROM invitation_grants
           WHERE invitation_id=%s AND scope_type='label' AND scope_id=%s AND user_id=%s
             AND (%s::timestamptz IS NULL OR created_at >= %s::timestamptz - make_interval(secs => %s))""",
        (invite["id"], label_id, user_id, assignment["created_at"], assignment["created_at"], SAME_MOMENT_SECONDS),
    )
    own = cur.fetchone()
    before = (own or {}).get("before") or {}
    if invited or before.get("can_view"):
        by_invite = invited or {"can_edit": False, "can_view": False}
        cur.execute(
            """UPDATE label_collaborators SET can_edit=can_edit AND %s,can_media=can_media AND %s,
                      can_export=can_export AND %s,updated_at=now()
               WHERE wine_label_id=%s AND collaborator_user_id=%s AND active""",
            (by_invite["can_edit"] or before.get("can_edit", False), by_invite["can_edit"] or before.get("can_media", False),
             by_invite["can_view"] or before.get("can_export", False), label_id, user_id),
        )
        return False, True, []
    cur.execute(
        """UPDATE label_collaborators SET active=FALSE,can_view=FALSE,can_edit=FALSE,can_media=FALSE,
                  can_publish=FALSE,can_export=FALSE,updated_at=now()
           WHERE wine_label_id=%s AND collaborator_user_id=%s AND active""",
        (label_id, user_id),
    )
    cur.execute(
        """UPDATE invites SET status='revoked',revoked_at=now(),revoked_by_user_id=%s
           WHERE status='pending' AND expires_at>now() AND invite_type='label' AND label_id=%s
             AND lower(invitee_email)=(SELECT lower(u.email) FROM users u WHERE u.id=%s) RETURNING id""",
        (actor_id, label_id, user_id),
    )
    return True, False, sorted(int(row["id"]) for row in cur.fetchall())


def _close_wine(cur, *, actor_id: int, wine_id: int, user_id: int) -> tuple[bool, bool, list[int]]:
    """Le etichette del vino hanno ciascuna la propria concessione; qui si annullano gli inviti in attesa."""
    cur.execute(
        """UPDATE invites SET status='revoked',revoked_at=now(),revoked_by_user_id=%s
           WHERE status='pending' AND expires_at>now() AND invite_type='wine' AND wine_id=%s
             AND lower(invitee_email)=(SELECT lower(u.email) FROM users u WHERE u.id=%s) RETURNING id""",
        (actor_id, wine_id, user_id),
    )
    return True, False, sorted(int(row["id"]) for row in cur.fetchall())


def _drop_unused_link(cur, *, actor_id: int, winery_id: int, user_id: int) -> bool:
    """Riduce, o toglie quando non serve più, il collegamento nato da inviti a etichette o vini. True se tolto."""
    cur.execute(
        f"""UPDATE studio_clients sc SET can_edit=FALSE
           WHERE sc.winery_id=%s AND sc.studio_user_id=%s AND sc.can_edit AND {_BORN_FROM_INVITES}
             AND NOT EXISTS (SELECT 1 FROM label_collaborators lc JOIN wine_labels wl ON wl.id=lc.wine_label_id
                             WHERE wl.winery_id=sc.winery_id AND lc.collaborator_user_id=sc.studio_user_id
                               AND lc.active AND lc.can_edit)
             AND NOT EXISTS (SELECT 1 FROM invitation_grants g JOIN qr_wines qw ON qw.id=g.scope_id
                             WHERE g.scope_type='wine' AND g.active AND g.user_id=sc.studio_user_id
                               AND qw.winery_id=sc.winery_id AND (g.permissions->>'can_edit')::boolean)""",
        (winery_id, user_id),
    )
    cur.execute(
        f"""DELETE FROM studio_clients sc
           WHERE sc.winery_id=%s AND sc.studio_user_id=%s AND {_BORN_FROM_INVITES}
             AND NOT EXISTS (SELECT 1 FROM label_collaborators lc JOIN wine_labels wl ON wl.id=lc.wine_label_id
                             WHERE wl.winery_id=sc.winery_id AND lc.collaborator_user_id=sc.studio_user_id AND lc.active)
             AND NOT EXISTS (SELECT 1 FROM invitation_grants g JOIN qr_wines qw ON qw.id=g.scope_id
                             WHERE g.scope_type='wine' AND g.active AND g.user_id=sc.studio_user_id
                               AND qw.winery_id=sc.winery_id)
           RETURNING sc.id""",
        (winery_id, user_id),
    )
    if not cur.fetchone():
        return False
    # Restano le concessioni di etichette già ritirate a mano: senza collegamento non reggono più nulla.
    cur.execute(
        """UPDATE invitation_grants g SET active=FALSE,revoked_at=now(),revoked_by_user_id=%s
           FROM invites i WHERE g.invitation_id=i.id AND g.active AND g.user_id=%s AND i.winery_id=%s""",
        (actor_id, user_id, winery_id),
    )
    return True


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

    Il risultato riporta `access_retained` se un altro invito valido concede ancora l'accesso e
    `pending_revoked` se sono stati annullati inviti in attesa.
    """
    actor_id = int(actor.get("id") or 0)
    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("SELECT * FROM invites WHERE id=%s", (invite_id,))
            invite = cur.fetchone()
            if not invite or int(invite["inviter_user_id"]) != actor_id:
                raise HTTPException(404, "Invito non trovato")
            while True:
                known = (invite["winery_id"], _linked_studio(invite))
                with cur.connection.transaction():
                    if invite["winery_id"]:
                        lock_winery_invitations(cur, winery_id=int(invite["winery_id"]), studio_id=known[1])
                    cur.execute("SELECT * FROM invites WHERE id=%s FOR UPDATE", (invite_id,))
                    invite = cur.fetchone()
                    if not invite:
                        raise HTTPException(404, "Invito non trovato")
                    if known == (invite["winery_id"], _linked_studio(invite)):
                        break
                    # Mentre aspettavamo, l'invito è stato accettato: solo ora si sa quale cantina e quale studio
                    # riguarda. La cantina viene prima degli inviti: si lasciano i blocchi e si ricomincia.
                    raise Rollback()
            if invite["status"] != "accepted":
                raise HTTPException(409, "Accesso non attivo")
            cur.execute(
                """UPDATE invitation_grants SET active=FALSE,revoked_at=now(),revoked_by_user_id=%s
                   WHERE invitation_id=%s AND active RETURNING user_id,scope_type,scope_id,permissions""",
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

            if invite["winery_id"] and invite["invite_type"] in {"label", "wine"}:
                cur.execute("SELECT 1 FROM studio_clients WHERE winery_id=%s AND studio_user_id=%s FOR UPDATE",
                            (invite["winery_id"], _linked_studio(invite)))
            closed = retained = False
            pending: list[int] = []
            for grant in grants:
                results = []
                if grant["scope_type"] == "label":
                    results.append(_close_label(cur, actor_id=actor_id, invite=invite, label_id=grant["scope_id"], user_id=grant["user_id"]))
                elif grant["scope_type"] == "winery" and invite["invite_type"] in {"studio", "winery"}:
                    results.append(_close_winery_link(cur, actor_id=actor_id, invite=invite, winery_id=grant["scope_id"],
                                                      studio_id=_linked_studio(invite) or int(grant["user_id"])))
                elif grant["scope_type"] == "wine" and not historic:
                    results.append(_close_wine(cur, actor_id=actor_id, wine_id=grant["scope_id"], user_id=grant["user_id"]))
                elif not historic and grant["permissions"].get("link_id"):
                    results.append(_close_winery_link(cur, actor_id=actor_id, invite=invite, winery_id=grant["scope_id"],
                                                      studio_id=int(grant["user_id"]), collaborator=grant["permissions"]))
                elif not historic:
                    # Vecchio invito da collaboratore, senza collegamento: la concessione è solo la riga appena chiusa.
                    results.append((True, False, []))
                if historic and grant["scope_type"] != "winery" and _from_studio_invites(invite) and invite.get("winery_id"):
                    results.append(_close_winery_link(cur, actor_id=actor_id, invite=invite, winery_id=int(invite["winery_id"]),
                                                      studio_id=_linked_studio(invite), only_if_created_by_invite=True))
                closed = closed or any(result[0] for result in results)
                retained = retained or any(result[1] for result in results)
                pending += [number for result in results for number in result[2]]
            if (invite["winery_id"] and invite["invite_type"] in {"label", "wine", "collaborator"}
                    and _drop_unused_link(cur, actor_id=actor_id, winery_id=int(invite["winery_id"]), user_id=_linked_studio(invite))):
                closed, retained = True, False
            _audit(cur, "invitation_access_revoked" if closed or retained else "invitation_access_already_closed",
                   actor_id, invite_id, {"grant_count": len(grants), "access_retained": retained, "historic": historic,
                    "pending_invite_ids": pending})
        conn.commit()
    if not closed and not retained:
        raise HTTPException(409, NOTHING_REVOKED)
    result = {"id": invite_id, "grants_revoked": len(grants)}
    if retained:
        result["access_retained"] = True
    if pending:
        result["pending_revoked"] = len(pending)
    return result
