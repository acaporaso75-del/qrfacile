from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse

from qrfacile_app.auth_core import require_any_role
from qrfacile_app.g6_parole import ADD_LABEL_HINT, LABEL_ASSIGNED, NOT_ASSIGNED, label_type_name, language_words, permission_words
from qrfacile_app.services.collaboration_access import list_wine_access
from qrfacile_app.ui_shell import esc, page
from qrfacile_app.wine_hub_ui import _SELF_MANAGED

router = APIRouter(tags=["collaboration-access"])
# Solo le conferme inviate da collaboration_management_ui, e solo a chi decide chi lavora: un altro testo nell'indirizzo non si mostra.
_NOTICES = frozenset({LABEL_ASSIGNED, *_SELF_MANAGED.values()})


def _studio_options(studios: list[dict], current_id: int = 0) -> str:
    options = ["<option value=''>Scegli uno studio o un collaboratore</option>"]
    for studio in studios:
        name = studio.get("studio_name") or studio.get("email") or "Senza nome"
        edit_note = "può modificare" if studio.get("can_edit") else "può solo guardare"
        studio_id = int(studio['studio_user_id'])
        selected = " selected" if studio_id == int(current_id or 0) else ""
        current = " · attuale" if selected else ""
        options.append(f"<option value='{studio_id}'{selected}>{esc(str(name))} · {esc(edit_note)}{current}</option>")
    return "".join(options)


def _access_html(wine_id: int, data: dict, role: str) -> str:
    studios = data.get("studios") or []
    rows = []
    for item in data.get("labels") or []:
        label_id = int(item.get("label_id") or 0)
        assigned = bool(item.get("collaboration_id"))
        current_id = int(item.get("studio_user_id") or item.get("collaborator_user_id") or 0)
        studio_options = _studio_options(studios, current_id)
        studio = item.get("studio_name") or "Gestione diretta della cantina"
        permissions_text = permission_words(item) if assigned else "La cantina gestisce direttamente questa etichetta"
        status = f"Assegnata a: {studio}" if assigned else "Gestione diretta della cantina"

        controls = ""
        if role in {"winery", "admin"}:
            if studios:
                controls = f"""
                <div class='accessControls'>
                  <form method='post' action='/app/label/{label_id}/acl/assign'>
                    <label>{'Cambia studio o collaboratore' if assigned else 'Assegna a studio o collaboratore'}</label>
                    <select aria-label="{'Cambia studio o collaboratore' if assigned else 'Assegna a studio o collaboratore'}" name='studio_user_id' required>{studio_options}</select>
                    <select aria-label='Permessi sull&#39;etichetta' name='profile'>
                      <option value='graphic' selected>Lavora su grafica e contenuti</option>
                      <option value='view'>Può soltanto vedere</option>
                    </select>
                    <button class='btn btn-primary' type='submit'>{'Cambia studio o collaboratore' if assigned else 'Assegna a studio o collaboratore'}</button>
                  </form>
                  {f'''<form method='post' action='/app/label/{label_id}/acl/clear' onsubmit="return confirm('Togliere l’assegnazione e passare alla gestione diretta? Lo studio o il collaboratore e lo storico non saranno eliminati.');">
                    <button class='btn' type='submit'>Rimuovi assegnazione · Gestisco io</button>
                  </form>''' if assigned else ''}
                </div>
                """
            elif role == "admin":
                controls = "<div class='p'>Nessuno studio o collaboratore collegato: l’invito lo manda la cantina dal suo account.</div>"
            else:
                controls = "<a class='btn btn-primary' href='/app/winery/settings#invite-studio'>Invita prima uno studio</a><div class='p'>Per invitare un collaboratore apri il <a href='/app/invitations'>Centro inviti</a>.</div>"

        rows.append(f"""
        <article class='card accessLabelCard'>
          <div class='accessLabelTop'>
            <div>
              <div class='accessKicker'>Etichetta #{label_id}</div>
              <div class='h2'>{esc(label_type_name(item.get('label_type')) or 'Etichetta')}</div>
              <div class='p'>{esc(language_words(item.get('language')))}</div>
            </div>
            <span class='accessStatus {'assigned' if assigned else ''}'>{'🏢' if assigned else '👤'} {esc(status)}</span>
          </div>
          <div class='accessWho'><b>{esc(status)}</b><span>{esc(permissions_text)}</span></div>
          <div class='accessRule'>Studi e collaboratori non possono pubblicare. La pubblicazione resta sempre riservata alla cantina.</div>
          {controls}
        </article>
        """)

    # Only the winery and the admin can open the page of the authorized studios.
    studios_link = "<a class='btn' href='/app/winery/settings'>1. Studi e collaboratori</a>" if role in {"winery", "admin"} else ""
    empty_text = NOT_ASSIGNED if role == "studio" else f"Questo vino non ha ancora etichette. Per aggiungerne una torna al vino, {ADD_LABEL_HINT}."
    empty = f"<div class='card'><div class='p'>{empty_text}</div></div>" if not rows else ""
    return f"""
    <style>
      .accessHero{{display:grid;grid-template-columns:minmax(0,1fr) 320px;gap:18px;align-items:center}}
      .accessHeroPanel{{display:grid;gap:10px}}
      .accessHeroPanel div{{padding:14px;border-radius:15px;border:1px solid var(--border);background:var(--card)}}
      .accessHeroPanel span{{display:block;color:var(--muted);font-size:12px;font-weight:900}}
      .accessHeroPanel b{{display:block;margin-top:5px;font-size:20px}}
      .accessSteps{{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px;margin-top:14px}}
      .accessSteps div{{padding:13px;border:1px solid var(--border);border-radius:14px;background:var(--card)}}
      .accessSteps b{{display:block}}.accessSteps span{{display:block;color:var(--muted);font-size:12px;margin-top:4px}}
      .accessGrid{{display:grid;gap:12px;margin-top:14px}}
      .accessLabelCard{{display:grid;gap:13px}}
      .accessLabelTop{{display:flex;justify-content:space-between;gap:12px;align-items:flex-start;flex-wrap:wrap}}
      .accessKicker{{font-size:11px;font-weight:950;color:#0f766e;text-transform:uppercase;letter-spacing:.07em}}
      .accessStatus{{padding:7px 10px;border-radius:999px;background:#e2e8f0;color:#334155;font-size:12px;font-weight:900}}
      .accessStatus.assigned{{background:#dcfce7;color:#166534}}
      .accessWho{{display:grid;gap:4px;padding:14px;border-radius:14px;background:rgba(248,250,252,.86);border:1px solid var(--border)}}
      .accessWho span,.accessRule{{font-size:13px;color:var(--muted)}}
      .accessRule{{font-weight:850}}
      .accessControls{{display:flex;gap:10px;align-items:end;flex-wrap:wrap;padding-top:4px;border-top:1px solid var(--border)}}
      .accessControls form:first-child{{display:grid;grid-template-columns:minmax(210px,1fr) minmax(190px,1fr) auto;gap:8px;align-items:end;flex:1}}
      .accessControls label{{grid-column:1/-1;color:var(--muted);font-size:12px;font-weight:900}}
      @media(max-width:820px){{.accessHero,.accessSteps,.accessControls form:first-child{{grid-template-columns:1fr}}.accessControls{{align-items:stretch}}.accessControls form,.accessControls .btn{{width:100%}}}}
    </style>
    <div class='card accessHero'>
      <div>
        <div class='accessKicker'>Accessi e responsabilità</div>
        <div class='h1'>Chi lavora su ogni etichetta</div>
        <div class='p'>Tre passaggi semplici: collega uno studio o un collaboratore, assegnagli una singola etichetta, poi la cantina controlla e pubblica.</div>
        <div class='row' style='margin-top:14px'>
          {studios_link}
          <a class='btn' href='/app/wine/{int(wine_id)}'>Torna al vino</a>
        </div>
      </div>
      <div class='accessHeroPanel'>
        <div><span>Etichette</span><b>{len(data.get('labels') or [])}</b></div>
        <div><span>Studi e collaboratori disponibili</span><b>{len(studios)}</b></div>
        <div><span>Pubblicazione da studi e collaboratori</span><b>Mai consentita</b></div>
      </div>
    </div>
    <div class='accessSteps'>
      <div><b>1. Collega</b><span>La cantina invita uno studio o un collaboratore.</span></div>
      <div><b>2. Assegna</b><span>Sceglie su quale etichetta può lavorare.</span></div>
      <div><b>3. Approva</b><span>La cantina verifica e pubblica il risultato.</span></div>
    </div>
    <div class='accessGrid'>{''.join(rows)}{empty}</div>
    """


@router.get("/api/wines/{wine_id}/access", response_class=JSONResponse)
def wine_access_api(request: Request, wine_id: int):
    user = require_any_role(request, ("admin", "winery", "studio"))
    return JSONResponse(list_wine_access(user, wine_id))


@router.get("/app/wine/{wine_id}/access-center", response_class=HTMLResponse)
def wine_access_center(request: Request, wine_id: int, msg: str = ""):
    user = require_any_role(request, ("admin", "winery", "studio"))
    data = list_wine_access(user, wine_id)
    role = str(user.get("role") or "").lower()
    return HTMLResponse(page(
        title="Accessi etichette",
        subtitle="Autorizzazioni e collaborazione",
        body_html=_access_html(wine_id, data, role),
        msg=msg if role in {"winery", "admin"} and msg in _NOTICES else "",
        user_email=str(user.get("email") or ""),
        role=role,
        credits=user.get("credits") if isinstance(user.get("credits"), dict) else None,
    ))
