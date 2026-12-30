from __future__ import annotations

from typing import Any, Mapping

from fastapi import HTTPException
from psycopg import Rollback
from psycopg.rows import dict_row

from qrfacile_app.db import pg
from qrfacile_app.services.invitations import close_studio_invitations, lock_winery_invitations


PERMISSION_PROFILES = {
    "view": {"can_view": True, "can_edit": False, "can_media": False, "can_export": False},
    "graphic": {"can_view": True, "can_edit": True, "can_media": True, "can_export": True},
}


def _actor_role(actor: Mapping[str, Any]) -> str:
    return str(actor.get("role") or "").strip().lower()


def _actor_id(actor: Mapping[str, Any]) -> int:
    return int(actor.get("id") or actor.get("user_id") or 0)


def _load_label_for_owner(cur, label_id: int, actor: Mapping[str, Any], *, lock: bool = False) -> dict[str, Any]:
    cur.execute(
        """
        SELECT wl.id AS label_id, wl.wine_id, wl.winery_id, w.owner_user_id
        FROM wine_labels wl
        JOIN wineries w ON w.id=wl.winery_id
        WHERE wl.id=%s
        LIMIT 1
        """ + ("FOR UPDATE OF wl" if lock else ""),
        (int(label_id),),
    )
    label = cur.fetchone()
    if not label:
        raise HTTPException(404, "Etichetta non trovata")
    role = _actor_role(actor)
    if role != "admin" and not (role == "winery" and _actor_id(actor) == int(label.get("owner_user_id") or 0)):
        raise HTTPException(403, "Solo la cantina proprietaria può gestire questa etichetta")
    return dict(label)


def _lock_label_and_studios(cur, label_id: int, actor: Mapping[str, Any], studio_user_id: int = 0) -> tuple[dict, list[int]]:
    """Ferma il vino, i collegamenti di chi ha l'etichetta e dello studio scelto, poi l'etichetta: ordine unico in invitations.py.

    Restituisce l'etichetta e i collegamenti fermati. Così un cambio di profilo, che prende il
    collegamento e poi tutti i suoi affidamenti, viene interamente prima o interamente dopo.
    """
    # Prima il permesso: chi non può gestire l'etichetta non ferma nessuno. Questa lettura apre anche la transazione,
    # senza la quale il blocco qui sotto non sarebbe un punto di ripristino e lascerebbe subito tutte le righe.
    label = _load_label_for_owner(cur, label_id, actor)
    # In fila con l'affidamento di tutto il lotto, che tiene le etichette solo FOR KEY SHARE: da solo non basta.
    cur.execute("SELECT id FROM qr_wines WHERE id=%s FOR NO KEY UPDATE", (label["wine_id"],))
    holders = "SELECT lc.collaborator_user_id FROM label_collaborators lc WHERE lc.wine_label_id=%s AND lc.active"
    while True:
        with cur.connection.transaction():
            cur.execute(
                f"""SELECT sc.id FROM studio_clients sc
                    WHERE sc.winery_id=%s AND (sc.studio_user_id=%s OR sc.studio_user_id IN ({holders}))
                    ORDER BY sc.studio_user_id FOR SHARE OF sc""",
                (label["winery_id"], int(studio_user_id), int(label_id)),
            )
            links = [int(row["id"]) for row in cur.fetchall()]
            label = _load_label_for_owner(cur, label_id, actor, lock=True)
            cur.execute(
                f"""SELECT 1 FROM studio_clients sc
                    WHERE sc.winery_id=%s AND NOT sc.id=ANY(%s) AND sc.studio_user_id IN ({holders}) LIMIT 1""",
                (label["winery_id"], links, int(label_id)),
            )
            if not cur.fetchone():
                break
            # Mentre aspettavamo l'etichetta è arrivato un altro studio: con l'etichetta ferma non ne arrivano più.
            raise Rollback()
    return label, links


def _current_studio(cur, label_id: int) -> dict[str, Any] | None:
    cur.execute(
        """
        SELECT lc.collaborator_user_id AS studio_user_id,
               COALESCE(NULLIF(s.company_name, ''), u.email) AS studio_name
        FROM label_collaborators lc
        JOIN users u ON u.id=lc.collaborator_user_id
        LEFT JOIN studios s ON s.user_id=u.id
        WHERE lc.wine_label_id=%s AND lc.active=TRUE AND lc.can_view=TRUE
        ORDER BY lc.updated_at DESC, lc.id DESC
        LIMIT 1
        """,
        (int(label_id),),
    )
    row = cur.fetchone()
    return dict(row) if row else None


def assign_studio_to_label(
    *,
    actor: Mapping[str, Any],
    label_id: int,
    studio_user_id: int,
    profile: str = "graphic",
) -> dict[str, Any]:
    profile = str(profile or "graphic").strip().lower()
    if profile not in PERMISSION_PROFILES:
        raise HTTPException(422, "Profilo permessi non valido")
    requested = PERMISSION_PROFILES[profile]

    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            label, links = _lock_label_and_studios(cur, label_id, actor, studio_user_id)
            cur.execute(
                """
                SELECT can_view, can_edit, can_create
                FROM studio_clients /* security-review: selection-only */
                WHERE winery_id=%s AND studio_user_id=%s AND can_view=TRUE AND id=ANY(%s)
                LIMIT 1
                """,
                (int(label["winery_id"]), int(studio_user_id), links),
            )
            general = cur.fetchone()
            old_studio = _current_studio(cur, label_id)
            if not general:
                raise HTTPException(422, "Lo studio non è collegato alla cantina")

            effective_view = bool(general.get("can_view") and requested["can_view"])
            effective_edit = bool(effective_view and general.get("can_edit") and requested["can_edit"])
            effective_media = bool(effective_edit and requested["can_media"])
            effective_export = bool(effective_view and requested["can_export"])

            cur.execute(
                """
                UPDATE label_collaborators
                SET active=FALSE, can_view=FALSE, can_edit=FALSE, can_media=FALSE,
                    can_export=FALSE, can_publish=FALSE, updated_at=now()
                WHERE wine_label_id=%s AND active=TRUE
                """,
                (int(label_id),),
            )
            cur.execute(
                """
                INSERT INTO label_collaborators (
                    wine_label_id, collaborator_user_id, role,
                    can_view, can_edit, can_media, can_export, can_publish,
                    commission_rate, active, created_at, updated_at
                ) VALUES (%s,%s,'studio',%s,%s,%s,%s,FALSE,0,TRUE,now(),now())
                ON CONFLICT (wine_label_id, collaborator_user_id) WHERE active=TRUE
                DO UPDATE SET role='studio', can_view=EXCLUDED.can_view,
                    can_edit=EXCLUDED.can_edit, can_media=EXCLUDED.can_media,
                    can_export=EXCLUDED.can_export, can_publish=FALSE,
                    commission_rate=0, active=TRUE, updated_at=now()
                RETURNING id, wine_label_id, collaborator_user_id, can_view,
                          can_edit, can_media, can_export, can_publish, active
                """,
                (int(label_id), int(studio_user_id), effective_view, effective_edit, effective_media, effective_export),
            )
            row = dict(cur.fetchone())
            persisted = _current_studio(cur, label_id)
            if not persisted or int(persisted["studio_user_id"]) != int(studio_user_id):
                raise RuntimeError("Verifica persistenza assegnazione studio fallita")
        conn.commit()
    return {
        "label": label,
        "collaboration": row,
        "profile": profile,
        "old_studio": old_studio,
        "new_studio": persisted,
    }


def clear_label_collaboration(*, actor: Mapping[str, Any], label_id: int) -> dict[str, Any]:
    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            label, _ = _lock_label_and_studios(cur, label_id, actor)
            old_studio = _current_studio(cur, label_id)
            cur.execute(
                """
                UPDATE label_collaborators
                SET active=FALSE, can_view=FALSE, can_edit=FALSE, can_media=FALSE,
                    can_export=FALSE, can_publish=FALSE, updated_at=now()
                WHERE wine_label_id=%s AND active=TRUE
                """,
                (int(label_id),),
            )
            changed = cur.rowcount
            persisted = _current_studio(cur, label_id)
            if persisted is not None:
                raise RuntimeError("Verifica persistenza gestione diretta fallita")
        conn.commit()
    return {
        "label": label,
        "deactivated": int(changed or 0),
        "old_studio": old_studio,
        "new_studio": None,
    }


def update_studio_connection_profile(
    *, actor: Mapping[str, Any], studio_client_id: int, profile: str
) -> dict[str, Any]:
    profile = str(profile or "").strip().lower()
    profiles = {
        "view": (True, False, False),
        "graphic": (True, True, False),
        "full": (True, True, True),
    }
    if profile not in profiles:
        raise HTTPException(422, "Profilo non valido")
    can_view, can_edit, can_create = profiles[profile]
    limits = PERMISSION_PROFILES["view" if profile == "view" else "graphic"]
    role, uid = _actor_role(actor), _actor_id(actor)

    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT sc.id, sc.winery_id, sc.studio_user_id, w.owner_user_id
                FROM studio_clients sc JOIN wineries w ON w.id=sc.winery_id
                WHERE sc.id=%s LIMIT 1
                FOR UPDATE OF sc
                """,
                (int(studio_client_id),),
            )
            link = cur.fetchone()
            if not link:
                raise HTTPException(404, "Collegamento non trovato")
            if role != "admin" and not (role == "winery" and uid == int(link.get("owner_user_id") or 0)):
                raise HTTPException(403, "Non autorizzato")
            cur.execute(
                """UPDATE studio_clients SET can_view=%s, can_edit=%s, can_create=%s
                   WHERE id=%s RETURNING id, winery_id, studio_user_id, can_view, can_edit, can_create""",
                (can_view, can_edit, can_create, int(studio_client_id)),
            )
            updated = dict(cur.fetchone())
            # Il profilo è il limite massimo degli affidamenti già dati: li riduce, non li allarga mai.
            cur.execute(
                """
                UPDATE label_collaborators lc
                SET can_edit=lc.can_edit AND %s, can_media=lc.can_media AND %s,
                    can_export=lc.can_export AND %s, updated_at=now()
                FROM wine_labels wl
                WHERE lc.wine_label_id=wl.id AND wl.winery_id=%s
                  AND lc.collaborator_user_id=%s AND lc.active=TRUE
                """,
                (limits["can_edit"], limits["can_media"], limits["can_export"],
                 int(updated["winery_id"]), int(updated["studio_user_id"])),
            )
        conn.commit()
    return updated


def revoke_studio_connection(*, actor: Mapping[str, Any], studio_client_id: int) -> dict[str, Any]:
    role, uid = _actor_role(actor), _actor_id(actor)
    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT sc.id, sc.winery_id, sc.studio_user_id, w.owner_user_id
                FROM studio_clients sc JOIN wineries w ON w.id=sc.winery_id
                WHERE sc.id=%s LIMIT 1
                """,
                (int(studio_client_id),),
            )
            link = cur.fetchone()
            if not link:
                raise HTTPException(404, "Collegamento non trovato")
            if role != "admin" and not (role == "winery" and uid == int(link.get("owner_user_id") or 0)):
                raise HTTPException(403, "Non autorizzato")
            lock_winery_invitations(cur, winery_id=int(link["winery_id"]), studio_id=int(link["studio_user_id"]))
            cur.execute("SELECT 1 FROM studio_clients WHERE id=%s FOR UPDATE", (int(studio_client_id),))
            if not cur.fetchone():
                raise HTTPException(404, "Collegamento non trovato")
            cur.execute(
                """
                UPDATE label_collaborators lc
                SET active=FALSE, can_view=FALSE, can_edit=FALSE, can_media=FALSE,
                    can_export=FALSE, can_publish=FALSE, updated_at=now()
                FROM wine_labels wl
                WHERE lc.wine_label_id=wl.id AND wl.winery_id=%s
                  AND lc.collaborator_user_id=%s AND lc.active=TRUE
                """,
                (int(link["winery_id"]), int(link["studio_user_id"])),
            )
            labels_revoked = cur.rowcount
            cur.execute("DELETE FROM studio_clients WHERE id=%s", (int(studio_client_id),))
            pending = close_studio_invitations(
                cur, winery_id=int(link["winery_id"]), studio_id=int(link["studio_user_id"]), actor_id=uid
            )
        conn.commit()
    return {"winery_id": int(link["winery_id"]), "studio_user_id": int(link["studio_user_id"]), "labels_revoked": int(labels_revoked or 0), "pending_invite_ids": pending}
