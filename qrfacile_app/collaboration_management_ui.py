from __future__ import annotations

from typing import Any, Mapping

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from psycopg.rows import dict_row

from qrfacile_app.services.collaboration_access import require_label_permission
from qrfacile_app.audit_core import write_audit_event
from qrfacile_app.auth_core import require_any_role
from qrfacile_app.csrf_core import require_csrf_or_same_origin
from qrfacile_app.db import pg
from qrfacile_app.g6_parole import LABEL_ASSIGNED, MANAGED_BY_WINERY
from qrfacile_app.navigation_security import safe_local_path
from qrfacile_app.services.collaboration_management import (
    assign_studio_to_label,
    clear_label_collaboration,
    revoke_studio_connection,
    update_studio_connection_profile,
)
from qrfacile_app.wine_hub_ui import _admin_active_winery_id, _self_managed_text, _with_notice

router = APIRouter(tags=["collaboration-management"])


def _return(url: str, *, msg: str = "", err: str = "") -> RedirectResponse:
    url = safe_local_path(url)
    if msg:
        url = _with_notice(url, "msg", msg)
    elif err:
        url = _with_notice(url, "err", err)
    return RedirectResponse(url, status_code=303)


def _return_self_managed(actor: Mapping[str, Any], label_id: int, label: Mapping[str, Any], return_to: str = "") -> RedirectResponse:
    """Dopo «Gestisco io» su un'etichetta: la frase dice anche se un invito in attesa può farvi entrare qualcuno.

    La pagina degli accessi mostra soltanto la conferma semplice: l'avviso si legge nella scheda del lotto, se chi ha
    premuto può aprirla. Un amministratore con un'altra cantina scelta non può, e resta sulla pagina degli accessi.
    """
    wine_id, winery_id = int(label["wine_id"]), int(label["winery_id"])
    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            text = _self_managed_text(cur, {"wine_id": wine_id, "winery_id": winery_id}, int(label_id))
            lot_opens = str(actor.get("role") or "").strip().lower() != "admin" or _admin_active_winery_id(cur, int(actor["id"])) == winery_id
    access_center = f"/app/wine/{wine_id}/access-center"
    url = return_to or access_center
    if text != MANAGED_BY_WINERY and lot_opens and url.split("#")[0].split("?")[0] == access_center:
        url = f"/app/wine/{wine_id}"
    return _return(url, msg=text)


@router.post("/app/label/{label_id}/acl/assign")
def safe_label_assign(
    request: Request,
    label_id: int,
    studio_user_id: int = Form(...),
    profile: str = Form("graphic"),
    csrf_token: str = Form(""),
):
    require_csrf_or_same_origin(request, csrf_token)
    actor = require_any_role(request, ("winery", "admin"))
    result = assign_studio_to_label(
        actor=actor,
        label_id=label_id,
        studio_user_id=studio_user_id,
        profile=profile,
    )
    write_audit_event(
        action="label_collaborator_assigned",
        resource_type="wine_label",
        resource_id=label_id,
        actor=actor,
        request=request,
        metadata={
            "studio_user_id": studio_user_id,
            "profile": profile,
            "permissions": result["collaboration"],
            "old_studio": result["old_studio"],
            "new_studio": result["new_studio"],
        },
    )
    return _return(f"/app/wine/{result['label']['wine_id']}/access-center", msg=LABEL_ASSIGNED)


@router.post("/app/label/{label_id}/acl/clear")
def safe_label_clear(request: Request, label_id: int, csrf_token: str = Form("")):
    require_csrf_or_same_origin(request, csrf_token)
    actor = require_any_role(request, ("winery", "admin"))
    result = clear_label_collaboration(actor=actor, label_id=label_id)
    write_audit_event(
        action="label_collaborator_removed",
        resource_type="wine_label",
        resource_id=label_id,
        actor=actor,
        request=request,
        metadata={
            "deactivated": result["deactivated"],
            "old_studio": result["old_studio"],
            "new_studio": None,
        },
    )
    return _return_self_managed(actor, label_id, result["label"])


@router.post("/app/label/{label_id}/management/set")
def safe_label_management_set(
    request: Request,
    label_id: int,
    management_value: str = Form(...),
    return_to: str = Form(""),
    csrf_token: str = Form(""),
):
    require_csrf_or_same_origin(request, csrf_token)
    actor = require_any_role(request, ("winery", "admin"))
    value = str(management_value or "").strip().lower()
    if value == "invite":
        require_label_permission(actor, label_id, "view")
        return RedirectResponse(f"/app/winery/settings?source_label_id={label_id}#invite-studio", status_code=303)
    if value == "self":
        result = clear_label_collaboration(actor=actor, label_id=label_id)
        write_audit_event(
            action="label_management_internal",
            resource_type="wine_label",
            resource_id=label_id,
            actor=actor,
            request=request,
            metadata={"old_studio": result["old_studio"], "new_studio": None},
        )
        return _return_self_managed(actor, label_id, result["label"], return_to)
    if value.startswith("studio:"):
        try:
            studio_user_id = int(value.split(":", 1)[1])
        except ValueError as exc:
            raise HTTPException(422, "Scelta non valida. Torna indietro e scegli uno studio o un collaboratore dall'elenco.") from exc
        result = assign_studio_to_label(actor=actor, label_id=label_id, studio_user_id=studio_user_id, profile="graphic")
        write_audit_event(
            action="label_collaborator_assigned",
            resource_type="wine_label",
            resource_id=label_id,
            actor=actor,
            request=request,
            metadata={
                "studio_user_id": studio_user_id,
                "profile": "graphic",
                "old_studio": result["old_studio"],
                "new_studio": result["new_studio"],
            },
        )
        return _return(return_to or f"/app/wine/{result['label']['wine_id']}/access-center", msg=LABEL_ASSIGNED)
    raise HTTPException(422, "Scelta non valida. Torna indietro e scegli dall'elenco chi lavora sull'etichetta.")


@router.post("/app/settings/studios/set")
def safe_studio_permissions(
    request: Request,
    sc_id: int = Form(...),
    preset: str = Form(...),
    csrf_token: str = Form(""),
):
    require_csrf_or_same_origin(request, csrf_token)
    actor = require_any_role(request, ("winery", "admin"))
    updated = update_studio_connection_profile(actor=actor, studio_client_id=sc_id, profile=preset)
    write_audit_event(
        action="studio_permissions_changed",
        resource_type="studio_client",
        resource_id=sc_id,
        actor=actor,
        request=request,
        metadata=updated,
    )
    return _return("/app/winery/settings", msg="Permessi aggiornati e sincronizzati sulle etichette")


@router.post("/app/settings/studios/revoke")
def safe_studio_revoke(request: Request, sc_id: int = Form(...), csrf_token: str = Form("")):
    require_csrf_or_same_origin(request, csrf_token)
    actor = require_any_role(request, ("winery", "admin"))
    result = revoke_studio_connection(actor=actor, studio_client_id=sc_id)
    write_audit_event(
        action="studio_winery_access_revoked",
        resource_type="studio_client",
        resource_id=sc_id,
        actor=actor,
        request=request,
        metadata=result,
    )
    message = "Accesso revocato su cantina ed etichette"
    if result["pending_invite_ids"]:
        message += f". Annullati anche gli inviti in attesa: {len(result['pending_invite_ids'])}"
    return _return("/app/winery/settings", msg=message)
