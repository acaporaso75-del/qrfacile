from __future__ import annotations

import json

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse

from qrfacile_app.auth_core import require_any_role
from qrfacile_app.services.recycling_catalog import (
    CATALOG_SOURCE,
    CATALOG_VERSION,
    PACKAGING_PRESETS,
    RECYCLING_CATALOG,
    get_recycling_suggestions,
)
from qrfacile_app.wine_compliance_ui import compliance_get as legacy_compliance_get

router = APIRouter(tags=["recycling-guidance"])


COMPONENT_LABELS = {
    "bottle": "Bottiglia",
    "closure": "Tappo",
    "capsule": "Capsula",
    "label": "Etichetta",
    "box": "Scatola",
    "other": "Altro",
}


def _section_markup() -> dict[str, str]:
    """Blocks shown inside the packaging section, by the marker they replace."""
    return {
        "<!-- qrf-recycling-alert -->":
            '<div id="qrf-recycling-alert" class="qrfRecycleAlert" role="alert" aria-live="assertive"></div>',
        "<!-- qrf-recycling-help -->": f"""
        <details class="qrfRecycleHelp">
          <summary>Catalogo riciclabilità {CATALOG_VERSION}: fonte e avvertenze</summary>
          Fonte di classificazione: {CATALOG_SOURCE}. Il sistema propone materiali coerenti con ciascun componente, compila il codice e l’indicazione di raccolta e segnala le incongruenze prima del salvataggio. I valori personalizzati restano ammessi, ma richiedono verifica con il fornitore dell’imballaggio. Le indicazioni di raccolta devono sempre essere confrontate con le disposizioni del Comune.
        </details>""",
    }


def _guidance_markup() -> str:
    catalog_json = json.dumps(RECYCLING_CATALOG, ensure_ascii=False)
    suggestions = {
        component: get_recycling_suggestions(component)
        for component in COMPONENT_LABELS
    }
    suggestions_json = json.dumps(suggestions, ensure_ascii=False)
    component_labels_json = json.dumps(COMPONENT_LABELS, ensure_ascii=False)
    presets_json = json.dumps(PACKAGING_PRESETS, ensure_ascii=False)
    datalists = "".join(
        f'''<datalist id="qrf-recycling-materials-{component}">
          {''.join(f'<option value="{item["material"]}">{item["family"]} · {item["code"] or "codice da inserire"}</option>' for item in items)}
        </datalist>
        <datalist id="qrf-recycling-codes-{component}">
          {''.join(f'<option value="{item["code"]}">{item["material"]}</option>' for item in items if item["code"])}
        </datalist>'''
        for component, items in suggestions.items()
    )
    return f"""
    <style>
      .qrfRecycleStatus{{display:block;margin-top:7px;font-size:12px;font-weight:850;color:#64748b}}
      .qrfRecycleStatus.known{{color:#166534}}.qrfRecycleStatus.custom{{color:#92400e}}.qrfRecycleStatus.invalid{{color:#b91c1c}}
      .qrfRecycleTools{{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-top:8px}}
      .qrfRecycleReset{{border:1px solid rgba(15,23,42,.16);background:#fff;border-radius:10px;padding:6px 9px;font-size:12px;font-weight:800;cursor:pointer}}
      .qrfRecycleReset:hover{{background:#f8fafc}}
      .qrfRecycleAccept{{border:0;background:#0f766e;color:#fff;border-radius:10px;padding:7px 10px;font-size:12px;font-weight:850;cursor:pointer}}
      .qrfRecycleCollection{{display:block;margin-top:7px;font-size:12px;color:#475569}}
      .qrfRecycleHelp{{margin-top:14px;padding:14px;border:1px solid rgba(2,8,23,.08);border-radius:16px;background:rgba(248,250,252,.86)}}
      .qrfRecycleHelp summary{{cursor:pointer;font-weight:800}}
      .qrfRecycleAlert{{display:none;margin:14px 0;padding:13px 14px;border-radius:14px;border:1px solid #fecaca;background:#fff1f2;color:#991b1b;font-weight:750}}
      .qrfRecycleAlert.show{{display:block}}
      .qrfRecycleAlert ul{{margin:7px 0 0 18px;padding:0}}
      .qrfPackagingPresets{{margin:0 0 14px;padding:14px 16px;border:2px solid #14b8a6;border-radius:16px;background:#f0fdfa}}
      .qrfPackagingPresets p{{margin:4px 0 10px;color:#475569}}
      .qrfPackagingPresetButtons{{display:grid;gap:8px}}
      .qrfPackagingPresetButtons .btn{{text-align:left;white-space:normal}}
      .qrfPackagingPresetStatus{{margin-top:8px;font-weight:700;color:#0f766e}}
    </style>
    {datalists}
    <script>
    (() => {{
      const catalog = {catalog_json};
      const suggestions = {suggestions_json};
      const componentLabels = {component_labels_json};
      const presets = {presets_json};
      const normalize = value => String(value || '').trim().toLowerCase().replace(/\\s+/g, ' ');
      const byMaterial = new Map(catalog.map(item => [normalize(item.material), item]));
      const compact = value => String(value || '').replace(/\\s+/g, '').toUpperCase();
      const byCode = new Map(catalog.filter(item => item.code).map(item => [compact(item.code), item]));
      const lookupCode = value => {{
        const key = compact(value);
        const half = key.length % 2 === 0 ? key.slice(0, key.length / 2) : '';
        return byCode.get(key) || (half && half === key.slice(key.length / 2) ? byCode.get(half) : undefined);
      }};
      const tracked = [];

      document.querySelectorAll('input[name^="rec_"][name$="_product"]').forEach(product => {{
        const prefix = product.name.slice(0, -8);
        const component = prefix.replace(/^rec_/, '');
        const code = document.querySelector(`input[name="${{prefix}}_code"]`);
        const note = document.querySelector(`input[name="${{prefix}}_note"]`);
        if (!code) return;

        product.setAttribute('list', `qrf-recycling-materials-${{component}}`);
        product.setAttribute('autocomplete', 'off');
        code.setAttribute('list', `qrf-recycling-codes-${{component}}`);
        code.setAttribute('autocomplete', 'off');

        const status = document.createElement('span');
        status.className = 'qrfRecycleStatus';
        status.setAttribute('aria-live', 'polite');
        code.insertAdjacentElement('afterend', status);

        const tools = document.createElement('div');
        tools.className = 'qrfRecycleTools';
        const reset = document.createElement('button');
        reset.type = 'button';
        reset.className = 'qrfRecycleReset';
        reset.textContent = 'Ripristina suggerimento';
        tools.appendChild(reset);
        const accept = document.createElement('button');
        accept.type = 'button'; accept.className = 'qrfRecycleAccept'; accept.textContent = 'Usa codice suggerito'; accept.hidden = true;
        tools.appendChild(accept);
        status.insertAdjacentElement('afterend', tools);
        const collection = document.createElement('span'); collection.className='qrfRecycleCollection';
        tools.insertAdjacentElement('afterend', collection);

        const preferred = suggestions[component] || [];
        const recommended = preferred.find(item => !item.custom) || null;

        const evaluate = () => {{
          const materialItem = byMaterial.get(normalize(product.value));
          const codeItem = lookupCode(code.value);
          const item = codeItem || materialItem || null;
          const hasValue = product.value.trim() || code.value.trim();
          accept.hidden = true;
          collection.textContent = item && item.collection ? `Indicazione di raccolta: ${{item.collection}}` : '';

          if (!hasValue) {{
            status.className = 'qrfRecycleStatus';
            status.textContent = '';
            return {{state: 'empty', item: null}};
          }}
          if (!code.value.trim() || code.value.trim() === '-') {{
            status.className = 'qrfRecycleStatus invalid';
            status.textContent = 'Inserire il codice del materiale prima del salvataggio.';
            return {{state: 'missing-code', item}};
          }}
          if (!item || item.custom) {{
            status.className = 'qrfRecycleStatus custom';
            status.textContent = 'Valore personalizzato: conservarlo, ma verificarlo con il fornitore dell’imballaggio.';
            return {{state: 'custom', item}};
          }}
          if (materialItem && codeItem && materialItem.code !== codeItem.code) {{
            status.className = 'qrfRecycleStatus invalid';
            status.textContent = `Materiale e codice non coincidono: ${{materialItem.code}} atteso per il materiale selezionato.`;
            accept.hidden = false;
            return {{state: 'mismatch', item: codeItem}};
          }}
          if (!(item.components || []).includes(component)) {{
            status.className = 'qrfRecycleStatus invalid';
            status.textContent = `Codice presente nel catalogo, ma non consigliato per ${{componentLabels[component] || component}}.`;
            return {{state: 'wrong-component', item}};
          }}
          status.className = 'qrfRecycleStatus known';
          status.textContent = `Valido · ${{item.material}} · ${{item.collection}}`;
          return {{state: 'known', item}};
        }};

        const apply = item => {{
          if (!item) return evaluate();
          product.value = item.material || product.value;
          if (item.code) code.value = item.code;
          if (note && item.collection) note.value = item.collection;
          return evaluate();
        }};

        const applyFromMaterial = () => {{
          const item = byMaterial.get(normalize(product.value));
          if (item && item.code) code.value = item.code;
          if (item && note && !note.value.trim() && item.collection) note.value = item.collection;
          evaluate();
        }};
        const applyFromCode = () => {{
          const item = lookupCode(code.value);
          if (item && item.code) code.value = item.code;
          if (item && !product.value.trim()) product.value = item.material;
          if (item && note && !note.value.trim() && item.collection) note.value = item.collection;
          evaluate();
        }};

        product.addEventListener('change', applyFromMaterial);
        product.addEventListener('input', evaluate);
        product.addEventListener('blur', applyFromMaterial);
        code.addEventListener('change', applyFromCode);
        code.addEventListener('input', evaluate);
        code.addEventListener('blur', applyFromCode);
        reset.addEventListener('click', () => apply(recommended));
        accept.addEventListener('click', () => applyFromMaterial());

        product.placeholder = preferred.length
          ? 'es. ' + preferred.slice(0, 3).map(item => item.material.split(' - ')[0]).join(', ')
          : product.placeholder;

        tracked.push({{component, product, code, note, evaluate, apply}});
        evaluate();
      }});

      const list = document.querySelector('#riciclabilita .complianceRecycleList');
      if (list && tracked.length && presets.length) {{
        const bar = document.createElement('div');
        bar.className = 'qrfPackagingPresets';
        bar.innerHTML = '<b>Scegli il tuo imballaggio e compiliamo noi codici e raccolta</b>'
          + '<p>Poi puoi modificare qualsiasi riga. Ricordati di salvare.</p>';
        const buttons = document.createElement('div');
        buttons.className = 'qrfPackagingPresetButtons';
        presets.forEach(preset => {{
          const button = document.createElement('button');
          button.type = 'button';
          button.className = 'btn';
          button.textContent = preset.label;
          button.addEventListener('click', () => {{
            const covered = new Set(presets.flatMap(item => Object.keys(item.items)));
            tracked.forEach(entry => {{
              const wanted = preset.items[entry.component];
              if (!wanted) {{
                // e.g. a screw cap has no capsule: clear rows the preset does not use.
                if (covered.has(entry.component)) {{
                  [entry.product, entry.code, entry.note].forEach(input => {{ if (input) input.value = ''; }});
                  entry.evaluate();
                }}
                return;
              }}
              const item = lookupCode(wanted);
              if (item) {{
                entry.apply(item);
                [entry.product, entry.code].forEach(input => input.dispatchEvent(new Event('input', {{bubbles: true}})));
              }}
            }});
            bar.querySelector('[role="status"]').textContent = 'Fatto: controlla le righe qui sotto e premi Salva.';
          }});
          buttons.appendChild(button);
        }});
        bar.appendChild(buttons);
        const done = document.createElement('div');
        done.setAttribute('role', 'status');
        done.setAttribute('aria-live', 'polite');
        done.className = 'qrfPackagingPresetStatus';
        bar.appendChild(done);
        list.insertAdjacentElement('beforebegin', bar);
      }}

      const form = tracked.length ? tracked[0].product.closest('form') : null;
      const alertBox = document.getElementById('qrf-recycling-alert');
      if (form && alertBox) {{
        form.addEventListener('submit', event => {{
          const problems = [];
          let firstWrong = null;
          tracked.forEach(entry => {{
            const result = entry.evaluate();
            const reason = {{
              'missing-code': 'manca il codice di riciclo.',
              'mismatch': 'materiale e codice non vanno d’accordo.',
              'wrong-component': 'questo codice non è adatto a questa parte.',
            }}[result.state];
            // An old row left as it was does not stop the correction of the other data.
            const untouched = [entry.product, entry.code].every(input => input.value === input.defaultValue);
            if (!reason || (untouched && entry.product.defaultValue + entry.code.defaultValue)) return;
            if (!problems.length) firstWrong = entry.code;
            problems.push(`${{componentLabels[entry.component] || entry.component}}: ${{reason}}`);
          }});
          if (!problems.length) {{
            alertBox.className = 'qrfRecycleAlert';
            alertBox.innerHTML = '';
            return;
          }}
          event.preventDefault();
          alertBox.className = 'qrfRecycleAlert show';
          alertBox.innerHTML = '<b>Correggere prima del salvataggio:</b><ul>' + problems.map(item => `<li>${{item}}</li>`).join('') + '</ul>';
          document.dispatchEvent(new CustomEvent('qrf:show-section', {{detail: 'recycling'}}));
          firstWrong.focus({{preventScroll: true}});
          alertBox.scrollIntoView({{block: 'center'}});
        }});
      }}
    }})();
    </script>
    """


@router.get("/api/compliance/recycling-catalog", response_class=JSONResponse)
def recycling_catalog_api(request: Request):
    require_any_role(request, ("admin", "studio", "winery"))
    return JSONResponse({
        "catalog_version": CATALOG_VERSION,
        "source": CATALOG_SOURCE,
        "count": len(RECYCLING_CATALOG),
        "items": RECYCLING_CATALOG,
        "suggestions": {
            component: get_recycling_suggestions(component)
            for component in COMPONENT_LABELS
        },
    })


@router.get("/app/wine/{wine_id}/compliance", response_class=HTMLResponse)
def guided_compliance_get(request: Request, wine_id: int, msg: str = "", err: str = ""):
    response = legacy_compliance_get(request, wine_id, msg, err)
    body = response.body.decode("utf-8")
    for placeholder, block in _section_markup().items():
        body = body.replace(placeholder, block, 1)
    marker = "</body>"
    if marker in body:
        body = body.replace(marker, _guidance_markup() + marker, 1)
    headers = dict(response.headers)
    headers.pop("content-length", None)
    return HTMLResponse(body, status_code=response.status_code, headers=headers)
