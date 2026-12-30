"""Copia, parola per parola, di una funzione di qrfacile_app/services/invitations.py com'era al commit 219a0d9, con ciò che usa.

Serve solo a test_g11_verifica_inviti.py, che deve saper distinguere il comportamento di prima da quello di oggi. Sta qui perché
la prova non dipenda dalla storia di git. Non va corretta né aggiornata.
"""
from __future__ import annotations

from typing import Any, Mapping

from fastapi import HTTPException

OUTDATED_INVITE = "Questo invito non è più valido: chiedi alla cantina di mandartene uno nuovo."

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
    cur.execute("SELECT id,can_edit FROM studio_clients WHERE studio_user_id=%s AND winery_id=%s FOR UPDATE",
                (user_id, winery_id))
    link = cur.fetchone()
    if link:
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
        return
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
    # Il collegamento è nato mentre aspettavamo e non è nostro: va tenuto come gli altri, così un cambio di
    # profilo vede questo affidamento. I suoi permessi non cambiano.
    cur.execute("SELECT 1 FROM studio_clients WHERE studio_user_id=%s AND winery_id=%s FOR UPDATE", (user_id, winery_id))
    if not cur.fetchone():
        raise HTTPException(409, "La cantina sta cambiando questo accesso: riprova tra poco")
