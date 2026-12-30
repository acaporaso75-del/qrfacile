from __future__ import annotations

import logging
import re
from html import escape

from qrfacile_app.services import wine_ingredients

logger = logging.getLogger("qrfacile.guided_flow")


STEPS = (
    ("wine", "Dati vino"),
    ("ingredients", "Ingredienti e allergeni"),
    ("nutrition", "Valori nutrizionali"),
    ("recycling", "Riciclabilità"),
    ("images", "Immagini"),
    ("review", "Controllo finale"),
    ("publish", "Anteprima e pubblicazione"),
)

# Fields of publish_routes._publication_missing_fields -> (step, words shown).
# Every other field is a nutrition value: new ones need no change here.
_MISSING_FIELDS = {
    "ingredienti": ("ingredients", "ingredienti"),
    "allergeni": ("ingredients", "allergeni"),
    "riciclabilità": ("recycling", "riciclabilità"),
}
# Engine rules that only repeat a field already reported as missing: (step, words shown).
# None stands for any field of the step.
_SAME_AS_MISSING = {
    "QRF-ELABEL-ING-001": ("ingredients", "ingredienti"),
    "QRF-ELABEL-ALL-001": ("ingredients", "allergeni"),
    "QRF-ELABEL-NUT-001": ("nutrition", None),
    "QRF-PACK-001": ("recycling", None),
}


# The name is copied from the wine when the lot is created: no page can write it later.
NAME_LABEL = "nome del vino"
_NAME_HELP = "Da queste pagine non si può scrivere: chiedi all’assistenza di aggiungerlo."


def _missing_field(field: str) -> tuple[str, str]:
    return _MISSING_FIELDS.get(field, ("nutrition", field))


def _result_step(item: dict) -> str:
    field = str(item.get("field") or "")
    if field.startswith("nutrition"):
        return "nutrition"
    if field.startswith("wine"):
        return "wine"
    return "recycling" if field == "recycle" else "ingredients"


def publication_problems(report: dict, missing: list[str]) -> list[dict]:
    """Everything that makes the server refuse the publication, as one list.

    ``missing`` must come from publish_routes._publication_missing_fields and
    ``report`` from the compliance engine: the two checks of the publish route.
    """
    problems = []
    for field in missing:
        step, label = _missing_field(field)
        problems.append({"step": step, "label": label, "detail": ""})
    for item in other_results(report, problems, "ERROR"):
        if item.get("blocking"):
            step = _result_step(item)
            if item.get("rule_id") == "QRF-ELABEL-ING-001":
                # The gate counts the rows, the engine reads the names: ingredients without a name are missing data.
                problems.append({"step": step, "label": "ingredienti", "detail": ""})
                continue
            if step == "wine":
                problems.append({"step": step, "label": NAME_LABEL, "detail": _NAME_HELP})
                continue
            problems.append({
                "step": step,
                "label": str(item.get("title") or ""),
                "detail": str(item.get("remediation") or item.get("explanation") or ""),
            })
    # In the order of the pages, the name last: the main button opens the first one that can be corrected.
    return sorted(problems, key=lambda problem: _DATA_ORDER.index(_data_name(problem)))


def only_name_missing(problems: list[dict]) -> bool:
    return bool(problems) and all(problem["step"] == "wine" for problem in problems)


def publication_warnings(report: dict, problems: list[dict]) -> list[dict]:
    """Checks that do not stop the publication, without repeating the problems."""
    return [
        {
            "step": _result_step(item),
            "label": str(item.get("title") or ""),
            "detail": str(item.get("remediation") or item.get("explanation") or ""),
        }
        for item in other_results(report, problems, "WARNING")
    ]


def other_results(report: dict, problems: list[dict], status: str) -> list[dict]:
    """Engine results of one status that do not repeat a field already listed."""
    steps = {problem["step"] for problem in problems}
    known = {(problem["step"], label) for problem in problems for label in (problem["label"], None)}
    return [
        item for item in report.get("results") or []
        if item.get("status") == status
        and not (status == "WARNING" and item.get("rule_id") == "QRF-ELABEL-NUT-004" and "nutrition" in steps)
        and _SAME_AS_MISSING.get(item.get("rule_id")) not in known
    ]


# The data a winery has to fill in, as the pages name and count them.
MANDATORY_DATA = ("Ingredienti", "Allergeni", "Valori nutrizionali", "Riciclabilità")
_DATA_OF_STEP = {"nutrition": "Valori nutrizionali", "recycling": "Riciclabilità", "wine": "Nome del vino"}
_DATA_ORDER = (*MANDATORY_DATA, "Nome del vino")


def _data_name(problem: dict) -> str:
    return _DATA_OF_STEP.get(problem["step"]) or ("Allergeni" if problem["label"] == "allergeni" else "Ingredienti")


def problems_by_data(problems: list[dict]) -> dict[str, list[dict]]:
    """The problems under the data they belong to: eight nutrition values are one thing to fill in."""
    found: dict[str, list[dict]] = {}
    for problem in problems:
        found.setdefault(_data_name(problem), []).append(problem)
    return found


def data_rows(problems: list[dict]) -> list[dict]:
    """One row for each data to complete, as ``mandatory_missing`` counts them, still saying which values are missing.

    ``detail`` says what to do, ``what`` only names the values, for who cannot correct them.
    """
    rows = []
    for name, found in problems_by_data(problems).items():
        wrong = [p for p in found if p["detail"]]
        absent = [p["label"] for p in found if not p["detail"] and p["step"] == "nutrition"]
        if found[0]["step"] == "wine":
            what, detail = [], found[0]["detail"]
        else:
            what = absent + [p["label"][:1].lower() + p["label"][1:] for p in wrong]
            detail = " ".join([f"Da completare: {', '.join(absent)}."] * bool(absent) + [f'{p["label"]}: {p["detail"]}' for p in wrong])
        rows.append({"step": found[0]["step"], "label": name, "detail": detail, "what": ", ".join(what)})
    return rows


def data_names(problems: list[dict]) -> str:
    """The data to complete inside a sentence."""
    return ", ".join(mandatory_missing(problems)).lower()


def mandatory_missing(problems: list[dict]) -> list[str]:
    """The data to complete, each one once: every page shows this list and its length."""
    return list(problems_by_data(problems))


class _RowCursor:
    """Answers the reads of the publication gate with data already loaded, one table at a time."""

    def __init__(self, tables: dict[str, list[dict]]):
        self._tables, self._rows = tables, []

    def execute(self, sql: str, _params=()) -> None:
        # A table that is not here raises: the caller then says that the check was not made.
        self._rows = self._tables[re.search(r"\bFROM\s+(\w+)", sql)[1]]

    def fetchone(self) -> dict | None:
        return self._rows[0] if self._rows else None

    def fetchall(self) -> list[dict]:
        return self._rows


def row_problems(row: dict) -> list[dict] | None:
    """Same checks of the publish route for one line of a list, without reading the database again.

    ``row`` holds the counts, the allergen flags, ``nutrition`` and ``recycle_items`` of the wine, and
    ``ingredient_names``: with the count alone an ingredient without a name cannot be told apart.
    """
    try:
        from qrfacile_app.publish_routes import _publication_missing_fields
        from qrfacile_app.services.recycling_catalog import normalize_recycling_items
        from qrfacile_app.services.wine_compliance_explainability import run_explainable_wine_compliance

        ingredients, allergens = int(row.get("ingredient_count") or 0), int(row.get("allergen_count") or 0)
        nutrition, recycle = row.get("nutrition") or {}, row.get("recycle_items") or []
        names = (row["ingredient_names"] or []) if "ingredient_names" in row else ["voce"] * ingredients
        meta = {"extra_ingredients": row.get("extra_ingredients") or ""}
        missing = _publication_missing_fields(_RowCursor({
            "wine_ingredients": [{"cnt": ingredients}], "wine_meta": [meta], "wine_allergens": [{"cnt": allergens}],
            "qr_wines": [row], "wine_nutrition": [nutrition], "wine_recycle_items": recycle,
        }), int(row["wine_id"]))
        report = run_explainable_wine_compliance({
            "wine": {"wine_name": row.get("wine_name")}, "ingredients": [name for name in names if name], "allergens": ["voce"] * allergens,
            "nutrition": nutrition, "recycle": normalize_recycling_items({item["component"]: item for item in recycle}), "meta": meta,
        })
        return publication_problems(report, missing)
    except Exception:
        logger.exception("Controllo dei dati non riuscito wine_id=%s", row.get("wine_id"))
        return None


def saved_missing_fields(wine_id: int) -> list[str] | None:
    """What the publication gate misses in the saved data; None if it cannot be read."""
    try:
        from psycopg.rows import dict_row

        from qrfacile_app.db import pg
        from qrfacile_app.publish_routes import _publication_missing_fields

        with pg() as conn:
            with conn.cursor(row_factory=dict_row) as cur:
                return _publication_missing_fields(cur, int(wine_id))
    except Exception:
        logger.exception("Dati obbligatori non leggibili wine_id=%s", wine_id)
        return None


def saved_problems(wine_id: int) -> list[dict] | None:
    """The two checks of the publish route on the saved data; None if they cannot be made.

    Who may open the page is decided by the caller.
    """
    missing = saved_missing_fields(wine_id)
    if missing is None:
        return None
    try:
        from qrfacile_app.services.wine_compliance_explainability import run_explainable_wine_compliance
        from qrfacile_app.wine_compliance_engine_ui import _read_payload

        return publication_problems(run_explainable_wine_compliance(_read_payload(int(wine_id))), missing)
    except Exception:
        logger.exception("Controllo dei dati non riuscito wine_id=%s", wine_id)
        return None


def problems_sentence(problems: list[dict]) -> str:
    return f"Prima di pubblicare completa: {data_names(problems)}."


def without_problems(completed: set[str], problems: list[dict]) -> set[str]:
    """A step with something to fix, and the final check, are not complete."""
    return completed - {p["step"] for p in problems} - {"review"} if problems else completed


def step_links(wine_id: int) -> dict[str, str]:
    base = f"/app/wine/{int(wine_id)}"
    return {
        "wine": base,
        "ingredients": f"{base}/compliance#ingredienti",
        "nutrition": f"{base}/compliance#nutrizione",
        "recycling": f"{base}/compliance#riciclabilita",
        "images": f"{base}/images",
        "review": f"{base}/review",
        "publish": f"{base}/complete",
    }


def completion_from_counts(
    *,
    wine_name: str,
    lot: str,
    has_front_image: bool,
    ingredients: int,
    allergens: int,
    has_energy: bool,
    recycling: int,
    published: bool,
) -> set[str]:
    """Steps that are really complete, from saved data only.

    ``lot`` is optional when the lot is created, so it never leaves a step open.
    """
    done = {
        key
        for key, ok in (
            ("wine", bool(str(wine_name or "").strip())),
            ("images", bool(has_front_image)),
            ("ingredients", ingredients > 0 and allergens > 0),
            ("nutrition", bool(has_energy)),
            ("recycling", recycling > 0),
        )
        if ok
    }
    if {"wine", "images", "ingredients", "nutrition", "recycling"} <= done:
        done.add("review")
    if published:
        done.add("publish")
    return done


def completion_from_missing(
    *, wine_name: str, lot: str, has_front_image: bool, missing: list[str], published: bool
) -> set[str]:
    """Same steps, judged by the fields the publication gate reports as missing."""
    steps = {_missing_field(field)[0] for field in missing}
    return completion_from_counts(
        wine_name=wine_name,
        lot=lot,
        has_front_image=has_front_image,
        ingredients=int("ingredients" not in steps),
        allergens=int("ingredients" not in steps),
        has_energy="nutrition" not in steps,
        recycling=int("recycling" not in steps),
        published=published,
    )


def _ingredients_have_a_name(cur, wine_id: int) -> bool:
    """As the engine reads them; the gate only counts the rows."""
    if any(row["name"].strip() for row in wine_ingredients.load(cur, wine_id)):
        return True
    cur.execute("SELECT extra_ingredients FROM wine_meta WHERE wine_id=%s LIMIT 1", (wine_id,))
    return bool(((cur.fetchone() or {}).get("extra_ingredients") or "").strip())


def completed_steps(wine_id: int) -> set[str]:
    """Load the real step state of a wine; empty set if it cannot be read."""
    try:
        from psycopg.rows import dict_row

        from qrfacile_app.db import pg
        from qrfacile_app.publish_routes import _publication_missing_fields
        from qrfacile_app.services.recycling_catalog import validate_recycling_items

        with pg() as conn:
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute(
                    """
                    SELECT qw.wine_name, qw.lot, COALESCE(qi.status, '') AS status,
                      (SELECT COUNT(*) FROM wine_assets a WHERE a.wine_id=qw.id AND a.kind='front')::int AS fronts
                    FROM qr_wines qw
                    LEFT JOIN qr_items qi ON qi.id = qw.qr_item_id
                    WHERE qw.id=%s
                    LIMIT 1
                    """,
                    (int(wine_id),),
                )
                row = cur.fetchone()
                missing = _publication_missing_fields(cur, int(wine_id)) if row else []
                cur.execute(
                    "SELECT component, product, code, extra_code, note FROM wine_recycle_items WHERE wine_id=%s",
                    (int(wine_id),),
                )
                packaging = validate_recycling_items({r["component"]: dict(r) for r in cur.fetchall()})
                # The gate only asks for a component; the engine also refuses
                # one without a code or with a code of another material.
                if (packaging["missing_codes"] or packaging["mismatches"]) and "riciclabilità" not in missing:
                    missing = [*missing, "riciclabilità"]
                if "ingredienti" not in missing and not _ingredients_have_a_name(cur, int(wine_id)):
                    missing = [*missing, "ingredienti"]
    except Exception:
        return set()
    if not row:
        return set()
    return completion_from_missing(
        wine_name=row.get("wine_name") or "",
        lot=row.get("lot") or "",
        has_front_image=int(row.get("fronts") or 0) > 0,
        missing=missing,
        published=str(row.get("status") or "").lower() == "attiva",
    )


def render_guided_stepper(wine_id: int, active: str, completed: set[str] | None = None) -> str:
    done = completed or set()
    links = step_links(wine_id)
    if wine_id <= 0:
        # The lot does not exist yet: the next steps are plain text, not links.
        links = {"wine": "/app/new-wine"}
    items = []
    now = ""
    for number, (key, label) in enumerate(STEPS, 1):
        classes = "qrfWizardStep"
        state = "Da completare"
        if key in done:
            classes += " complete"
            state = "Completato"
        if key == active:
            classes += " active"
            state = "Passaggio attuale"
            now = f"Passo {number} di {len(STEPS)}: {escape(label)}"
        current = ' aria-current="step"' if key == active else ""
        tag, href = ("a", f' href="{links[key]}"') if key in links else ("div", "")
        items.append(
            f'<{tag} class="{classes}"{href}{current}><span>{number}</span>'
            f'<b>{escape(label)}</b><small>{state}</small></{tag}>'
        )
    return f"""
    <nav class="qrfWizard" aria-label="Percorso creazione etichetta">
      <p class="qrfWizardNow">{now}</p>
      <div class="qrfWizardSteps">{''.join(items)}</div>
    </nav>
    <style>
      .qrfWizard{{margin:18px 0}}.qrfWizardNow{{display:none;margin:0 0 8px;font-size:16px;font-weight:900}}
      .qrfWizardSteps{{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));gap:8px}}
      .qrfWizardStep{{display:flex;flex-direction:column;gap:6px;min-width:0;padding:10px;border:1px solid rgba(2,8,23,.09);border-radius:17px;background:#fff}}
      .qrfWizardStep span{{display:grid;place-items:center;width:32px;height:32px;border-radius:11px;background:#e2e8f0;font-weight:950}}
      .qrfWizardStep b{{font-size:12px;line-height:1.15}}.qrfWizardStep small{{font-size:11px;color:#556377}}
      .qrfWizardStep.complete span{{background:#dcfce7;color:#166534}}.qrfWizardStep.active{{border-color:#14b8a6;background:#f0fdfa}}.qrfWizardStep.active span{{background:#0f766e;color:#fff}}
      /* Small screens: the seven numbers in one row, always all visible; the name of the current step is written above. */
      @media(max-width:1100px){{
        .qrfWizardNow{{display:block}}.qrfWizardSteps{{gap:4px}}
        .qrfWizardStep{{position:relative;align-items:center;justify-content:center;min-height:46px;padding:4px;border-radius:13px}}
        .qrfWizardStep b,.qrfWizardStep small{{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%);white-space:nowrap}}
      }}
    </style>
    """
