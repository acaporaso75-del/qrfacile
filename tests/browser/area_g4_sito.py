"""Aiuti delle prove g4 del sito: muoversi con la sola tastiera, come chi non usa il mouse."""
from __future__ import annotations

from playwright.sync_api import expect

NOME_A_FUOCO = """() => { const e = document.activeElement;
  return (e.getAttribute('aria-label') || e.innerText || '').replace(/\\s+/g, ' ').trim() || (e.querySelector('img') || {alt: ''}).alt; }"""
FUOCO_VISIBILE = """e => { const s = getComputedStyle(e);
  return e.matches(':focus-visible') && s.outlineStyle !== 'none' && parseFloat(s.outlineWidth) > 0; }"""


def fermate(page, quante):
    """Nomi dei primi elementi raggiunti con Tab dall'inizio della pagina."""
    trovate = []
    for _ in range(quante):
        page.keyboard.press("Tab")
        trovate.append(page.evaluate(NOME_A_FUOCO))
    return trovate


def con_tab(page, elemento, massimo=60):
    """Raggiunge l'elemento premendo solo Tab: deve vedersi sullo schermo e avere il contorno del fuoco."""
    expect(elemento).to_have_count(1)
    for _ in range(massimo):
        page.keyboard.press("Tab")
        if elemento.evaluate("e => e === document.activeElement"):
            break
    else:
        raise AssertionError(f"non raggiunto con {massimo} Tab")
    expect(elemento).to_be_in_viewport()
    assert elemento.evaluate(FUOCO_VISIBILE), "il fuoco della tastiera non si vede"
