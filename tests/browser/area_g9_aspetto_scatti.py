"""Schermate del giro 9: come area_g8_aspetto_scatti, con i riquadri aperti e due misure in piu'.

- coperti: pulsanti e campi che stanno sopra un testo che non e' il loro;
- scorrono: zone che scorrono di lato al loro interno, dove una colonna puo' restare fuori vista.
"""
from __future__ import annotations

import json

from ambiente import USCITA
from area_g8_aspetto_scatti import LARGHEZZE, scatta

APRI = "() => document.querySelectorAll('details').forEach(d => { d.open = true; })"
ALTRE_MISURE = r"""() => {
  const nome = e => `${e.localName}${e.id ? '#' + e.id : ''}${[...e.classList].map(c => '.' + c).join('')}`;
  const testo = e => (e.innerText || e.value || '').replace(/\s+/g, ' ').trim().slice(0, 80);
  const visibile = e => { const r = e.getBoundingClientRect();
    return r.width > 1 && r.height > 1 && e.checkVisibility({opacityProperty: true, visibilityProperty: true}); };
  const fermo = e => { for (let n = e; n; n = n.parentElement) if (['fixed', 'sticky'].includes(getComputedStyle(n).position)) return true; return false; };
  const premibili = [...document.querySelectorAll('button, a[href], select, textarea, summary, input:not([type=hidden], [type=checkbox], [type=radio])')]
    .filter(e => visibile(e) && !fermo(e) && getComputedStyle(e).display !== 'inline').map(e => [e, e.getBoundingClientRect()]);
  const coperti = [], cammino = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n; (n = cammino.nextNode());) {
    const padre = n.parentElement;
    if (!n.data.trim() || !visibile(padre) || fermo(padre) || padre.closest('svg, script, style, option')) continue;
    const zona = document.createRange(); zona.selectNodeContents(n);
    for (const r of zona.getClientRects()) {
      const sopra = premibili.find(([e, q]) => !e.contains(n) && !padre.contains(e)
        && Math.min(r.right, q.right) - Math.max(r.left, q.left) > 3 && Math.min(r.bottom, q.bottom) - Math.max(r.top, q.top) > 3);
      if (sopra) { coperti.push([n.data.trim().slice(0, 60), nome(sopra[0]), testo(sopra[0])]); break; }
    }
  }
  const scorrono = [...document.body.querySelectorAll('*')].filter(e => visibile(e) && e.clientWidth && e.scrollWidth > e.clientWidth + 2
    && ['auto', 'scroll'].includes(getComputedStyle(e).overflowX)).map(e => [nome(e), e.clientWidth, e.scrollWidth, testo(e)]);
  return {coperti, scorrono};
}"""


def foto(nav, errori, ruolo: str, nome: str, indirizzo: str = "", *, stato: int = 200, aperti: bool = False, page=None) -> None:
    """Apre l'indirizzo, se serve apre tutti i riquadri chiusi, fotografa e aggiunge le misure in piu'."""
    page = page or nav.page
    larghezza, altezza = LARGHEZZE[nav.vista]
    page.set_viewport_size({"width": larghezza, "height": altezza})
    if indirizzo:
        with errori.voce(f"{ruolo} · {nome} · {indirizzo}"):
            if "#" in indirizzo:
                page.goto("about:blank")  # cambiando la sola ancora la pagina non si ricarica
            risposta = page.goto(indirizzo)
            assert risposta.status == stato, f"risposta {risposta.status}"
    if aperti:
        page.evaluate(APRI)
    scatta(nav, errori, ruolo, nome, page=page)
    file = USCITA / "aspetto" / str(larghezza) / f"{ruolo}-{nome}.json"
    if file.exists():
        misure = json.loads(file.read_text(encoding="utf-8")) | page.evaluate(ALTRE_MISURE)
        file.write_text(json.dumps(misure, ensure_ascii=False, indent=1), encoding="utf-8")
        with errori.voce(f"{ruolo} · {nome} · {larghezza} px · pulsanti sopra i testi"):
            assert not misure["coperti"], misure["coperti"][:5]


# Campi e pulsanti senza un titolo visibile, oppure attaccati a quello che li precede (meno di 6 px).
CAMPI = r"""modulo => {
  const visibile = e => e.checkVisibility() && e.getBoundingClientRect().height > 1, alto = e => e.getBoundingClientRect();
  const campi = [...modulo.querySelectorAll('input:not([type=hidden]), select, textarea')].filter(visibile);
  const testo = l => [...l.childNodes].filter(n => n.nodeType === 3 || n.localName === 'span').map(n => n.textContent).join('').trim();
  const file = [...modulo.querySelectorAll('input:not([type=hidden]), select, textarea, button, a.btn')].filter(visibile).map(alto);
  const attaccati = file.filter((r, i) => i && r.top >= file[i - 1].bottom - 1 && r.top - file[i - 1].bottom < 6).length;
  return {senza_titolo: campi.filter(c => ![...c.labels].some(l => visibile(l) && testo(l))).map(c => c.name), attaccati};
}"""
# Distanza fra una casella e la prima riga della sua frase: deve starle accanto, sulla stessa riga.
CASELLA = r"""casella => {
  const l = casella.closest('label'), n = [...l.childNodes].find(n => n.nodeType === 3 && n.data.trim()), r = document.createRange();
  r.selectNodeContents(n);
  const riga = [...r.getClientRects()].find(q => q.width > 1), c = casella.getBoundingClientRect();
  return {stessa_riga: Math.min(riga.bottom, c.bottom) - Math.max(riga.top, c.top) > 4, distanza: Math.round(riga.left - c.right), larga: Math.round(c.width)};
}"""


def casella_accanto(casella) -> None:
    misura = casella.evaluate(CASELLA)
    assert misura["stessa_riga"] and 0 <= misura["distanza"] <= 16 and misura["larga"] <= 32, misura
