"""Contrasto vero fra un testo e cio' che gli sta dietro, anche una foto: si fotografa lo sfondo con il testo reso trasparente."""
from __future__ import annotations

import io

from PIL import Image

# Le righe di testo come le disegna il browser, una per una, con il loro colore.
RIGHE = """radice => { const esito = [], giro = document.createTreeWalker(radice, NodeFilter.SHOW_TEXT);
  while (giro.nextNode()) { const nodo = giro.currentNode; if (!nodo.data.trim()) continue;
    const zona = document.createRange(), stile = getComputedStyle(nodo.parentElement); zona.selectNodeContents(nodo);
    // Con un'interlinea stretta il riquadro del carattere sborda sull'elemento vicino: conta solo l'altezza della riga.
    for (const r of zona.getClientRects()) { const alta = Math.min(r.height, parseFloat(stile.lineHeight) || r.height);
      if (r.width > 2) esito.push({testo: nodo.data.replace(/\\s+/g, ' ').trim().slice(0, 40),
      colore: stile.color.match(/[\\d.]+/g).slice(0, 3).map(Number),
      x: r.left + scrollX, y: r.top + scrollY + (r.height - alta) / 2, w: r.width, h: alta}); } }
  return esito; }"""


def luce(colore):
    r, g, b = (v / 12.92 if v <= .03928 else ((v + .055) / 1.055) ** 2.4 for v in (c / 255 for c in colore))
    return .2126 * r + .7152 * g + .0722 * b


def contrasto(a, b):
    a, b = sorted((luce(a), luce(b)))
    return (b + .05) / (a + .05)


def contrasti(page, selettore: str) -> list[tuple[str, float]]:
    """[(testo, contrasto nel punto peggiore)] per ogni riga di testo dentro l'elemento."""
    righe = page.locator(selettore).evaluate(RIGHE)
    stile = page.add_style_tag(content=f"{selettore} * {{color:transparent !important;transition:none !important}}")
    page.wait_for_function("s => getComputedStyle(document.querySelector(s + ' h1')).color === 'rgba(0, 0, 0, 0)'", arg=selettore)
    foto = Image.open(io.BytesIO(page.screenshot(full_page=True, animations="disabled"))).convert("RGB")
    stile.evaluate("s => s.remove()")
    esito = []
    for r in righe:
        zona = foto.crop((int(r["x"]), int(r["y"]), int(r["x"] + r["w"]), int(r["y"] + r["h"])))
        esito.append((r["testo"], round(min(contrasto(r["colore"], c) for _, c in zona.getcolors(zona.width * zona.height)), 2)))
    return esito
