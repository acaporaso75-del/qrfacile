from __future__ import annotations

import re
from typing import Callable

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware


WINE_COMPLIANCE_PATH = re.compile(r"^/app/wine/(?P<wine_id>\d+)/compliance/?$")


class ComplianceScoreMiddleware(BaseHTTPMiddleware):
    """Embed the deterministic compliance score in the existing wine page.

    The widget reads the authenticated JSON report from the same origin. It does
    not execute AI and does not alter the existing form or publication workflow.
    """

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        response = await call_next(request)
        match = WINE_COMPLIANCE_PATH.match(request.url.path)
        content_type = response.headers.get("content-type", "").lower()

        if (
            request.method != "GET"
            or not match
            or response.status_code != 200
            or "text/html" not in content_type
        ):
            return response

        body = b"".join([chunk async for chunk in response.body_iterator])
        try:
            html = body.decode("utf-8")
        except UnicodeDecodeError:
            return Response(
                content=body,
                status_code=response.status_code,
                headers=dict(response.headers),
                media_type=response.media_type,
            )

        wine_id = int(match.group("wine_id"))
        widget = _score_widget(wine_id)
        marker = "</body>"
        html = html.replace(marker, f"{widget}{marker}", 1) if marker in html else html + widget

        headers = dict(response.headers)
        headers.pop("content-length", None)
        return Response(
            content=html,
            status_code=response.status_code,
            headers=headers,
            media_type="text/html",
        )


def _score_widget(wine_id: int) -> str:
    return f"""
<style>
  .qrfScoreWidget{{margin-top:14px;padding:16px;border:1px solid rgba(2,8,23,.08);border-radius:20px;background:rgba(255,255,255,.88);box-shadow:0 14px 35px rgba(2,8,23,.06)}}
  .qrfScoreHead{{display:flex;align-items:center;justify-content:space-between;gap:12px}}
  .qrfScoreTitle{{font-size:12px;font-weight:950;letter-spacing:.08em;text-transform:uppercase;color:#556377}}
  .qrfScoreValue{{font-size:36px;font-weight:950;line-height:1;color:#0f172a}}
  .qrfScoreValue small{{font-size:14px;color:#556377}}
  .qrfScoreBar{{height:9px;margin-top:12px;border-radius:999px;background:#e5e7eb;overflow:hidden}}
  .qrfScoreBar span{{display:block;height:100%;width:0;background:linear-gradient(90deg,#7a0026,#10b981);transition:width .35s ease}}
  .qrfScoreCounts{{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin-top:12px}}
  .qrfScoreCounts div{{padding:9px;border:1px solid rgba(2,8,23,.07);border-radius:13px;text-align:center;background:#fff}}
  .qrfScoreCounts b{{display:block;font-size:18px}}.qrfScoreCounts span{{font-size:11px;color:#556377;font-weight:850}}
  .qrfScoreBig{{margin-top:8px;font-size:20px;font-weight:950;line-height:1.25}}.qrfScoreBig.ready{{color:#166534}}.qrfScoreBig.blocked{{color:#991b1b}}
  .qrfScoreHint{{margin-top:6px;font-size:14px;font-weight:800;color:#92400e}}
  .qrfScoreState{{margin-top:12px;font-size:13px;font-weight:850;color:#475569}}
  .qrfScoreState.blocked{{color:#991b1b}}.qrfScoreState.ready{{color:#166534}}
  .qrfScoreLink{{display:inline-flex;margin-top:12px;font-weight:850;text-decoration:none}}
  @media(prefers-reduced-motion:reduce){{.qrfScoreBar span{{transition:none}}}}
</style>
<script>
(function(){{
  const target=document.querySelector('.complianceHeroCard');
  if(!target || document.getElementById('qrf-score-widget')) return;
  const box=document.createElement('section');
  box.id='qrf-score-widget';
  box.className='qrfScoreWidget';
  box.setAttribute('aria-live','polite');
  target.prepend(box);

  function draw(report){{
    // The server lists the data to complete with the same checks of the publication: here they are only counted.
    if(!Array.isArray(report.mandatory_missing)) throw new Error('mandatory_missing');
    const missing=report.mandatory_missing.length, warnings=Number(report.suggestions)||0, blocked=missing>0;
    // Plain language for wineries: no score, no PASS/WARNING/ERROR codes.
    box.innerHTML=''
      +'<div class="qrfScoreTitle">Stato dei dati obbligatori</div>'
      +'<div class="qrfScoreBig '+(blocked?'blocked':'ready')+'">'
      +(blocked?(missing===1?'Manca 1 dato obbligatorio':'Mancano '+missing+' dati obbligatori'):'✓ Tutti i dati obbligatori sono presenti')
      +'</div>'
      +(warnings?'<div class="qrfScoreHint">'+warnings+' '+(warnings===1?'suggerimento facoltativo':'suggerimenti facoltativi')+' da controllare</div>':'')
      +'<div class="qrfScoreState '+(blocked?'blocked':'ready')+'">'
      +(blocked?'Sono presenti errori bloccanti: '+(report.can_publish?'completali per pubblicare.':'la cantina può pubblicare solo quando sono completi.')
        :'Nessun errore bloccante rilevato: '+(report.can_publish?'puoi pubblicare.':'la pubblicazione spetta alla cantina.'))
      +' Revisione umana obbligatoria: la verifica finale resta alla cantina.</div>'
      +'<a class="qrfScoreLink" href="/app/wine/{wine_id}/compliance-report">Vedi il dettaglio dei controlli →</a>';
  }}
  function drawUnavailable(){{
    box.innerHTML='<div class="qrfScoreTitle">Stato dei dati obbligatori</div><div class="qrfScoreState blocked">Controllo non disponibile in questo momento: riprova tra poco.</div><a class="qrfScoreLink" href="/app/wine/{wine_id}/compliance-report">Vedi il dettaglio dei controlli →</a>';
  }}
  // Reserve now the room of the tallest answer: when it arrives nothing below moves. In WebKit a button
  // pressed in that instant lost the click, even if the page then went back in place by itself.
  // Which text is the tallest depends on the width, so every kind of answer is measured, the failed check too.
  function reserve(){{
    let tallest=0;
    function measure(){{tallest=Math.max(tallest,box.getBoundingClientRect().height);}}
    box.style.minHeight='';
    [0,1,10].forEach(function(missing){{[1,10].forEach(function(suggestions){{[true,false].forEach(function(can_publish){{
      draw({{mandatory_missing:Array(missing),suggestions:suggestions,can_publish:can_publish}});measure();
    }});}});}});
    drawUnavailable();measure();
    box.style.minHeight=Math.ceil(tallest)+'px';
    box.innerHTML='<div class="qrfScoreTitle">Stato dei dati obbligatori</div><div class="qrfScoreState">Controllo in corso…</div>';
  }}
  let waiting=true, width=window.innerWidth;
  reserve();
  // Only a new width counts (a turned phone): it moves the whole page anyway. Waiting for the answer the room
  // is measured again; after the answer it is no longer needed.
  window.addEventListener('resize',function(){{
    if(window.innerWidth===width) return;
    width=window.innerWidth;
    if(waiting) reserve(); else box.style.minHeight='';
  }});

  fetch('/api/wines/{wine_id}/compliance-report',{{headers:{{'Accept':'application/json'}},credentials:'same-origin'}})
    .then(function(response){{if(!response.ok) throw new Error('HTTP '+response.status);return response.json();}})
    .then(function(report){{
      waiting=false;
      draw(report);
    }})
    .catch(function(){{
      waiting=false;
      drawUnavailable();
    }});
}})();
</script>
"""
