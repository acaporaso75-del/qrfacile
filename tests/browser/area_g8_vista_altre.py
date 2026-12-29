"""Misure di impaginazione per le prove g8 di crediti, moduli, biglietti e stampa. Biglietti accesi, come nella loro area."""
from __future__ import annotations

from area_biglietti import MIGRAZIONI, VARIABILI  # noqa: F401 - le legge ambiente.py
from area_g8_aspetto_scatti import LARGHEZZE


def misura_vista(nav) -> bool:
    """Porta la pagina a 390 o 1280 px, come le schermate. Vero sul telefono."""
    larghezza, altezza = LARGHEZZE[nav.vista]
    nav.page.set_viewport_size({"width": larghezza, "height": altezza})
    return larghezza == 390


def riquadri(elementi) -> list[dict]:
    return elementi.evaluate_all("es => es.map(e => { const r = e.getBoundingClientRect(); return {x: r.left, y: r.top, d: r.right, b: r.bottom}; })")


def si_toccano(a: dict, b: dict) -> bool:
    return min(a["d"], b["d"]) - max(a["x"], b["x"]) > 0 and min(a["b"], b["b"]) - max(a["y"], b["y"]) > 0


# Contrasto vero del testo sul bianco della scheda, contando l'opacita' ereditata.
CONTRASTO = r"""e => {
  let opaco = 1;
  for (let n = e; n; n = n.parentElement) opaco *= +getComputedStyle(n).opacity;
  const [r, g, b, a = 1] = getComputedStyle(e).color.match(/[\d.]+/g).map(Number);
  const luce = [r, g, b].map(v => (v * a * opaco + 255 * (1 - a * opaco)) / 255)
    .map(v => v <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4).reduce((s, v, i) => s + v * [.2126, .7152, .0722][i], 0);
  return 1.05 / (luce + .05);
}"""
# Righe occupate da un testo di una sola parola: piu' di una vuol dire parola spezzata.
RIGHE = """e => { const r = document.createRange(); r.selectNodeContents(e); return new Set([...r.getClientRects()].map(q => Math.round(q.top))).size; }"""
