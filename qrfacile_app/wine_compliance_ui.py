import hashlib
import json
import time
from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, Request, Form, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from psycopg.rows import dict_row

from qrfacile_app.audit_core import write_audit_event
from qrfacile_app.db import pg
from qrfacile_app.auth_core import require_any_role
from qrfacile_app.csrf_core import csrf_input, require_csrf_or_same_origin
from qrfacile_app.ui_shell import banner, page, top_actions, pill, esc, winery_word
from qrfacile_app.guided_flow import (
    MANDATORY_DATA, STEPS, completed_steps, mandatory_missing, render_guided_stepper, saved_problems, without_problems,
)
from qrfacile_app.publish_routes import _publication_missing_fields
from qrfacile_app.services import wine_ingredients
from qrfacile_app.services.collaboration_access import require_studio_wine_assignment
from qrfacile_app.services.nutrition_estimate import FORMULA_TEXT, estimator_js_constants
from qrfacile_app.services.nutrition_validation import FIELDS as NUTRITION_FIELDS

router = APIRouter()


def now() -> int:
    return int(time.time())


COMPONENTS = [
    ("bottle", "Bottiglia"),
    ("closure", "Tappo"),
    ("capsule", "Capsula"),
    ("label", "Etichetta"),
    ("box", "Scatola"),
    ("other", "Altro"),
]


def _wine(cur, wine_id: int) -> dict:
    cur.execute(
        """
        SELECT qw.id AS wine_id,
               qw.winery_id,
               qw.wine_name,
               qw.vintage,
               qw.lot,
               qi.slug,
               qi.status,
               w.name AS winery_name
        FROM qr_wines qw
        JOIN qr_items qi ON qi.id = qw.qr_item_id
        JOIN wineries w ON w.id = qw.winery_id
        WHERE qw.id=%s
        LIMIT 1
        """,
        (int(wine_id),),
    )
    r = cur.fetchone()

    if not r:
        raise HTTPException(404, "Vino non trovato")

    return r


def _balances(cur, user_id: int) -> dict:
    cur.execute(
        """
        SELECT credit_type, COALESCE(SUM(delta),0) AS bal
        FROM available_credit_ledger
        WHERE user_id=%s
        GROUP BY credit_type
        """,
        (int(user_id),),
    )

    out = {"wine": 0, "generic": 0}

    for r in (cur.fetchall() or []):
        ct = (r.get("credit_type") or "").strip().lower()
        if ct:
            out[ct] = int(r.get("bal") or 0)

    return out


def _redirect(wine_id: int, msg: str = "", err: str = ""):
    """``err`` is shown as an alert, ``msg`` as a confirmation."""
    query = f"?err={quote(err)}" if err else f"?msg={quote(msg)}" if msg else ""
    return RedirectResponse(f"/app/wine/{int(wine_id)}/compliance{query}", status_code=303)


def _upsert_meta(cur, wine_id: int, extra_ingredients: str, story_text: str, public_theme: str):
    cur.execute(
        """
        INSERT INTO wine_meta (wine_id, extra_ingredients, story_text, public_theme, updated_at)
        VALUES (%s,%s,%s,%s,%s)
        ON CONFLICT (wine_id) DO UPDATE SET
          extra_ingredients=EXCLUDED.extra_ingredients,
          story_text=EXCLUDED.story_text,
          public_theme=EXCLUDED.public_theme,
          updated_at=EXCLUDED.updated_at
        """,
        (
            int(wine_id),
            (extra_ingredients or "").strip(),
            (story_text or "").strip(),
            (public_theme or "minimal").strip() or "minimal",
            now(),
        ),
    )


def _upsert_nutrition(
    cur,
    wine_id: int,
    energy_kj: Optional[int],
    energy_kcal: Optional[int],
    fat: str,
    saturates: str,
    carbs: str,
    sugars: str,
    protein: str,
    salt: str,
):
    def clean_num_text(v: str) -> str:
        # A blank is unknown: writing 0 would declare a value nobody gave.
        v = (v or "").strip().replace(",", ".")
        if not v:
            raise ValueError("Valore nutrizionale mancante")
        return v

    cur.execute(
        """
        INSERT INTO wine_nutrition (
          wine_id, energy_kj, energy_kcal, fat, saturates, carbs, sugars, protein, salt, updated_at
        )
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        ON CONFLICT (wine_id) DO UPDATE SET
          energy_kj=EXCLUDED.energy_kj,
          energy_kcal=EXCLUDED.energy_kcal,
          fat=EXCLUDED.fat,
          saturates=EXCLUDED.saturates,
          carbs=EXCLUDED.carbs,
          sugars=EXCLUDED.sugars,
          protein=EXCLUDED.protein,
          salt=EXCLUDED.salt,
          updated_at=EXCLUDED.updated_at
        """,
        (
            int(wine_id),
            energy_kj,
            energy_kcal,
            clean_num_text(fat),
            clean_num_text(saturates),
            clean_num_text(carbs),
            clean_num_text(sugars),
            clean_num_text(protein),
            clean_num_text(salt),
            now(),
        ),
    )


def _upsert_recycle_item(
    cur,
    wine_id: int,
    component: str,
    product: str,
    code: str,
    extra_code: str,
    note: str,
):
    code_clean = (code or "").strip()
    if not code_clean:
        code_clean = "-"

    cur.execute(
        """
        INSERT INTO wine_recycle_items (wine_id, component, code, note, updated_at, product, extra_code)
        VALUES (%s,%s,%s,%s,%s,%s,%s)
        ON CONFLICT (wine_id, component) DO UPDATE SET
          code=EXCLUDED.code,
          note=EXCLUDED.note,
          updated_at=EXCLUDED.updated_at,
          product=EXCLUDED.product,
          extra_code=EXCLUDED.extra_code
        """,
        (
            int(wine_id),
            component,
            code_clean,
            (note or "").strip() or None,
            now(),
            (product or "").strip() or None,
            (extra_code or "").strip() or None,
        ),
    )


def _allergen_names(cur, wine_id: int) -> list[str]:
    cur.execute(
        """
        SELECT COALESCE(am.name, wa.custom_text) AS name
        FROM wine_allergens wa
        LEFT JOIN allergens_master am ON am.id = wa.allergen_id
        WHERE wa.wine_id=%s
        ORDER BY COALESCE(am.name, wa.custom_text)
        """,
        (int(wine_id),),
    )
    return [r["name"] for r in (cur.fetchall() or []) if r.get("name")]


def form_version(cur, wine_id: int) -> str:
    """Changes whenever the data edited by the save form change."""
    state = []
    for query in (
        "SELECT extra_ingredients, story_text, public_theme FROM wine_meta WHERE wine_id=%s",
        f"SELECT {', '.join(NUTRITION_FIELDS)} FROM wine_nutrition WHERE wine_id=%s",
        "SELECT component, product, code, extra_code, note FROM wine_recycle_items WHERE wine_id=%s ORDER BY component",
    ):
        cur.execute(query, (int(wine_id),))
        state.append([{key: str(value or "") if value != 0 else "0" for key, value in dict(row).items()}
                      for row in (cur.fetchall() or [])])
    return hashlib.sha256(json.dumps(state, sort_keys=True).encode("utf-8")).hexdigest()[:20]


def missing_if_published(cur, wine_id: int) -> set[str]:
    """Mandatory data missing from a published wine; empty while it is a draft."""
    if str(_wine(cur, wine_id).get("status") or "").strip().lower() != "attiva":
        return set()
    return set(_publication_missing_fields(cur, wine_id))


def _load_page_data(wine_id: int) -> dict:
    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            w = _wine(cur, int(wine_id))
            version = form_version(cur, int(wine_id))

            cur.execute(
                """
                SELECT energy_kj, energy_kcal, fat, saturates, carbs, sugars, protein, salt
                FROM wine_nutrition
                WHERE wine_id=%s
                LIMIT 1
                """,
                (int(wine_id),),
            )
            nut = cur.fetchone() or {}

            ingredient_rows = wine_ingredients.load(cur, int(wine_id))
            can_reorder = wine_ingredients.has_positions(cur)
            allergens = _allergen_names(cur, int(wine_id))

            cur.execute(
                """
                SELECT component, product, code, extra_code, note
                FROM wine_recycle_items
                WHERE wine_id=%s
                ORDER BY component
                """,
                (int(wine_id),),
            )
            recycle = {r["component"]: r for r in (cur.fetchall() or [])}

            cur.execute(
                """
                SELECT extra_ingredients, story_text, public_theme
                FROM wine_meta
                WHERE wine_id=%s
                LIMIT 1
                """,
                (int(wine_id),),
            )
            meta = cur.fetchone() or {}

    return {
        "wine": w,
        "version": version,
        "nutrition": nut,
        "ingredients": [r["name"] for r in ingredient_rows],
        "ingredient_rows": ingredient_rows,
        "can_reorder": can_reorder,
        "allergens": allergens,
        "recycle": recycle,
        "meta": meta,
    }


def _val(x) -> str:
    return "" if x is None else str(x)


def _entry_button(wine_id: int, action: str, fields: dict, text: str, label: str, csrf_html: str) -> str:
    hidden = "".join(
        f'<input type="hidden" name="{esc(key)}" value="{esc(str(value))}">' for key, value in fields.items()
    )
    return (
        f'<form method="post" action="/app/wine/{int(wine_id)}/compliance/{action}" style="display:inline">'
        f'{csrf_html}{hidden}<button class="btn" type="submit" aria-label="{esc(label)}" '
        f'style="width:auto!important;min-width:44px;min-height:44px;padding:6px 10px">{text}</button></form>'
    )


def _entry_list(rows: list[tuple[str, str]], empty: str, tag: str) -> str:
    if not rows:
        return f"<span class='complianceMuted'>{esc(empty)}</span>"
    items = "".join(
        f"<li style='margin:6px 0'><span class='complianceChip'>{esc(name)}</span> {buttons}</li>"
        for name, buttons in rows
    )
    return f"<{tag} style='margin:0;padding-left:24px'>{items}</{tag}>"


def _ingredient_list(
    rows: list[dict], wine_id: int, can_reorder: bool, csrf_html: str, free_text: str = "", can_edit: bool = True,
) -> str:
    written = f'<p style="margin:10px 0 0">Dal testo libero: <b>{esc(free_text)}</b></p>' if free_text else ""
    if written and not rows:
        return written
    if not can_edit:
        return _entry_list([(row["name"], "") for row in rows], "Nessun ingrediente selezionato", "ol") + written
    entries = []
    for index, row in enumerate(rows):
        name, fields = row["name"], {"ingredient_id": row["id"]}
        buttons = ""
        if can_reorder and index > 0:
            buttons += _entry_button(
                wine_id, "move-ingredient", {**fields, "direction": "up"}, "↑", f"Sposta su {name}", csrf_html)
        if can_reorder and index < len(rows) - 1:
            buttons += _entry_button(
                wine_id, "move-ingredient", {**fields, "direction": "down"}, "↓", f"Sposta giù {name}", csrf_html)
        buttons += _entry_button(wine_id, "remove-ingredient", fields, "Rimuovi", f"Rimuovi {name}", csrf_html)
        entries.append((name, buttons))
    return _entry_list(entries, "Nessun ingrediente selezionato", "ol") + written


def _allergen_list(names: list[str], wine_id: int, csrf_html: str, can_edit: bool = True) -> str:
    return _entry_list(
        [(name, _entry_button(wine_id, "remove-allergen", {"name": name}, "Rimuovi", f"Rimuovi {name}", csrf_html) if can_edit else "")
         for name in dict.fromkeys(names)],
        "Nessun allergene selezionato", "ul",
    )


def _status_chip(label: str, ok: bool) -> str:
    cls = "ok" if ok else "todo"
    icon = "✓" if ok else "!"
    return f"""
    <span class="complianceStatusChip {cls}">
      <b>{icon}</b>
      {esc(label)}
    </span>
    """


def _summary_html(missing: list[str] | None, role: str = '', wine_id: int = 0, csrf_html: str = '', with_request: bool = True) -> str:
    """``missing`` comes from guided_flow.mandatory_missing; None when the check could not be made."""
    done = [] if missing is None else [label for label in MANDATORY_DATA if label not in missing]

    if missing is None:
        title = "Controllo dei dati non disponibile"
        detail = "In questo momento non possiamo dirti se manca qualcosa: riprova tra poco."
        box_cls = "todo"
    elif missing:
        title = "Dati obbligatori da completare"
        detail = "Completa i campi mancanti prima di considerare pronta l’etichetta digitale."
        box_cls = "todo"
    else:
        title = "Dati obbligatori completi"
        detail = "I dati obbligatori principali risultano compilati."
        box_cls = "ok"

    missing = missing or []
    missing_html = "".join(_status_chip(x, False) for x in missing)
    done_html = "".join(_status_chip(x, True) for x in done)

    missing_block = ""
    if missing:
        missing_block = f"""
        <div class="complianceSummaryBlock">
          <div class="complianceSummaryLabel">Mancano</div>
          <div class="complianceSummaryChips">{missing_html}</div>
        </div>
        """

    done_block = ""
    if done:
        done_block = f"""
        <div class="complianceSummaryBlock">
          <div class="complianceSummaryLabel">Completi</div>
          <div class="complianceSummaryChips">{done_html}</div>
        </div>
        """

    request_block = ""
    if with_request and missing and (role or "").lower().strip() == "winery" and int(wine_id or 0) > 0:
        request_block = f"""
        <form method="post"
              action="/app/wine/{int(wine_id)}/request-publish-override"
              class="complianceOverrideRequest">
          {csrf_html}
          <details>
            <summary>Ti manca un dato e devi pubblicare comunque? Chiedi aiuto all’assistenza</summary>
            <label for="f-reason">Spiega cosa ti serve</label>
            <input id="f-reason" class="input" name="reason"
                   placeholder="es. aspetto i valori dall’enologo, devo stampare entro venerdì">
            <button class="btn" type="submit">Invia richiesta all’assistenza</button>
          </details>
        </form>
        """

    return f"""
    <div class="complianceSummaryBox {box_cls}">
      <div class="complianceSummaryHead">
        <div class="complianceSummaryDot"></div>
        <div>
          <div class="complianceSummaryTitle">{esc(title)}</div>
          <div class="complianceSummaryText">{esc(detail)}</div>
        </div>
      </div>
      {missing_block}
      {done_block}
      {request_block}
    </div>
    """


def _recycle_rows(recycle: dict) -> str:
    rows = []

    for key, label in COMPONENTS:
        r = recycle.get(key) or {}

        rows.append(f"""
        <div class="complianceRecycleCard">
          <div class="complianceRecycleHead">
            <div>
              <div class="complianceSmallLabel">Componente</div>
              <div class="h2">{esc(label)}</div>
            </div>
            <span class="pill pill-muted recycleCodeNeeded">Codice obbligatorio</span>
          </div>

          <div class="complianceRecycleGrid">
            <div>
              <label>Prodotto / materiale</label>
              <input aria-label="Prodotto / materiale – {esc(label)}" class="input" name="rec_{key}_product"
                     value="{esc(_val(r.get('product')))}"
                     placeholder="es. vetro verde / sughero / alluminio">
            </div>

            <div>
              <label>Codice</label>
              <input aria-label="Codice – {esc(label)}" class="input mono" name="rec_{key}_code"
                     value="{esc(_val(r.get('code')))}"
                     placeholder="es. GL 71">
            </div>

            <div>
              <label>Codice extra</label>
              <details class="qrfAdvanced"><summary>Opzioni avanzate</summary>
                <label>Codice aggiuntivo eccezionale</label>
                <input aria-label="Codice aggiuntivo eccezionale – {esc(label)}" class="input mono" name="rec_{key}_extra"
                       value="{esc(_val(r.get('extra_code')))}"
                       placeholder="Solo se documentato dal fornitore">
                <small>Non usare per il normale codice del materiale. Compilare solo quando il fornitore richiede un secondo riferimento documentato.</small>
              </details>
            </div>

            <div>
              <label>Note</label>
              <input aria-label="Note – {esc(label)}" class="input" name="rec_{key}_note"
                     value="{esc(_val(r.get('note')))}"
                     placeholder="facoltativo">
            </div>
          </div>
        </div>
        """)

    return "\n".join(rows)


# The compliance page holds ingredients, nutrition, packaging and options in
# one very long page (about 10,000 px on a phone). With JavaScript the
# sections are shown one at a time; every field stays in the same form, so
# "Salva" still saves everything. Without JavaScript the page is unchanged.
# The last section ends with the final check: the guided steps have no step of its own.
_SECTION_STEPS = {"more": "review"}
_SECTION_TABS = (
    ("ingredients", "Ingredienti e allergeni", ("ingredienti", "ingredienti-testo")),
    ("nutrition", "Valori nutrizionali", ("nutrizione",)),
    ("recycling", "Bottiglia e imballaggi", ("riciclabilita",)),
    ("more", "Altre opzioni", ("altre-opzioni", "controllo-finale", "pubblicazione")),
)
_SECTION_TABS_TEMPLATE = """
<div class="qrfSectionTabs" role="tablist" aria-label="Sezioni dei dati obbligatori" hidden>__BUTTONS__</div>
<style>
  .qrfSectionTabs{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:8px;margin:14px 0}
  .qrfSectionTabs button{display:flex;gap:8px;align-items:center;padding:12px;border:1px solid rgba(2,8,23,.12);border-radius:14px;background:#fff;font-weight:800;text-align:left;cursor:pointer}
  .qrfSectionTabs button span{display:grid;place-items:center;flex:0 0 28px;height:28px;border-radius:9px;background:#e2e8f0}
  .qrfSectionTabs button.done span{background:#dcfce7;color:#166534}
  .qrfSectionTabs button[aria-selected="true"]{border-color:#14b8a6;background:#f0fdfa}
  .qrfSectionTabs button[aria-selected="true"] span{background:#0f766e;color:#fff}
  .qrfSectionHidden{display:none!important}
  .qrfSectionNext{margin-top:14px}
</style>
<script>
(() => {
  const tabs = __TABS__;
  const nav = document.querySelector('.qrfSectionTabs');
  if (!nav) return;
  const nodes = tab => tab.ids.map(id => document.getElementById(id)).filter(Boolean);
  const hashTarget = () => document.getElementById(location.hash.replace('#', ''));
  const tabForHash = () => {
    const target = hashTarget();
    return tabs.find(tab => target && nodes(tab).some(node => node.contains(target)));
  };
  const keyForHash = () => (tabForHash() || tabs[0]).key;
  const saveAndReview = () => document.querySelector('.complianceSaveBtn');
  let nextButtons = [];
  // The guided steps at the top follow the open section.
  const showStep = number => {
    const steps = Array.from(document.querySelectorAll('.qrfWizardStep'));
    const now = document.querySelector('.qrfWizardNow');
    if (!now || !steps[number - 1]) return;
    steps.forEach((step, index) => {
      const active = index === number - 1;
      step.classList.toggle('active', active);
      if (active) step.setAttribute('aria-current', 'step'); else step.removeAttribute('aria-current');
      step.querySelector('small').textContent = active ? 'Passaggio attuale'
        : step.classList.contains('complete') ? 'Completato' : 'Da completare';
    });
    now.textContent = `Passo ${number} di ${steps.length}: ${steps[number - 1].querySelector('b').textContent}`;
  };
  const show = (key, scroll) => {
    showStep(tabs.find(tab => tab.key === key).step);
    tabs.forEach(tab => {
      nodes(tab).forEach(node => node.classList.toggle('qrfSectionHidden', tab.key !== key));
      const button = nav.querySelector(`[data-tab="${tab.key}"]`);
      button.setAttribute('aria-selected', String(tab.key === key));
      button.tabIndex = tab.key === key ? 0 : -1;
    });
    nextButtons.forEach(({owner, button}) => button.classList.toggle('qrfSectionHidden', owner !== key));
    // One main action per section: "Avanti", then the final check in the last one.
    if (saveAndReview()) saveAndReview().classList.toggle('qrfSectionHidden', key !== tabs[tabs.length - 1].key);
    if (scroll) nav.scrollIntoView({behavior: 'smooth', block: 'start'});
  };
  const start = () => {
    if (!tabs.every(tab => nodes(tab).length)) return;  // unexpected layout: leave the page as is
    nav.hidden = false;
    tabs.forEach((tab, index) => {
      const tabButton = nav.querySelector(`[data-tab="${tab.key}"]`);
      nodes(tab).forEach(node => {
        node.setAttribute('role', 'tabpanel');
        node.setAttribute('aria-labelledby', tabButton.id);
      });
      tabButton.addEventListener('click', () => show(tab.key, true));
      tabButton.addEventListener('keydown', event => {
        const keys = ['ArrowLeft', 'ArrowRight', 'Home', 'End'];
        if (!keys.includes(event.key)) return;
        event.preventDefault();
        const current = tabs.findIndex(item => item.key === tab.key);
        const target = event.key === 'Home' ? 0 : event.key === 'End' ? tabs.length - 1
          : (current + (event.key === 'ArrowRight' ? 1 : -1) + tabs.length) % tabs.length;
        const nextButton = nav.querySelector(`[data-tab="${tabs[target].key}"]`);
        show(tabs[target].key, false);
        nextButton.focus();
      });
      const next = tabs[index + 1];
      if (!next) return;
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'btn btn-primary qrfSectionNext';
      button.textContent = `Avanti: ${next.label}`;
      button.addEventListener('click', () => show(next.key, true));
      const anchor = nodes(tab)[nodes(tab).length - 1];
      anchor.insertAdjacentElement('afterend', button);
      nextButtons.push({owner: tab.key, button});
    });
    show(keyForHash(), false);
    // An address outside the sections (skip link, menu) leaves the open one as it is.
    window.addEventListener('hashchange', () => { if (!location.hash || tabForHash()) show(keyForHash(), true); });
    // The browser stays silent when the address does not change: the same step must open its section again.
    document.addEventListener('click', event => {
      const link = event.target.closest('a[href*="#"]');
      if (link && link.href === location.href && !event.ctrlKey && !event.metaKey && !event.shiftKey && tabForHash()) show(keyForHash(), true);
    });
    document.addEventListener('qrf:show-section', event => show(event.detail, false));
    // A required field in a hidden section must become visible to be fixed.
    document.addEventListener('invalid', event => {
      const owner = tabs.find(tab => nodes(tab).some(node => node.contains(event.target)));
      if (owner) show(owner.key, false);
    }, true);
  };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
  // The outcome of the last action must be seen even when the address points to a section.
  window.addEventListener('load', () => requestAnimationFrame(() => {
    const message = document.querySelector('#page-message .note');
    if (!message) return;
    const field = hashTarget();
    if (message.matches('.note-err') && field && field.matches('input')) {
      field.setAttribute('aria-invalid', 'true');
      field.setAttribute('aria-describedby', 'page-message');
      field.focus({preventScroll: true});
    }
    message.scrollIntoView({block: 'center'});
  }));
})();
</script>
"""


def _section_tabs_html(completed: set[str]) -> str:
    buttons = "".join(
        f'<button type="button" role="tab" id="tab-{key}" aria-controls="{" ".join(ids)}" data-tab="{key}" class="{"done" if key in completed else ""}" '
        f'aria-selected="{"true" if index == 1 else "false"}" tabindex="{0 if index == 1 else -1}">'
        f'<span>{"✓" if key in completed else index}</span>{esc(label)}</button>'
        for index, (key, label, ids) in enumerate(_SECTION_TABS, 1)
    )
    steps = [key for key, _label in STEPS]
    tabs = [
        {"key": key, "label": label, "ids": list(ids), "step": steps.index(_SECTION_STEPS.get(key, key)) + 1}
        for key, label, ids in _SECTION_TABS
    ]
    return (
        _SECTION_TABS_TEMPLATE
        .replace("__BUTTONS__", buttons)
        .replace("__TABS__", json.dumps(tabs, ensure_ascii=False))
    )


_NUTRITION_ESTIMATOR_TEMPLATE = """
<details class="nutritionEstimator" open>
  <summary>Non hai i valori? Calcolali dalla gradazione e dagli zuccheri residui</summary>
  <p class="p">Bastano i dati della scheda dell’enologo. Il risultato è una stima: controllala
  e, se hai le analisi di laboratorio, usa quelle.</p>
  <div class="nutritionEstimatorGrid">
    <label>Gradazione alcolica (% vol)*<input class="input mono" data-est="alcohol" inputmode="decimal" placeholder="es. 13,5"></label>
    <label>Zuccheri residui (g/l)*<input class="input mono" data-est="sugar" inputmode="decimal" placeholder="es. 2"></label>
    <label>Glicerolo (g/l, facoltativo)<input class="input mono" data-est="glycerol" inputmode="decimal" placeholder="es. 7"></label>
    <label>Acidità totale (g/l, facoltativo)<input class="input mono" data-est="acids" inputmode="decimal" placeholder="es. 5,5"></label>
  </div>
  <button class="btn" type="button" data-est-run>Calcola</button>
  <div class="nutritionEstimatorResult" data-est-result role="status" aria-live="polite"></div>
  <button class="btn btn-primary" type="button" data-est-apply hidden>Usa questi valori</button>
  <p class="nutritionEstimatorNote">__FORMULA__ Dopo aver usato i valori ricordati di salvare.</p>
</details>
<style>
  .nutritionEstimator{margin:14px 0 16px;padding:14px 16px;border:2px solid #14b8a6;border-radius:16px;background:#f0fdfa}
  .nutritionEstimator>summary{cursor:pointer;font-weight:800;color:#0f766e}
  .nutritionEstimator [hidden]{display:none}
  .nutritionEstimatorGrid{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:10px;margin:10px 0}
  .nutritionEstimatorGrid label{display:grid;gap:6px;font-weight:700}
  .nutritionEstimatorResult{margin:10px 0;font-size:15px}
  .nutritionEstimatorNote{margin-top:10px;font-size:12px;color:#556377}
</style>
<script>
(() => {
  const F = __CONSTANTS__;
  const box = document.currentScript.closest('.nutritionEstimator') || document.querySelector('.nutritionEstimator');
  if (!box) return;
  const num = key => {
    const raw = String((box.querySelector(`[data-est="${key}"]`) || {}).value || '').trim().replace(',', '.');
    return raw === '' ? 0 : Number(raw);
  };
  const result = box.querySelector('[data-est-result]');
  const apply = box.querySelector('[data-est-apply]');
  let values = null;
  const fmt = (v, d) => v.toFixed(d).replace('.', ',');
  box.querySelector('[data-est-run]').addEventListener('click', () => {
    const alcohol = num('alcohol'), sugar = num('sugar'), glycerol = num('glycerol'), acids = num('acids');
    const alcoholRaw = String(box.querySelector('[data-est="alcohol"]').value || '').trim();
    if (!alcoholRaw || [alcohol, sugar, glycerol, acids].some(v => !Number.isFinite(v) || v < 0) || alcohol > 25) {
      result.textContent = 'Inserisci almeno la gradazione (tra 0 e 25) e gli zuccheri residui, con numeri validi.';
      apply.hidden = true; values = null; return;
    }
    const g = {alcohol: alcohol * F.density, carbohydrate: sugar / 10, polyol: glycerol / 10, organic_acid: acids / 10};
    let kj = 0, kcal = 0;
    for (const key of Object.keys(g)) { kj += g[key] * F[key][0]; kcal += g[key] * F[key][1]; }
    values = {
      energy_kj: Math.round(kj), energy_kcal: Math.round(kcal), fat: 0, saturates: 0,
      carbs: Math.round((g.carbohydrate + g.polyol) * 10) / 10, sugars: Math.round(g.carbohydrate * 10) / 10,
      protein: 0, salt: 0,
    };
    result.innerHTML = `<b>Stima per 100 ml:</b> energia ${values.energy_kj} kJ / ${values.energy_kcal} kcal · `
      + `carboidrati ${fmt(values.carbs, 1)} g di cui zuccheri ${fmt(values.sugars, 1)} g · grassi, proteine e sale 0 g`;
    apply.hidden = false;
  });
  apply.addEventListener('click', () => {
    if (!values) return;
    for (const [name, value] of Object.entries(values)) {
      const input = document.querySelector(`input[name="${name}"]`);
      if (!input) continue;
      input.value = String(value).replace('.', ',');
      input.dispatchEvent(new Event('input', {bubbles: true}));
      input.dispatchEvent(new Event('change', {bubbles: true}));
    }
    result.innerHTML += '<br><b>Valori inseriti nel modulo qui sotto: controllali e premi Salva.</b>';
    apply.hidden = true;
  });
})();
</script>
"""


def _nutrition_estimator_html() -> str:
    return (
        _NUTRITION_ESTIMATOR_TEMPLATE
        .replace("__CONSTANTS__", estimator_js_constants())
        .replace("__FORMULA__", esc(FORMULA_TEXT))
    )


def _can_edit(request: Request, winery_id: int, wine_id: int) -> bool:
    """The same checks made before every change, asked in advance to show only the commands that work."""
    try:
        user = require_any_role(request, ("winery", "studio", "admin"), winery_id=winery_id, need="edit")
        require_studio_wine_assignment(user, wine_id, "edit")
    except HTTPException as exc:
        if exc.status_code != 403:
            raise
        return False
    return True


@router.get("/app/wine/{wine_id}/compliance", response_class=HTMLResponse)
def compliance_get(request: Request, wine_id: int, msg: str = "", err: str = ""):
    user = require_any_role(request, ("winery", "studio", "admin"))
    role = (user.get("role") or "").lower().strip()
    uid = int(user["id"])

    data = _load_page_data(int(wine_id))
    w = data["wine"]

    user = require_any_role(
        request,
        ("winery", "studio", "admin"),
        winery_id=int(w["winery_id"]),
        need="view",
    )
    require_studio_wine_assignment(user, int(wine_id), "view")
    can_edit = _can_edit(request, int(w["winery_id"]), int(wine_id))

    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            balances = _balances(cur, uid)

    nut = data["nutrition"]
    allergens = data["allergens"]
    recycle = data["recycle"]
    meta = data["meta"]

    actions = (
        pill(f"QR vino disponibili: {balances.get('wine', 0)}", "green") + " " +
        top_actions(
            (f"/app/wine/{int(wine_id)}", "Scheda vino"),
            ("/app/dashboard", "Dashboard"),
            ("/logout", "Esci"),
        )
    )

    wine_name = esc(w.get("wine_name") or "")
    winery_name = esc(w.get("winery_name") or "")
    lot = esc(w.get("lot") or "")
    vintage = esc(str(w.get("vintage") or "").strip())

    vintage_html = f"<span>Annata <b>{vintage}</b></span>" if vintage else ""
    lot_html = f"<span>Lotto <b>{lot}</b></span>" if lot else ""

    rec_html = _recycle_rows(recycle)

    theme = (meta.get("public_theme") or "minimal").strip() or "minimal"
    csrf_html = csrf_input(request)
    ingredient_chips = _ingredient_list(
        data["ingredient_rows"], int(wine_id), data["can_reorder"], csrf_html,
        (meta.get("extra_ingredients") or "").strip(), can_edit,
    )
    allergen_chips = _allergen_list(allergens, int(wine_id), csrf_html, can_edit)
    problems = saved_problems(int(wine_id))
    completed = without_problems(completed_steps(int(wine_id)), problems or [])
    missing_data = None if problems is None else mandatory_missing(problems)
    # The same box again before the final check, without a second copy of the request form.
    final_summary_html = _summary_html(missing_data, role=role, wine_id=wine_id, with_request=False)
    summary_html = _summary_html(
        missing_data,
        role=role, wine_id=int(wine_id), csrf_html=csrf_html,
    )

    if can_edit:
        view_note = locked = unlocked = ""
        intro = "Compila ingredienti, allergeni, valori nutrizionali, riciclabilità e contenuti pubblici per il"
        guide = "Salva ogni sezione e continua fino al controllo finale."
        ingredient_help = "<p>Ordina gli ingredienti per peso decrescente: la pagina pubblica usa questo ordine.</p>"
        add_ingredient_html = f"""
          <form method="post"
                action="/app/wine/{int(wine_id)}/compliance/add-ingredient"
                class="complianceInlineForm">
            {csrf_html}
            <div>
              <label for="f-ingredient-name">Aggiungi ingrediente</label>
              <input id="f-ingredient-name" class="input" name="name"
                     placeholder="es. uva, mosto, anidride solforosa..."
                     required>
            </div>

            <button class="btn" type="submit">Aggiungi ingrediente</button>
          </form>

          <div class="note" style="margin-top:14px">
            Se l’ingrediente non è in elenco viene aggiunto al testo libero, che compare dopo questa lista.
            Se deve stare più in alto, scrivi l’elenco completo nel testo libero nell’ordine corretto, salva e poi togli le voci da questa lista.
          </div>"""
        add_allergen_html = f"""
          <form method="post"
                action="/app/wine/{int(wine_id)}/compliance/add-allergen"
                class="complianceInlineForm">
            {csrf_html}
            <div>
              <label for="f-allergen-name">Aggiungi allergene</label>
              <input id="f-allergen-name" class="input" name="name"
                     placeholder="es. solfiti, latte, uova..."
                     required>
            </div>

            <button class="btn" type="submit">Aggiungi allergene</button>
          </form>

          <div class="note" style="margin-top:14px">
            Se non è presente in elenco, viene salvato come testo libero.
          </div>"""
        form_open = f"""<form id="saveForm" method="post" action="/app/wine/{int(wine_id)}/compliance/save" autocomplete="off">
        {csrf_html}
        <input type="hidden" name="form_version" value="{esc(data['version'])}">"""
        form_close = "</form>"
        estimator_html = _nutrition_estimator_html()
        save_buttons = """<button class="btn" type="submit" name="continue_to" value="stay">Salva</button>
          <button class="btn btn-primary complianceSaveBtn" type="submit" name="continue_to" value="review">Salva e vai al controllo</button>"""
    else:
        # Same page to read: no form, and the fields are locked section by section
        # so that the buttons to move between sections keep working.
        view_note = f'<div class="note" style="margin-top:14px">Qui puoi solo guardare: se vuoi modificare, chiedi alla {winery_word(winery_name)}{winery_name} il permesso di modifica.</div>'
        intro = "Qui trovi ingredienti, allergeni, valori nutrizionali, riciclabilità e contenuti pubblici del"
        guide = "Scorri le sezioni fino al controllo finale."
        locked, unlocked = '<fieldset disabled class="complianceReadOnly">', "</fieldset>"
        ingredient_help = add_ingredient_html = add_allergen_html = estimator_html = save_buttons = ""
        form_open, form_close = "<div>", "</div>"

    body = f"""
    <section class="complianceWrap">
      <div class="complianceHero">
        <div>
          <div class="complianceEyebrow">Etichetta digitale</div>
          <h1 class="h1">Dati obbligatori</h1>
          <div class="p">
            {intro}
            lotto <b>{wine_name}</b> della {winery_word(winery_name)}<b>{winery_name}</b>.
          </div>

          <div class="complianceMeta">
            {vintage_html}
            {lot_html}
          </div>

          {summary_html}
        </div>

        <div class="complianceHeroCard"><div class="complianceHeroCardTitle">Percorso guidato</div><p>{guide}</p></div>
      </div>

      {render_guided_stepper(int(wine_id), "ingredients", completed)}

      <!-- page tabs removed: the guided stepper above links every page -->

      <div id="page-message">{banner(msg, err)}</div>
      {view_note}

      {_section_tabs_html(completed)}

      <div class="complianceGrid2" id="ingredienti">
        <div class="card compliancePanel">
          <div class="compliancePanelHead">
            <div>
              <div class="complianceSmallLabel">Ingredienti</div>
              <div class="h2">Ingredienti selezionati</div>
            </div>
            <span class="complianceIcon">🍇</span>
          </div>

          {ingredient_help}
          {ingredient_chips}

          {add_ingredient_html}
        </div>

        <div class="card compliancePanel">
          <div class="compliancePanelHead">
            <div>
              <div class="complianceSmallLabel">Allergeni</div>
              <div class="h2">Allergeni dichiarati</div>
            </div>
            <span class="complianceIcon">🛡️</span>
          </div>

          {allergen_chips}

          {add_allergen_html}
        </div>
      </div>

      {form_open}
        <div class="card compliancePanel" id="ingredienti-testo" style="margin-top:18px">
          <div class="compliancePanelHead">
            <div>
              <div class="complianceSmallLabel">Extra ingredienti</div>
              <div class="h2">Testo libero ingredienti</div>
            </div>
            <span class="complianceIcon">✍️</span>
          </div>

          {locked}
          <label for="f-extra_ingredients">Extra ingredienti</label>
          <input id="f-extra_ingredients" class="input" name="extra_ingredients"
                 value="{esc((meta.get('extra_ingredients') or '').strip())}"
                 placeholder="es. eventuali ingredienti non presenti in lista">
          {unlocked}
        </div>

        <div class="card compliancePanel" id="nutrizione" style="margin-top:18px">
          <div class="compliancePanelHead">
            <div>
              <div class="complianceSmallLabel">Nutrizione</div>
              <div class="h2">Valori nutrizionali</div>
            </div>

            <span class="pill pill-muted">Tutti obbligatori</span>
          </div>

          <div class="note" style="margin-top:0">
            Valori riferiti a 100 ml. Tutti i campi sono obbligatori: se un valore è zero scrivi 0. Virgola e punto sono entrambi accettati.
          </div>

          {estimator_html}

          {locked}
          <div class="complianceNutritionGrid">
            <div>
              <label for="nutrition-energy-kj">Energia (kJ per 100 ml)*</label>
              <input class="input mono" id="nutrition-energy-kj" name="energy_kj" inputmode="decimal" min="0" max="5000"
                     value="{esc(_val(nut.get('energy_kj')))}"
                     placeholder="0">
            </div>

            <div>
              <label for="nutrition-energy-kcal">Energia (kcal per 100 ml)*</label>
              <input class="input mono" id="nutrition-energy-kcal" name="energy_kcal" inputmode="decimal" min="0" max="1200"
                     value="{esc(_val(nut.get('energy_kcal')))}"
                     placeholder="0">
            </div>

            <div>
              <label for="nutrition-fat">Grassi (g per 100 ml)*</label>
              <input class="input mono" id="nutrition-fat" name="fat" inputmode="decimal" min="0" max="100"
                     value="{esc(_val(nut.get('fat')))}">
            </div>

            <div>
              <label for="nutrition-saturates">Saturi (g per 100 ml)*</label>
              <input class="input mono" id="nutrition-saturates" name="saturates" inputmode="decimal" min="0" max="100"
                     value="{esc(_val(nut.get('saturates')))}">
            </div>

            <div>
              <label for="nutrition-carbs">Carboidrati (g per 100 ml)*</label>
              <input class="input mono" id="nutrition-carbs" name="carbs" inputmode="decimal" min="0" max="100"
                     value="{esc(_val(nut.get('carbs')))}">
            </div>

            <div>
              <label for="nutrition-sugars">Zuccheri (g per 100 ml)*</label>
              <input class="input mono" id="nutrition-sugars" name="sugars" inputmode="decimal" min="0" max="100"
                     value="{esc(_val(nut.get('sugars')))}">
            </div>

            <div>
              <label for="nutrition-protein">Proteine (g per 100 ml)*</label>
              <input class="input mono" id="nutrition-protein" name="protein" inputmode="decimal" min="0" max="100"
                     value="{esc(_val(nut.get('protein')))}">
            </div>

            <div>
              <label for="nutrition-salt">Sale (g per 100 ml)*</label>
              <input class="input mono" id="nutrition-salt" name="salt" inputmode="decimal" min="0" max="100"
                     value="{esc(_val(nut.get('salt')))}">
            </div>
          </div>
          {unlocked}
        </div>

        <div class="card compliancePanel" id="riciclabilita" style="margin-top:18px">
          <div class="compliancePanelHead">
            <div>
              <div class="complianceSmallLabel">Riciclabilità</div>
              <div class="h2">Parti dell’imballaggio</div>
            </div>

            <span class="pill pill-muted">Materiale e codice verificati</span>
          </div>

          <!-- qrf-recycling-alert -->
          {locked}
          <div class="complianceRecycleList">
            {rec_html}
          </div>
          {unlocked}
          <!-- qrf-recycling-help -->
        </div>

        <div class="card compliancePanel" id="altre-opzioni" style="margin-top:18px">
          <div class="compliancePanelHead">
            <div>
              <div class="complianceSmallLabel">Pagina pubblica</div>
              <div class="h2">Stile pagina pubblica</div>
            </div>
            <span class="complianceIcon">🌐</span>
          </div>

          {locked}
          <div class="complianceGrid2">
            <div>
              <label for="f-public_theme">Stile pagina pubblica</label>
              <select id="f-public_theme" name="public_theme">
                <option value="minimal" {"selected" if theme == "minimal" else ""}>Normativo</option>
                <option value="saas" {"selected" if theme == "saas" else ""}>Moderno</option>
                <option value="classic" {"selected" if theme == "classic" else ""}>Classico</option>
              </select>
            </div>

            <div>
              <div class="complianceSmallLabel">Nota</div>
              <p class="p" id="public-theme-note">Lo stile modifica solo la presentazione. La pagina resta senza pubblicità.</p>
            </div>
          </div>

          <label for="f-story_text">Descrizione opzionale</label>
          <textarea id="f-story_text" class="input" name="story_text" style="min-height:110px">{esc((meta.get("story_text") or "").strip())}</textarea>
          {unlocked}
        </div>

        <div class="complianceActions">
          <a class="btn" href="/app/wine/{int(wine_id)}/images">Indietro</a>
          {save_buttons}
        </div>
      {form_close}

      <div class="card compliancePanel" id="controllo-finale" style="margin-top:18px">
        <div class="complianceSmallLabel">Passo 6</div><div class="h2">Controllo finale</div>
        <p>Qui vedi cosa manca e il collegamento per completarlo. Al momento della pubblicazione il controllo viene ripetuto automaticamente.</p>
        {final_summary_html}
      </div>
      <div class="card compliancePanel" id="pubblicazione" style="margin-top:18px">
        <div class="complianceSmallLabel">Passo 7</div><div class="h2">Anteprima e pubblicazione</div>
        <div class="complianceActions">
          <a class="btn" href="/preview/{esc(w.get('slug') or '')}" target="_blank">Apri anteprima</a>
          <a class="btn" href="/app/wine/{int(wine_id)}">Vai alla pubblicazione</a>
        </div>
      </div>

      <script>
      (() => {{
        const form=document.getElementById('saveForm'); if(!form) return;
        // Only editable fields of this form: the hidden fields of the other buttons say which
        // entry to move or remove and must always come from the server.
        // What the user changed is kept, next to the server value it was based on, until the
        // server answers that this very save succeeded. Each user has a separate draft.
        const storageKey='qrfacile:u{uid}:wine:{int(wine_id)}:draft';
        const nutrition={json.dumps(list(NUTRITION_FIELDS))};
        const status=document.createElement('div'); status.style.marginTop='10px'; status.setAttribute('role','status');
        const choices=document.createElement('div');
        form.prepend(status,choices);
        const say=(text,warn)=>{{status.textContent=text; status.className=warn?'note note-warn':'note'}};
        const fields=Array.from(form.elements).filter(node=>node.name&&node.matches('input:not([type=hidden]),select,textarea'));
        const serverValue=node=>node.matches('select')
          ? (Array.from(node.options).find(option=>option.defaultSelected)||node.options[0]).value : node.defaultValue;
        // "0,5", "0.5" and "0.50" are the same nutrition value: how it is written is not a change.
        const plain=(name,value)=>nutrition.includes(name)&&/^\\s*\\d+([.,]\\d+)?\\s*$/.test(value||'')
          ? String(Number(value.replace(',','.'))) : value;
        const same=(name,left,right)=>plain(name,left)===plain(name,right);
        const labelOf=node=>node.getAttribute('aria-label')||(node.labels&&node.labels[0]?node.labels[0].textContent.replace('*','').trim():node.name);
        const read=()=>{{try {{return JSON.parse(sessionStorage.getItem(storageKey))||{{}}}} catch (_) {{return {{}}}}}};
        const write=data=>{{
          try {{
            if(Object.keys(data.values).length||Object.keys(data.conflicts).length) sessionStorage.setItem(storageKey,JSON.stringify(data));
            else sessionStorage.removeItem(storageKey);
          }} catch (_) {{}}
        }};
        // Older drafts did not say whose they were.
        try {{sessionStorage.removeItem('qrfacile:wine:{int(wine_id)}:draft')}} catch (_) {{}}

        let leaving=false, saving=false;
        const conflicts={{}};
        const current=()=>{{
          const values={{}};
          fields.forEach(node=>{{if(!same(node.name,node.value,serverValue(node))) values[node.name]={{base:serverValue(node),value:node.value}}}});
          return values;
        }};
        const pending=()=>Object.keys(current()).length>0||Object.keys(conflicts).length>0;
        const remember=adding=>write({{values:current(),conflicts,adding:Boolean(adding)}});
        const update=recovered=>{{
          remember(false);
          if(Object.keys(conflicts).length) say('Attenzione: qualcosa è cambiato altrove. Scegli qui sotto quale testo tenere.',true);
          else if(!pending()) say('Tutte le modifiche sono salvate.',false);
          else say(recovered===true?'Abbiamo recuperato modifiche non ancora salvate. Premi Salva.':'Modifiche non salvate',true);
        }};
        const showConflicts=()=>{{
          choices.replaceChildren(...fields.filter(node=>node.name in conflicts).map(node=>{{
            const box=document.createElement('div'); box.className='note note-warn'; box.setAttribute('role','alert');
            const title=document.createElement('b');
            title.textContent=`${{labelOf(node)}}: valore cambiato altrove, in un’altra scheda o da un’altra persona.`;
            const mine=document.createElement('div'); mine.style.whiteSpace='pre-wrap'; mine.style.overflowWrap='anywhere';
            const option=node.matches('select')&&Array.from(node.options).find(item=>item.value===conflicts[node.name]);
            mine.textContent='Nel modulo c’è il valore salvato. Il tuo era: '+((option?option.textContent:conflicts[node.name])||'(vuoto)');
            const button=(text,use)=>{{
              const item=document.createElement('button'); item.type='button'; item.className='btn'; item.textContent=text;
              item.style.margin='8px 8px 0 0';
              item.addEventListener('click',()=>{{
                if(use) node.value=conflicts[node.name];
                delete conflicts[node.name]; showConflicts(); update();
                if(use) node.dispatchEvent(new Event('input',{{bubbles:true}}));
              }});
              return item;
            }};
            box.append(title,mine,button('Usa il mio testo',true),button('Tieni quello salvato',false));
            return box;
          }}));
        }};

        const draft=read();
        fields.forEach(node=>{{
          const server=serverValue(node);
          const kept=(draft.values||{{}})[node.name];
          const old=(draft.conflicts||{{}})[node.name];
          if(old!==undefined&&!same(node.name,old,server)) conflicts[node.name]=old;
          if(!kept||same(node.name,kept.value,server)) return;
          if(same(node.name,server,kept.base)) node.value=kept.value;
          else if(draft.adding&&node.name==='extra_ingredients'&&(!kept.base||server.startsWith(kept.base+', '))) {{
            // This page has just added an ingredient on the server: keep both texts.
            const added=server.slice(kept.base.length).replace(/^,\\s*/,'');
            node.value=[kept.value.trim(),added].filter(Boolean).join(', ');
          }} else conflicts[node.name]=kept.value;
        }});
        showConflicts(); update(true);
        form.addEventListener('input',()=>update());
        form.addEventListener('change',()=>update());

        const go=location_=>{{
          leaving=true;
          const target=new URL(location_,location.href);
          // Same address: assigning it would only move to the section, without reloading.
          if(target.pathname+target.search===location.pathname+location.search) {{history.replaceState(null,'',target); location.reload()}}
          else location.assign(target);
        }};
        const failed=(text,action)=>{{
          saving=false; form.inert=false; remember(false);
          say('Modifiche non salvate',true);
          const note=document.createElement('div'); note.className='note note-err'; note.setAttribute('role','alert');
          const title=document.createElement('b'); title.textContent='Dati non salvati. ';
          note.append(title,text+' Il tuo testo resta in questa scheda. ');
          if(action) {{
            const link=document.createElement('a'); link.href=location.pathname; link.textContent=action; link.style.textDecoration='underline';
            link.addEventListener('click',event=>{{event.preventDefault(); go(location.pathname)}});
            note.append(link);
          }}
          document.getElementById('page-message').replaceChildren(note);
          note.scrollIntoView({{block:'center'}});
        }};
        const save=async submitter=>{{
          saving=true; remember(false); say('Salvataggio in corso…',true);
          const data=new URLSearchParams(new FormData(form));
          if(submitter&&submitter.name) data.set(submitter.name,submitter.value);
          form.inert=true;  // nothing can be typed that this save would not include
          let answer=null, code=0;
          try {{
            const response=await fetch(form.action,{{method:'POST',body:data,headers:{{Accept:'application/json'}},credentials:'same-origin'}});
            code=response.redirected?401:response.status;
            if(response.ok&&!response.redirected) answer=await response.json();
          }} catch (_) {{}}
          if(!answer||!('saved' in answer)) {{
            if(code===401) return failed('La sessione è scaduta.','Accedi di nuovo');
            if(code===403) return failed('La pagina è scaduta o non hai più il permesso di modificare questo vino.','Ricarica la pagina');
            return failed('Il server non ha risposto come previsto. Controlla la connessione e premi di nuovo Salva.');
          }}
          const values=answer.saved==='all'?{{}}:current();
          if(answer.saved==='sections') Object.keys(values).forEach(name=>{{if(!nutrition.includes(name)) delete values[name]}});
          write({{values,conflicts}});
          go(answer.location);
        }};
        // On document, so that the packaging check has already had its say.
        document.addEventListener('submit',event=>{{
          if(event.defaultPrevented) return;
          // Logging out is leaving the page: the unsaved changes warning below must still appear.
          if(event.target.getAttribute('action')==='/logout') return;
          if(saving) {{event.preventDefault(); return}}
          if(event.target===form) {{event.preventDefault(); save(event.submitter); return}}
          leaving=true; remember(event.target.action.endsWith('/add-ingredient'));
        }});
        window.addEventListener('pageshow',()=>{{leaving=false}});
        window.addEventListener('beforeunload',event=>{{
          if(leaving) return;
          if(!saving) remember(false);
          if(saving||pending()) {{event.preventDefault();event.returnValue=''}}
        }});
      }})();
      </script>

      <style>
        .complianceWrap {{
          max-width:1180px;
          margin:0 auto;
        }}

        .complianceHero {{
          border:1px solid rgba(2,8,23,.08);
          border-radius:28px;
          overflow:hidden;
          box-shadow:0 24px 80px rgba(2,8,23,.08);
          background:
            radial-gradient(circle at 8% 12%, rgba(191,245,230,.58), transparent 34%),
            radial-gradient(circle at 92% 8%, rgba(207,232,255,.58), transparent 34%),
            linear-gradient(135deg,rgba(255,255,255,.96),rgba(248,252,250,.92));
          padding:30px;
          display:grid;
          grid-template-columns:minmax(0,1.35fr) 320px;
          gap:24px;
          align-items:end;
        }}

        .complianceEyebrow {{
          display:inline-flex;
          padding:7px 12px;
          border-radius:999px;
          background:rgba(20,184,166,.10);
          color:#0f766e;
          font-size:12px;
          font-weight:950;
          letter-spacing:.08em;
          text-transform:uppercase;
        }}

        .complianceMeta {{
          display:flex;
          gap:10px;
          flex-wrap:wrap;
          margin-top:16px;
        }}

        .complianceMeta span {{
          display:inline-flex;
          padding:8px 11px;
          border-radius:999px;
          background:rgba(255,255,255,.72);
          border:1px solid rgba(2,8,23,.07);
          color:#475569;
          font-size:12px;
          font-weight:850;
        }}

        .complianceMeta b {{
          color:#0f172a;
          margin-left:4px;
        }}

        .complianceSummaryBox {{
          margin-top:18px;
          border-radius:22px;
          padding:16px;
          box-shadow:0 12px 30px rgba(2,8,23,.04);
        }}

        .complianceSummaryBox.todo {{
          border:1px solid rgba(245,158,11,.24);
          background:rgba(255,251,235,.78);
        }}

        .complianceSummaryBox.ok {{
          border:1px solid rgba(20,184,166,.18);
          background:rgba(236,253,245,.82);
        }}

        .complianceSummaryHead {{
          display:flex;
          gap:12px;
          align-items:flex-start;
        }}

        .complianceSummaryDot {{
          width:13px;
          height:13px;
          border-radius:999px;
          margin-top:5px;
          flex:0 0 auto;
        }}

        .complianceSummaryBox.todo .complianceSummaryDot {{
          background:#f59e0b;
          box-shadow:0 0 0 5px rgba(245,158,11,.13);
        }}

        .complianceSummaryBox.ok .complianceSummaryDot {{
          background:#10b981;
          box-shadow:0 0 0 5px rgba(16,185,129,.13);
        }}

        .complianceSummaryTitle {{
          font-size:16px;
          font-weight:950;
          line-height:1.2;
        }}

        .complianceSummaryText {{
          margin-top:4px;
          color:#64748b;
          font-size:13px;
          font-weight:750;
          line-height:1.45;
        }}

        .complianceSummaryBlock {{
          margin-top:12px;
        }}

        .complianceSummaryLabel {{
          font-size:11px;
          font-weight:950;
          letter-spacing:.07em;
          text-transform:uppercase;
          color:#64748b;
          margin-bottom:8px;
        }}

        .complianceSummaryChips {{
          display:flex;
          gap:8px;
          flex-wrap:wrap;
        }}

        .complianceStatusChip {{
          display:inline-flex;
          align-items:center;
          gap:7px;
          padding:8px 11px;
          border-radius:999px;
          font-size:12px;
          font-weight:950;
        }}

        .complianceStatusChip b {{
          width:18px;
          height:18px;
          border-radius:999px;
          display:inline-flex;
          align-items:center;
          justify-content:center;
          color:#fff;
          font-size:11px;
          line-height:1;
        }}

        .complianceStatusChip.ok {{
          color:#0f766e;
          border:1px solid rgba(20,184,166,.16);
          background:rgba(236,253,245,.82);
        }}

        .complianceStatusChip.ok b {{
          background:#0f766e;
        }}

        .complianceStatusChip.todo {{
          color:#92400e;
          border:1px solid rgba(245,158,11,.22);
          background:rgba(255,251,235,.88);
        }}

        .complianceStatusChip.todo b {{
          background:#b45309;
        }}

        .complianceOverrideRequest {{
          margin-top:14px;
          display:grid;
          grid-template-columns:minmax(0,1fr) auto;
          gap:12px;
          align-items:end;
          border-top:1px solid rgba(2,8,23,.08);
          padding-top:14px;
        }}

        .complianceOverrideRequest .btn {{
          margin-top:12px;
          border-color:rgba(245,158,11,.28);
          color:#92400e;
          font-weight:950;
          background:rgba(255,255,255,.72);
        }}

        @media(max-width:760px) {{
          .complianceOverrideRequest {{
            grid-template-columns:1fr;
          }}

          .complianceOverrideRequest .btn {{
            width:100%;
          }}
        }}

        .complianceHeroCard {{
          border:1px solid rgba(2,8,23,.08);
          background:rgba(255,255,255,.72);
          border-radius:24px;
          padding:18px;
          box-shadow:0 18px 45px rgba(2,8,23,.06);
        }}

        #qrf-score-widget + .complianceHeroCardTitle {{
          margin-top:16px;
        }}

        .complianceHeroCardTitle {{
          color:#64748b;
          font-size:12px;
          font-weight:950;
          text-transform:uppercase;
          letter-spacing:.08em;
        }}

        .complianceStepsMini {{
          display:grid;
          gap:10px;
          margin-top:14px;
        }}

        .complianceStepsMini div {{
          display:flex;
          align-items:center;
          gap:10px;
          border:1px solid rgba(2,8,23,.07);
          border-radius:17px;
          padding:11px;
          background:rgba(255,255,255,.68);
        }}

        .complianceStepsMini div.active {{
          background:rgba(236,253,245,.90);
          border-color:rgba(20,184,166,.18);
        }}

        .complianceStepsMini b {{
          width:28px;
          height:28px;
          border-radius:11px;
          display:flex;
          align-items:center;
          justify-content:center;
          background:linear-gradient(135deg,rgba(191,245,230,.92),rgba(207,232,255,.92));
        }}

        .complianceStepsMini span {{
          font-weight:900;
          font-size:13px;
        }}

        .complianceTabs {{
          display:flex;
          gap:10px;
          flex-wrap:wrap;
          margin-top:18px;
        }}

        .complianceTab {{
          display:inline-flex;
          align-items:center;
          justify-content:center;
          padding:12px 16px;
          border-radius:18px;
          border:1px solid rgba(2,8,23,.08);
          background:rgba(255,255,255,.76);
          font-weight:950;
          box-shadow:0 12px 30px rgba(2,8,23,.04);
        }}

        .complianceTab.active {{
          background:linear-gradient(135deg,rgba(191,245,230,.95),rgba(207,232,255,.88));
          border-color:rgba(20,184,166,.18);
        }}

        .complianceFlow {{
          display:grid;
          grid-template-columns:repeat(3,minmax(0,1fr));
          gap:14px;
          margin-top:18px;
        }}

        .complianceFlow a {{
          display:flex;
          gap:12px;
          align-items:flex-start;
          border:1px solid rgba(2,8,23,.08);
          border-radius:22px;
          padding:16px;
          background:rgba(255,255,255,.78);
          box-shadow:0 12px 30px rgba(2,8,23,.04);
        }}

        .complianceFlow a.active {{
          background:linear-gradient(135deg,rgba(191,245,230,.78),rgba(207,232,255,.62));
          border-color:rgba(20,184,166,.18);
        }}

        .complianceFlow span {{
          width:34px;
          height:34px;
          border-radius:13px;
          display:flex;
          align-items:center;
          justify-content:center;
          background:linear-gradient(135deg,rgba(191,245,230,.92),rgba(207,232,255,.92));
          font-weight:950;
          flex:0 0 auto;
        }}

        .complianceFlow b {{
          display:block;
          font-size:15px;
          font-weight:950;
        }}

        .complianceFlow small {{
          display:block;
          margin-top:3px;
          color:#64748b;
          font-size:12px;
          font-weight:750;
          line-height:1.35;
        }}

        .complianceGrid2 {{
          display:grid;
          grid-template-columns:1fr 1fr;
          gap:18px;
          margin-top:18px;
        }}

        .compliancePanel {{
          padding:22px;
        }}

        .compliancePanelHead {{
          display:flex;
          justify-content:space-between;
          gap:14px;
          align-items:flex-start;
          margin-bottom:16px;
        }}

        .complianceIcon {{
          width:40px;
          height:40px;
          border-radius:16px;
          display:inline-flex;
          align-items:center;
          justify-content:center;
          background:linear-gradient(135deg,rgba(191,245,230,.88),rgba(207,232,255,.80));
          border:1px solid rgba(2,8,23,.07);
          font-size:19px;
          flex:0 0 auto;
        }}

        .complianceSmallLabel {{
          color:#64748b;
          font-size:12px;
          font-weight:950;
          text-transform:uppercase;
          letter-spacing:.08em;
        }}

        .complianceChips {{
          display:flex;
          gap:8px;
          flex-wrap:wrap;
          min-height:38px;
          align-items:center;
        }}

        .complianceChip {{
          display:inline-flex;
          align-items:center;
          padding:8px 11px;
          border-radius:999px;
          background:rgba(236,253,245,.82);
          border:1px solid rgba(20,184,166,.15);
          font-size:12px;
          font-weight:900;
          color:#0f766e;
        }}

        .complianceMuted {{
          color:#64748b;
          font-weight:750;
        }}

        .complianceInlineForm {{
          margin-top:16px;
          display:grid;
          grid-template-columns:minmax(0,1fr) auto;
          gap:12px;
          align-items:end;
        }}

        .complianceNutritionGrid {{
          display:grid;
          grid-template-columns:repeat(4,minmax(0,1fr));
          gap:14px;
          margin-top:16px;
        }}

        .complianceRecycleList {{
          display:grid;
          gap:14px;
        }}

        .complianceRecycleCard {{
          border:1px solid rgba(2,8,23,.08);
          border-radius:22px;
          padding:16px;
          background:rgba(255,255,255,.70);
        }}

        .complianceRecycleHead {{
          display:flex;
          justify-content:space-between;
          gap:14px;
          align-items:flex-start;
          margin-bottom:12px;
        }}

        /* The server asks for the code only for the parts that are filled in ("-" is an old empty row). */
        .pill.recycleCodeNeeded {{
          display:none;
        }}

        .complianceRecycleCard:has(input:not(:placeholder-shown):not([name$="_code"][value="-"])) .pill.recycleCodeNeeded {{
          display:inline-flex;
        }}

        .complianceRecycleGrid {{
          display:grid;
          grid-template-columns:1.2fr .8fr .8fr 1.2fr;
          gap:12px;
        }}

        .complianceActions {{
          margin-top:20px;
          display:flex;
          gap:12px;
          flex-wrap:wrap;
          align-items:center;
        }}

        .complianceReadOnly {{
          border:0;
          margin:0;
          padding:0;
          min-width:0;
        }}

        /* Added by the packaging guide: they only help to fill in the fields. */
        .complianceReadOnly .qrfPackagingPresets,
        .complianceReadOnly .qrfRecycleTools {{
          display:none;
        }}

        .complianceSaveBtn {{
          min-width:220px;
        }}

        .complianceExportBtn {{
          border-color:rgba(20,184,166,.22);
          color:#0f766e;
          font-weight:950;
        }}

        @media(max-width:1050px) {{
          .complianceHero,
          .complianceGrid2 {{
            grid-template-columns:1fr;
          }}

          .complianceNutritionGrid {{
            grid-template-columns:repeat(2,minmax(0,1fr));
          }}

          .complianceRecycleGrid {{
            grid-template-columns:1fr 1fr;
          }}
        }}

        @media(max-width:760px) {{
          .complianceFlow {{
            grid-template-columns:1fr;
          }}

          .complianceInlineForm {{
            grid-template-columns:1fr;
          }}

          .complianceNutritionGrid,
          .complianceRecycleGrid {{
            grid-template-columns:1fr;
          }}
        }}

        @media(max-width:560px) {{
          .complianceHero,
          .compliancePanel {{
            padding:22px;
          }}

          .complianceActions .btn,
          .complianceInlineForm .btn {{
            width:100%;
          }}

          .compliancePanelHead,
          .complianceRecycleHead {{
            flex-direction:column;
            align-items:flex-start;
          }}
        }}
      </style>
    </section>
    """

    return HTMLResponse(page(
        title="QRFACILE · Dati obbligatori",
        subtitle="Dati obbligatori del lotto",
        body_html=body,
        actions_html=actions,
        user_email=user.get("email", ""),
        role=role,
        credits=balances,
    ))


@router.post("/app/wine/{wine_id}/compliance/add-ingredient")
def add_ingredient(request: Request, wine_id: int, name: str = Form(...), csrf_token: str = Form("")):
    require_csrf_or_same_origin(request, csrf_token)
    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            w = _wine(cur, int(wine_id))

    user = require_any_role(
        request,
        ("winery", "studio", "admin"),
        winery_id=int(w["winery_id"]),
        need="edit",
    )
    require_studio_wine_assignment(user, int(wine_id), "edit")

    nm = (name or "").strip()

    if not nm:
        return _redirect(wine_id, err="Scrivi il nome dell’ingrediente.")

    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            wine_ingredients.lock_wine(cur, int(wine_id))
            cur.execute(
                "SELECT id FROM ingredients_master WHERE lower(name)=lower(%s) LIMIT 1",
                (nm,),
            )
            im = cur.fetchone()

            if im:
                wine_ingredients.add(cur, int(wine_id), int(im["id"]))
            else:
                cur.execute(
                    "SELECT extra_ingredients, story_text, public_theme FROM wine_meta WHERE wine_id=%s LIMIT 1",
                    (int(wine_id),),
                )
                m = cur.fetchone() or {}
                extra = (m.get("extra_ingredients") or "").strip()

                if extra:
                    extra = extra + ", " + nm
                else:
                    extra = nm

                _upsert_meta(
                    cur,
                    int(wine_id),
                    extra,
                    (m.get("story_text") or ""),
                    (m.get("public_theme") or "minimal"),
                )

            conn.commit()

    return _redirect(wine_id, "Ingrediente aggiunto")


@router.post("/app/wine/{wine_id}/compliance/add-allergen")
def add_allergen(request: Request, wine_id: int, name: str = Form(...), csrf_token: str = Form("")):
    require_csrf_or_same_origin(request, csrf_token)
    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            w = _wine(cur, int(wine_id))

    user = require_any_role(
        request,
        ("winery", "studio", "admin"),
        winery_id=int(w["winery_id"]),
        need="edit",
    )
    require_studio_wine_assignment(user, int(wine_id), "edit")

    nm = (name or "").strip()

    if not nm:
        return _redirect(wine_id, err="Scrivi il nome dell’allergene.")

    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            wine_ingredients.lock_wine(cur, int(wine_id))
            present = {name.casefold(): name for name in _allergen_names(cur, int(wine_id))}
            if nm.casefold() in present:
                conn.rollback()
                return _redirect(wine_id, f"{present[nm.casefold()]} è già nell'elenco.")
            cur.execute(
                "SELECT id FROM allergens_master WHERE lower(name)=lower(%s) LIMIT 1",
                (nm,),
            )
            am = cur.fetchone()

            if am:
                cur.execute(
                    """
                    INSERT INTO wine_allergens (wine_id, allergen_id)
                    VALUES (%s,%s)
                    """,
                    (int(wine_id), int(am["id"])),
                )
            else:
                cur.execute(
                    """
                    INSERT INTO wine_allergens (wine_id, custom_text)
                    VALUES (%s,%s)
                    """,
                    (int(wine_id), nm),
                )

            conn.commit()

    return _redirect(wine_id, "Allergene aggiunto")


def _require_edit(request: Request, wine_id: int) -> dict:
    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            w = _wine(cur, int(wine_id))
    user = require_any_role(
        request,
        ("winery", "studio", "admin"),
        winery_id=int(w["winery_id"]),
        need="edit",
    )
    require_studio_wine_assignment(user, int(wine_id), "edit")
    return user


def _published_without(cur, wine_id: int, field: str) -> bool:
    """A printed QR code must not lose its last mandatory entry."""
    return field in missing_if_published(cur, wine_id)


def _audit_entries(request: Request, user: dict, wine_id: int, action: str, before: list, after: list) -> None:
    write_audit_event(
        action=action, resource_type="wine", resource_id=int(wine_id), actor=user, request=request,
        metadata={"before": before, "after": after},
    )


@router.post("/app/wine/{wine_id}/compliance/move-ingredient")
def move_ingredient(
    request: Request, wine_id: int, ingredient_id: int = Form(...), direction: str = Form(...),
    csrf_token: str = Form(""),
):
    require_csrf_or_same_origin(request, csrf_token)
    user = _require_edit(request, wine_id)
    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            before = [r["name"] for r in wine_ingredients.load(cur, int(wine_id))]
            moved = wine_ingredients.move(cur, int(wine_id), ingredient_id, direction)
            after = [r["name"] for r in wine_ingredients.load(cur, int(wine_id))]
        conn.commit()
    if not moved:
        return _redirect(wine_id, "Ordine invariato")
    _audit_entries(request, user, wine_id, "wine_ingredient_moved", before, after)
    return _redirect(wine_id, "Ordine aggiornato")


@router.post("/app/wine/{wine_id}/compliance/remove-ingredient")
def remove_ingredient(
    request: Request, wine_id: int, ingredient_id: int = Form(...), csrf_token: str = Form(""),
):
    require_csrf_or_same_origin(request, csrf_token)
    user = _require_edit(request, wine_id)
    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            wine_ingredients.lock_wine(cur, int(wine_id))
            before = [r["name"] for r in wine_ingredients.load(cur, int(wine_id))]
            cur.execute(
                "DELETE FROM wine_ingredients WHERE wine_id=%s AND ingredient_id=%s",
                (int(wine_id), ingredient_id),
            )
            removed = cur.rowcount
            if removed and _published_without(cur, int(wine_id), "ingredienti"):
                conn.rollback()
                return _redirect(wine_id, err="Non rimosso: aggiungi prima l'ingrediente corretto")
            after = [r["name"] for r in wine_ingredients.load(cur, int(wine_id))]
        conn.commit()
    if not removed:
        return _redirect(wine_id, err="Ingrediente non presente")
    _audit_entries(request, user, wine_id, "wine_ingredient_removed", before, after)
    return _redirect(wine_id, "Ingrediente rimosso")


@router.post("/app/wine/{wine_id}/compliance/remove-allergen")
def remove_allergen(request: Request, wine_id: int, name: str = Form(...), csrf_token: str = Form("")):
    require_csrf_or_same_origin(request, csrf_token)
    user = _require_edit(request, wine_id)
    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            wine_ingredients.lock_wine(cur, int(wine_id))
            before = _allergen_names(cur, int(wine_id))
            cur.execute(
                """
                DELETE FROM wine_allergens
                WHERE wine_id=%s
                  AND (allergen_id IN (SELECT id FROM allergens_master WHERE name=%s)
                       OR (allergen_id IS NULL AND custom_text=%s))
                """,
                (int(wine_id), name, name),
            )
            removed = cur.rowcount
            if removed and _published_without(cur, int(wine_id), "allergeni"):
                conn.rollback()
                return _redirect(wine_id, err="Non rimosso: aggiungi prima l'allergene corretto")
            after = _allergen_names(cur, int(wine_id))
        conn.commit()
    if not removed:
        return _redirect(wine_id, err="Allergene non presente")
    _audit_entries(request, user, wine_id, "wine_allergen_removed", before, after)
    return _redirect(wine_id, "Allergene rimosso")


def compliance_save(
    request: Request,
    wine_id: int,
    energy_kj: str = Form(""),
    energy_kcal: str = Form(""),
    fat: str = Form(""),
    saturates: str = Form(""),
    carbs: str = Form(""),
    sugars: str = Form(""),
    protein: str = Form(""),
    salt: str = Form(""),
    extra_ingredients: str = Form(""),
    story_text: str = Form(""),
    public_theme: str = Form("minimal"),

    rec_bottle_product: str = Form(""),
    rec_bottle_code: str = Form(""),
    rec_bottle_extra: str = Form(""),
    rec_bottle_note: str = Form(""),

    rec_closure_product: str = Form(""),
    rec_closure_code: str = Form(""),
    rec_closure_extra: str = Form(""),
    rec_closure_note: str = Form(""),

    rec_capsule_product: str = Form(""),
    rec_capsule_code: str = Form(""),
    rec_capsule_extra: str = Form(""),
    rec_capsule_note: str = Form(""),

    rec_label_product: str = Form(""),
    rec_label_code: str = Form(""),
    rec_label_extra: str = Form(""),
    rec_label_note: str = Form(""),

    rec_box_product: str = Form(""),
    rec_box_code: str = Form(""),
    rec_box_extra: str = Form(""),
    rec_box_note: str = Form(""),

    rec_other_product: str = Form(""),
    rec_other_code: str = Form(""),
    rec_other_extra: str = Form(""),
    rec_other_note: str = Form(""),
):
    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            w = _wine(cur, int(wine_id))

    user = require_any_role(
        request,
        ("winery", "studio", "admin"),
        winery_id=int(w["winery_id"]),
        need="edit",
    )
    require_studio_wine_assignment(user, int(wine_id), "edit")

    try:
        ekj = int((energy_kj or "").strip())
        ekcal = int((energy_kcal or "").strip())
    except Exception:
        return _redirect(wine_id, err="Scrivi l’energia in kJ e in kcal.")

    recycle_values = {
        "bottle": (rec_bottle_product, rec_bottle_code, rec_bottle_extra, rec_bottle_note),
        "closure": (rec_closure_product, rec_closure_code, rec_closure_extra, rec_closure_note),
        "capsule": (rec_capsule_product, rec_capsule_code, rec_capsule_extra, rec_capsule_note),
        "label": (rec_label_product, rec_label_code, rec_label_extra, rec_label_note),
        "box": (rec_box_product, rec_box_code, rec_box_extra, rec_box_note),
        "other": (rec_other_product, rec_other_code, rec_other_extra, rec_other_note),
    }

    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            _upsert_nutrition(
                cur,
                int(wine_id),
                ekj,
                ekcal,
                fat,
                saturates,
                carbs,
                sugars,
                protein,
                salt,
            )

            _upsert_meta(
                cur,
                int(wine_id),
                (extra_ingredients or "").strip(),
                (story_text or "").strip(),
                (public_theme or "minimal").strip() or "minimal",
            )

            for key, _label in COMPONENTS:
                product, code, extra_code, note = recycle_values.get(key, ("", "", "", ""))
                _upsert_recycle_item(
                    cur,
                    int(wine_id),
                    key,
                    product,
                    code,
                    extra_code,
                    note,
                )

            conn.commit()

    return _redirect(wine_id, "Salvato")
