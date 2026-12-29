"""Aiuto delle prove sui pulsanti spenti: che cosa vede il browser e che cosa risponde il server alla stessa richiesta."""
from __future__ import annotations

from urllib.parse import parse_qsl, urlsplit

from ambiente import dominio, mascherata, percorso
from playwright.sync_api import expect

# Gli stessi dati che la spia dei clic annota per un pulsante premuto (ambiente.py), letti dal pulsante spento.
PULSANTE = """e => {
  const posizione = [];
  for (let n = e; n && n !== document.body && n !== document.documentElement; n = n.parentElement)
    posizione.unshift({tag: n.localName, id: n.getAttribute('id') || '', classi: [...n.classList]});
  return {testo: (e.getAttribute('aria-label') || e.innerText || '').replace(/\\s+/g, ' ').trim(), disabilitato: e.matches(':disabled'),
          metodo: (e.form.getAttribute('method') || 'get').toUpperCase(), pagina: document.URL, posizione,
          url: new URL(e.form.getAttribute('action') || document.URL, document.baseURI).href};
}"""
# Il modulo del pulsante, con tutti i suoi campi, spedito come se il pulsante fosse acceso.
SPEDISCI = """async e => {
  const r = await fetch(e.form.getAttribute('action'), {method: 'POST', body: new URLSearchParams(new FormData(e.form)),
                                                       redirect: 'manual', headers: {Accept: 'text/html'}});
  return [r.status, await r.text()];
}"""


def guarda_spento(riga: dict, pulsante) -> None:
    """Annota nel risultato il pulsante visto spento; premuto lo stesso, non deve partire nulla."""
    expect(pulsante).to_be_visible()
    expect(pulsante).to_be_disabled()
    visto = pulsante.evaluate(PULSANTE)
    assert visto["disabilitato"] is True
    url = urlsplit(visto["url"])
    riga["spento"] = {"pulsante": visto["testo"], "disabilitato": True, "pagina": percorso(visto["pagina"]), "posizione": visto["posizione"],
                      "destinazione": f"{visto['metodo']} {percorso(visto['url'])}", "schema": url.scheme, "dominio": dominio(visto["url"]),
                      "sito": dominio(visto["pagina"]), "query": mascherata(parse_qsl(url.query, keep_blank_values=True)), "ancora": url.fragment}


def spedisci_lo_stesso(pulsante) -> tuple[int, str]:
    return tuple(pulsante.evaluate(SPEDISCI))
