from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response
from psycopg.rows import dict_row

from qrfacile_app.auth_core import require_any_role
from qrfacile_app.csrf_core import require_csrf_or_same_origin
from qrfacile_app.db import pg
from qrfacile_app.services import wine_ingredients
from qrfacile_app.services.collaboration_access import require_studio_wine_assignment
from qrfacile_app.services.recycling_catalog import is_recycling_item_filled, validate_recycling_items
from qrfacile_app.services.recycling_persistence import (
    RecyclingPersistenceError,
    normalize_recycling_value,
    persist_recycling_component,
)
from qrfacile_app.services.nutrition_validation import errors_sentence, validate_nutrition_form
from qrfacile_app.wine_compliance_ui import COMPONENTS as LABELLED_COMPONENTS
from qrfacile_app.wine_compliance_ui import _upsert_meta, _upsert_nutrition, _wine, form_version, missing_if_published

router = APIRouter(tags=["recycling-validation"])

COMPONENTS = ("bottle", "closure", "capsule", "label", "box", "other")
COMPONENT_LABELS = dict(LABELLED_COMPONENTS)
BASE_FIELDS = (
    "energy_kj",
    "energy_kcal",
    "fat",
    "saturates",
    "carbs",
    "sugars",
    "protein",
    "salt",
    "extra_ingredients",
    "story_text",
    "public_theme",
)


def _redirect_error(wine_id: int, message: str, anchor: str = "riciclabilita") -> RedirectResponse:
    """Back to the form, with the section (or the field) to correct open."""
    return RedirectResponse(
        f"/app/wine/{int(wine_id)}/compliance?err={quote(message)}#{anchor}",
        status_code=303,
    )


def _names(components) -> str:
    wanted = set(components)
    return ", ".join(label for key, label in LABELLED_COMPONENTS if key in wanted)


def _text(form, name: str, default: str = "") -> str:
    value = form.get(name, default)
    return str(value or "")


@router.post("/app/wine/{wine_id}/compliance/save")
async def validated_compliance_save(request: Request, wine_id: int) -> Response:
    """Save and go back to a page, or tell the page script exactly what was saved."""
    form = await request.form()
    require_csrf_or_same_origin(request, _text(form, "csrf_token"))
    response, stored = _save(request, wine_id, form)
    if "application/json" not in request.headers.get("accept", "").lower():
        return response
    return JSONResponse({"saved": stored, "location": response.headers["location"]})


def _stored_packaging(cur, wine_id: int) -> dict:
    cur.execute(
        "SELECT component, product, code, extra_code, note FROM wine_recycle_items WHERE wine_id=%s", (int(wine_id),))
    return {row["component"]: normalize_recycling_value(row) for row in cur.fetchall()}


def _save(request: Request, wine_id: int, form) -> tuple[RedirectResponse, str]:
    """The answer, and what was stored: "all", "sections" (not nutrition) or nothing."""

    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            wine = _wine(cur, int(wine_id))
            stored = _stored_packaging(cur, int(wine_id))
    user = require_any_role(
        request,
        ("winery", "studio", "admin"),
        winery_id=int(wine["winery_id"]),
        need="edit",
    )
    require_studio_wine_assignment(user, int(wine_id), "edit")

    recycle: dict[str, dict[str, str]] = {}
    for component in COMPONENTS:
        product = _text(form, f"rec_{component}_product").strip()
        code = _text(form, f"rec_{component}_code").strip()
        extra = _text(form, f"rec_{component}_extra").strip()
        note = _text(form, f"rec_{component}_note").strip()

        item = {
            "product": product,
            "code": code,
            "extra_code": extra,
            "note": note,
        }
        if is_recycling_item_filled(item):
            recycle[component] = item

    # An old row left as it was must not stop the correction of the other data.
    unchanged = {component for component, item in recycle.items() if stored.get(component) == normalize_recycling_value(item)}
    validation = validate_recycling_items(recycle)
    without_code = set(validation["missing_codes"]) - unchanged
    if without_code:
        return _redirect_error(
            wine_id,
            f"Dati non salvati. Manca il codice di riciclo per: {_names(without_code)}.",
        ), ""

    wrong = {item.get("component", "") for item in validation["mismatches"]} - unchanged
    if wrong:
        return _redirect_error(
            wine_id,
            f"Dati non salvati. Materiale e codice di riciclo non vanno d’accordo per: {_names(wrong)}.",
        ), ""

    raw_nutrition = {field: _text(form, field) for field in (
        "energy_kj", "energy_kcal", "fat", "saturates", "carbs", "sugars", "protein", "salt",
    )}
    nutrition = validate_nutrition_form(raw_nutrition)
    nutrition_stored = False

    try:
        with pg() as conn:
            with conn.cursor(row_factory=dict_row) as cur:
                wine_ingredients.lock_wine(cur, int(wine_id))
                version = _text(form, "form_version")
                if version and version != form_version(cur, int(wine_id)):
                    conn.rollback()
                    return _redirect_error(
                        wine_id,
                        "Dati non salvati: nel frattempo sono cambiati in un'altra scheda o da un'altra persona."
                        " Controlla la pagina e premi di nuovo Salva.",
                        "ingredienti",
                    ), ""
                missing_before = missing_if_published(cur, int(wine_id))
                if nutrition.errors:
                    # The declaration is stored whole or not at all: a blank must never
                    # become a zero. The other sections are saved, and the publication
                    # gate keeps asking for the values that are missing.
                    cur.execute("SELECT 1 FROM wine_nutrition WHERE wine_id=%s LIMIT 1", (int(wine_id),))
                    nutrition_stored = cur.fetchone() is not None
                else:
                    _upsert_nutrition(
                        cur, int(wine_id), nutrition.values["energy_kj"], nutrition.values["energy_kcal"],
                        *(nutrition.values[field] for field in ("fat", "saturates", "carbs", "sugars", "protein", "salt")),
                    )
                # A field that was not sent is not a field emptied by the user.
                if any(field in form for field in ("extra_ingredients", "story_text", "public_theme")):
                    _upsert_meta(
                        cur,
                        int(wine_id),
                        _text(form, "extra_ingredients").strip(),
                        _text(form, "story_text").strip(),
                        _text(form, "public_theme", "minimal").strip() or "minimal",
                    )
                for component in COMPONENTS:
                    if component in unchanged or not any(f"rec_{component}_{part}" in form for part in ("product", "code", "extra", "note")):
                        continue
                    persist_recycling_component(cur, int(wine_id), component, {
                        "product": _text(form, f"rec_{component}_product"),
                        "code": _text(form, f"rec_{component}_code"),
                        "extra_code": _text(form, f"rec_{component}_extra"),
                        "note": _text(form, f"rec_{component}_note"),
                    })
                # Same rule as the "Rimuovi" buttons. Data already missing from an old label
                # do not stop the save: only what this save would take away does.
                lost = missing_if_published(cur, int(wine_id)) - missing_before
                if lost:
                    conn.rollback()
                    names = ", ".join("imballaggi" if name == "riciclabilità" else name for name in sorted(lost))
                    return _redirect_error(
                        wine_id,
                        f"Dati non salvati: il vino è pubblicato e resterebbe senza {names}."
                        " Scrivi il dato corretto al posto di quello tolto, oppure togli prima il vino dalla pubblicazione.",
                        "riciclabilita" if lost == {"riciclabilità"} else "ingredienti",
                    ), ""
            conn.commit()
    except RecyclingPersistenceError as exc:
        name = COMPONENT_LABELS.get(exc.component, exc.component)
        return _redirect_error(wine_id, f"Dati non salvati. Problema con l’imballaggio: {name}. Riprova."), ""

    not_started = not nutrition_stored and not any(value.strip() for value in raw_nutrition.values())
    if nutrition.errors and not not_started:
        kept = " Restano validi quelli salvati prima." if nutrition_stored else ""
        first_field = nutrition.errors[0].field.split(",")[0].replace("_", "-")
        return _redirect_error(
            wine_id,
            f"I valori nutrizionali non sono stati salvati.{kept} {errors_sentence(nutrition.errors)}"
            " Le altre sezioni sono salvate.",
            f"nutrition-{first_field}",
        ), "sections"

    message = "Dati salvati correttamente"
    if not_started:
        message += ". Mancano ancora i valori nutrizionali: servono per pubblicare"
    if validation["custom_codes"]:
        codes = ", ".join(item["code"] for item in validation["custom_codes"])
        message += f". Codice personalizzato salvato: {codes}; verificare con il fornitore"
    if nutrition.warnings:
        message += ". Avviso: " + nutrition.warnings[0].message
    target = "review" if _text(form, "continue_to") == "review" else "compliance"
    return RedirectResponse(f"/app/wine/{int(wine_id)}/{target}?msg={quote(message)}", status_code=303), "all"
