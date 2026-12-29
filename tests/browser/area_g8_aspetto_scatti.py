"""Schermate a pagina intera e misure: scorrimento di lato, immagini rotte, contrasto, testi tagliati, pulsanti sovrapposti."""
from __future__ import annotations

import json

from ambiente import USCITA

LARGHEZZE = {"telefono-390": (390, 844), "desktop": (1280, 900)}

# Solo osservazioni: finiscono nel file accanto alla schermata, per chi la guarda.
MISURE = r"""() => {
  const largo = document.documentElement.clientWidth, fuori = [], tagliati = [], contrasto = [], piccoli = [], bassi = [], sovrapposti = [];
  const nome = e => `${e.localName}${e.id ? '#' + e.id : ''}${[...e.classList].map(c => '.' + c).join('')}`;
  const testo = e => (e.innerText || e.value || '').replace(/\s+/g, ' ').trim().slice(0, 80);
  const visibile = e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    return r.width > 1 && r.height > 1 && s.visibility !== 'hidden' && e.checkVisibility({opacityProperty: true}); };
  const scorre = e => { for (let n = e.parentElement; n && n !== document.body; n = n.parentElement)
    if (['auto', 'scroll', 'hidden', 'clip'].includes(getComputedStyle(n).overflowX)) return true; return false; };
  const colore = c => { const v = (c.match(/[\d.]+/g) || []).map(Number); return c.startsWith('rgb') ? [v[0], v[1], v[2], v[3] ?? 1] : null; };
  const sopra = (a, b) => [0, 1, 2].map(i => a[i] * a[3] + b[i] * (1 - a[3])).concat(1);
  const luce = c => { const [r, g, b] = c.slice(0, 3).map(v => { v /= 255; return v <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4; });
    return .2126 * r + .7152 * g + .0722 * b; };
  const sfondo = e => { const strati = []; let immagine = false;
    for (let n = e; n; n = n.parentElement) { const s = getComputedStyle(n);
      if (s.backgroundImage !== 'none') immagine = true;
      const c = colore(s.backgroundColor); if (c && c[3] > 0) { strati.push(c); if (c[3] === 1) break; } }
    return [strati.reverse().reduce((b, c) => sopra(c, b), [255, 255, 255, 1]), immagine]; };
  for (const e of document.body.querySelectorAll('*')) {
    if (!visibile(e)) continue;
    const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    if ((r.right > largo + 1 || r.left < -1) && !scorre(e)) fuori.push([nome(e), Math.round(r.left), Math.round(r.right), testo(e)]);
    const suo = [...e.childNodes].some(n => n.nodeType === 3 && n.data.trim());
    if (!suo && !e.matches('input[type=submit]')) continue;
    if (s.overflowX !== 'visible' && e.scrollWidth > e.clientWidth + 2 && s.display !== 'inline') tagliati.push([nome(e), testo(e)]);
    const punti = parseFloat(s.fontSize);
    if (punti < 12) piccoli.push([nome(e), punti, testo(e)]);
    const davanti = colore(s.color), [dietro, immagine] = sfondo(e);
    if (davanti && !e.closest(':disabled')) {
      const a = luce(sopra(davanti, dietro)), b = luce(dietro), n = (Math.max(a, b) + .05) / (Math.min(a, b) + .05);
      if (n < (punti >= 24 || punti >= 18.66 && +s.fontWeight >= 700 ? 3 : 4.5))
        contrasto.push([nome(e), +n.toFixed(2), s.color, `rgb(${dietro.slice(0, 3).map(Math.round)})`, immagine ? 'sfondo con immagine o sfumatura: da guardare' : '', testo(e)]);
    }
  }
  const premibili = [...document.querySelectorAll('button, a[href], select, input:not([type=hidden]), summary, textarea')].filter(visibile)
    .filter(e => getComputedStyle(e).display !== 'inline').map(e => [e, e.getBoundingClientRect()]);
  premibili.forEach(([e, r], i) => {
    if (r.height < 32 && !e.matches('[type=checkbox], [type=radio]')) bassi.push([nome(e), Math.round(r.width), Math.round(r.height), testo(e)]);
    for (const [f, q] of premibili.slice(i + 1)) if (!e.contains(f) && !f.contains(e)
      && Math.min(r.right, q.right) - Math.max(r.left, q.left) > 4 && Math.min(r.bottom, q.bottom) - Math.max(r.top, q.top) > 4)
      sovrapposti.push([nome(e), testo(e), nome(f), testo(f)]);
  });
  return {titolo: document.title, alta: document.documentElement.scrollHeight, larga: document.documentElement.scrollWidth, visibile: largo,
          fuori, tagliati, contrasto, piccoli, bassi, sovrapposti,
          rotte: [...document.images].filter(i => i.currentSrc && !(i.complete && i.naturalWidth)).map(i => i.currentSrc)};
}"""
# Le immagini che si caricano solo quando servono compaiono scorrendo: si scorre fino in fondo e si torna su.
SCORRI = """async () => {
  for (let y = 0; y < document.documentElement.scrollHeight; y += 600) { scrollTo(0, y); await new Promise(r => setTimeout(r, 40)); }
  scrollTo(0, 0);
  await Promise.race([Promise.all([...document.images].map(i => i.complete || new Promise(r => { i.onload = i.onerror = r; }))),
                      new Promise(r => setTimeout(r, 4000))]);
}"""


def scatta(nav, errori, ruolo: str, nome: str, indirizzo: str = "", *, stato: int = 200, page=None) -> None:
    """Apre la pagina (o usa quella gia' aperta), la fotografa intera e controlla i fatti misurabili."""
    page = page or nav.page
    larghezza, altezza = LARGHEZZE[nav.vista]
    page.set_viewport_size({"width": larghezza, "height": altezza})
    with errori.voce(f"{ruolo} · {nome} · {larghezza} px"), nav.controllo(indirizzo or nome, "aspetto della pagina",
                                                                           "non scorre di lato e non ha immagini rotte", ruolo):
        if indirizzo:
            risposta = page.goto(indirizzo)
            assert risposta.status == stato, f"{indirizzo}: risposta {risposta.status}"
        page.evaluate(SCORRI)
        base = USCITA / "aspetto" / str(larghezza) / f"{ruolo}-{nome}"
        base.parent.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=f"{base}.png", full_page=True, animations="disabled")
        misure = page.evaluate(MISURE)
        base.with_suffix(".json").write_text(json.dumps({"url": page.url, **misure}, ensure_ascii=False, indent=1), encoding="utf-8")
        assert not misure["rotte"], f"immagini rotte: {misure['rotte']}"
        assert misure["larga"] <= misure["visibile"], f"scorre di lato: {misure['larga']} > {misure['visibile']}, fuori: {misure['fuori'][:5]}"
