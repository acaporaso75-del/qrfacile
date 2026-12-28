from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse
from psycopg.rows import dict_row

from qrfacile_app.auth_core import require_any_role
from qrfacile_app.csrf_core import require_csrf_or_same_origin
from qrfacile_app.db import pg
from qrfacile_app.services.collaboration_access import require_studio_wine_assignment
from qrfacile_app.services.recycling_catalog import is_recycling_item_filled, validate_recycling_items
from qrfacile_app.services.recycling_persistence import RecyclingPersistenceError, persist_recycling_component
from qrfacile_app.services.nutrition_validation import errors_sentence, validate_nutrition_form
from qrfacile_app.wine_compliance_ui import COMPONENTS as LABELLED_COMPONENTS
from qrfacile_app.wine_compliance_ui import _upsert_meta, _upsert_nutrition, _wine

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
async def validated_compliance_save(request: Request, wine_id: int):
    form = await request.form()
    require_csrf_or_same_origin(request, _text(form, "csrf_token"))

    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            wine = _wine(cur, int(wine_id))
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

    validation = validate_recycling_items(recycle)
    if validation["missing_codes"]:
        return _redirect_error(
            wine_id,
            f"Dati non salvati. Manca il codice di riciclo per: {_names(validation['missing_codes'])}.",
        )

    if validation["mismatches"]:
        wrong = _names(item.get("component", "") for item in validation["mismatches"])
        return _redirect_error(
            wine_id,
            f"Dati non salvati. Materiale e codice di riciclo non vanno d’accordo per: {wrong}.",
        )

    raw_nutrition = {field: _text(form, field) for field in (
        "energy_kj", "energy_kcal", "fat", "saturates", "carbs", "sugars", "protein", "salt",
    )}
    nutrition = validate_nutrition_form(raw_nutrition)
    nutrition_stored = False

    try:
        with pg() as conn:
            with conn.cursor(row_factory=dict_row) as cur:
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
                    if not any(f"rec_{component}_{part}" in form for part in ("product", "code", "extra", "note")):
                        continue
                    persist_recycling_component(cur, int(wine_id), component, {
                        "product": _text(form, f"rec_{component}_product"),
                        "code": _text(form, f"rec_{component}_code"),
                        "extra_code": _text(form, f"rec_{component}_extra"),
                        "note": _text(form, f"rec_{component}_note"),
                    })
            conn.commit()
    except RecyclingPersistenceError as exc:
        name = COMPONENT_LABELS.get(exc.component, exc.component)
        return _redirect_error(wine_id, f"Dati non salvati. Problema con l’imballaggio: {name}. Riprova.")

    not_started = not nutrition_stored and not any(value.strip() for value in raw_nutrition.values())
    if nutrition.errors and not not_started:
        kept = " Restano validi quelli salvati prima." if nutrition_stored else ""
        first_field = nutrition.errors[0].field.split(",")[0].replace("_", "-")
        return _redirect_error(
            wine_id,
            f"I valori nutrizionali non sono stati salvati.{kept} {errors_sentence(nutrition.errors)}"
            " Le altre sezioni sono salvate.",
            f"nutrition-{first_field}",
        )

    message = "Dati salvati correttamente"
    if not_started:
        message += ". Mancano ancora i valori nutrizionali: servono per pubblicare"
    if validation["custom_codes"]:
        codes = ", ".join(item["code"] for item in validation["custom_codes"])
        message += f". Codice personalizzato salvato: {codes}; verificare con il fornitore"
    if nutrition.warnings:
        message += ". Avviso: " + nutrition.warnings[0].message
    target = "review" if _text(form, "continue_to") == "review" else "compliance"
    return RedirectResponse(f"/app/wine/{int(wine_id)}/{target}?msg={quote(message)}", status_code=303)
