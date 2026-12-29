"""Verifica indipendente: il riquadro «Stato dei dati obbligatori» tiene il suo posto, non mostra il testo usato per misurare."""
from __future__ import annotations

import json

import pytest
from aiuti_etichette import prepara  # noqa: F401 - prepara e' una fixture
from ambiente import USCITA
from area_g7_ruoli_b_comuni import al_lavoro  # noqa: F401 - al_lavoro e' una fixture
from playwright.sync_api import expect

pytestmark = pytest.mark.area("g11_verifica_ci")
LARGHEZZE = (320, 344, 360, 375, 390, 412, 430, 480, 540, 600, 700, 768, 844, 932, 1024, 1051, 1100, 1280, 1366, 1600)
MISURA = "Mancano 10 dati obbligatori"
# Rifa' partire lo script vero della pagina con una risposta scelta e misura il riquadro prima e dopo.
RIPETI = """async ({casi, regola}) => {
  const codice = [...document.scripts].map(s => s.textContent).find(t => t.includes("box.id='qrf-score-widget'"));
  const veraFetch = window.fetch, esiti = [];
  if (regola) { const s = document.createElement('style'); s.textContent = regola; document.head.append(s); }
  for (const caso of casi) {
    document.getElementById('qrf-score-widget').remove();
    let rispondi;
    const attesa = new Promise(fatto => { rispondi = fatto; });
    window.fetch = () => attesa.then(() => {
      if (caso.errore === 'rete') throw new TypeError('rete');
      return {ok: caso.errore !== 'http', status: 500, json: async () => caso};
    });
    const s = document.createElement('script'); s.textContent = codice; document.body.append(s); s.remove();
    const box = document.getElementById('qrf-score-widget'), alto = () => box.getBoundingClientRect().height;
    const prima = alto(), testoPrima = box.innerText;
    rispondi();
    await new Promise(fatto => setTimeout(fatto, 0));
    await new Promise(fatto => setTimeout(fatto, 0));
    const dopo = alto(), minima = box.style.minHeight;
    box.style.minHeight = '';
    const naturale = alto();
    box.style.minHeight = minima;
    esiti.push({caso, prima, dopo, naturale, testoPrima, testo: box.innerText});
  }
  window.fetch = veraFetch;
  return esiti;
}"""
CASI = [{"mandatory_missing": ["x"] * m, "suggestions": s, "can_publish": p} for m in (0, 1, 4, 5) for s in (0, 1, 3, 12) for p in (True, False)]
CASI += [{"errore": "rete"}, {"errore": "http"}, {"mandatory_missing": None}]


def annota(nome, dati):
    (USCITA / f"g11-verifica-{nome}.json").write_text(json.dumps(dati, ensure_ascii=False, indent=1), encoding="utf-8")


def apri(nav, al_lavoro, ruolo="cantina", stato="bozza"):  # noqa: F811
    dati = al_lavoro(ruolo, stato)
    nav.page.goto(f"/app/wine/{dati['w']}/compliance")
    expect(nav.page.locator(".qrfScoreBig")).to_be_visible()
    return dati["w"]


@pytest.mark.parametrize("testo", ("normale", "grande"))
@pytest.mark.parametrize("vista", ("telefono-390",))
def prova_g11_altezza_a_ogni_larghezza(nav, al_lavoro, testo):  # noqa: F811
    page = nav.page
    apri(nav, al_lavoro)
    # Testo al 150 per cento gia' scelto prima di aprire la pagina.
    regola = ".qrfScoreTitle{font-size:18px!important}.qrfScoreBig{font-size:30px!important}.qrfScoreHint{font-size:21px!important}" \
             ".qrfScoreState{font-size:19.5px!important}.qrfScoreLink{font-size:24px!important}" if testo == "grande" else ""
    righe, cresce = [], []
    for larga in LARGHEZZE:
        page.set_viewport_size({"width": larga, "height": 844})
        for e in page.evaluate(RIPETI, {"casi": CASI, "regola": regola}):
            caso = e["caso"]
            nome = caso.get("errore") or ("senza elenco" if caso["mandatory_missing"] is None else
                                          f"mancano {len(caso['mandatory_missing'])}, suggerimenti {caso['suggestions']}, pubblica {caso['can_publish']}")
            assert "Controllo in corso…" in e["testoPrima"] and MISURA not in e["testoPrima"] + e["testo"]
            if "mancano" not in nome:
                assert "Controllo non disponibile" in e["testo"]
            righe.append([larga, nome, *(round(e[k], 1) for k in ("prima", "dopo", "naturale"))])
            if e["dopo"] - e["prima"] >= 1:
                cresce.append(righe[-1])
        regola = ""
    annota(f"altezze-{testo}", righe)
    bianco = [r[3] - r[4] for r in righe]
    print("bianco massimo", max(bianco), "crescite", len(cresce), "su", len(righe))
    assert not cresce, f"{len(cresce)} casi su {len(righe)}: larghezza, caso, prima, dopo, naturale {cresce[:12]}"


@pytest.mark.parametrize("da,a", ((390, 844), (844, 390)))
@pytest.mark.parametrize("quando", ("prima della risposta", "dopo la risposta"))
@pytest.mark.parametrize("vista", ("telefono-390",))
def prova_g11_telefono_ruotato(nav, al_lavoro, da, a, quando):  # noqa: F811
    page, ferme = nav.page, []
    altezze = {390: 844, 844: 390}
    w = apri(nav, al_lavoro)
    page.set_viewport_size({"width": da, "height": altezze[da]})
    page.route(f"**/api/wines/{w}/compliance-report", ferme.append)
    page.reload()
    riquadro = page.locator("#qrf-score-widget")
    expect(riquadro).to_contain_text("Controllo in corso…")
    alto = "e => e.getBoundingClientRect().height"
    if quando.startswith("dopo"):
        ferme[0].continue_()
        expect(riquadro).to_contain_text("Mancano 4 dati obbligatori")
    page.set_viewport_size({"width": a, "height": altezze[a]})
    prima = riquadro.evaluate(alto)
    if quando.startswith("prima"):
        ferme[0].continue_()
        expect(riquadro).to_contain_text("Mancano 4 dati obbligatori")
    dopo = riquadro.evaluate(alto)
    naturale = riquadro.evaluate("e => { const m = e.style.minHeight; e.style.minHeight = ''; const h = e.getBoundingClientRect().height; e.style.minHeight = m; return h; }")
    annota(f"rotazione-{da}-{a}-{quando[:5]}", {"prima": prima, "dopo": dopo, "naturale": naturale})
    assert dopo >= naturale - 0.5, "testo tagliato"
    # Crescita e spazio bianco dopo la rotazione sono solo annotati: durano fino alla prossima apertura della pagina.


def prova_g11_testo_di_misura_mai_visto_ne_letto(nav, al_lavoro):  # noqa: F811
    page = nav.page
    w = apri(nav, al_lavoro)
    page.add_init_script("""window.visti = []; window.violazioni = [];
      document.addEventListener('securitypolicyviolation', e => violazioni.push(e.violatedDirective));
      new MutationObserver(() => { const b = document.getElementById('qrf-score-widget'); if (b) visti.push('albero: ' + b.innerText); })
        .observe(document, {childList: true, subtree: true, characterData: true});
      (function giro() { const b = document.getElementById('qrf-score-widget'); if (b) visti.push('schermo: ' + b.innerText); requestAnimationFrame(giro); })();""")
    ferme = []
    page.route(f"**/api/wines/{w}/compliance-report", ferme.append)
    risposta = page.goto(f"/app/wine/{w}/compliance")
    assert "script-src 'self' 'unsafe-inline'" in risposta.headers["content-security-policy"]
    # L'albero che i lettori di schermo ricevono, appena finito lo script e con la risposta ancora ferma.
    expect(page.locator("#qrf-score-widget")).to_contain_text("Controllo in corso…")
    nodi = page.context.new_cdp_session(page).send("Accessibility.getFullAXTree")["nodes"]
    letti = [str((n.get("name") or {}).get("value", "")) for n in nodi]
    assert "Controllo in corso…" in letti and not [t for t in letti if MISURA in t]
    ferme[0].continue_()
    expect(page.locator(".qrfScoreBig")).to_have_text("Mancano 4 dati obbligatori")
    page.wait_for_timeout(500)
    visti = page.evaluate("visti")
    assert any(v.startswith("schermo") for v in visti) and any(v.startswith("albero") for v in visti)
    assert any("Mancano 4 dati" in v for v in visti)
    assert not [v for v in visti if MISURA in v]
    assert page.evaluate("violazioni") == [] and page.evaluate("document.fonts.size") == 0
    annota(f"visti-{nav.vista}", visti)


@pytest.mark.parametrize("ruolo", ("cantina", "studio"))
def prova_g11_dati_completi_con_un_suggerimento(nav, db, al_lavoro, ruolo):  # noqa: F811
    """Dati veri: tutto compilato, ma kJ e kcal non tornano. Il server dà un suggerimento e niente deve spostarsi."""
    page, ferme = nav.page, []
    w = al_lavoro(ruolo, "completo")["w"]
    db.execute("UPDATE wine_nutrition SET energy_kcal=200 WHERE wine_id=%s", (w,))
    page.route(f"**/api/wines/{w}/compliance-report", ferme.append)
    page.goto(f"/app/wine/{w}/compliance")
    riquadro, pulsante = page.locator("#qrf-score-widget"), page.get_by_role("button", name="Rimuovi Uva")
    expect(riquadro).to_contain_text("Controllo in corso…")
    posto = "e => [e.getBoundingClientRect().height, e.getBoundingClientRect().top + scrollY]"
    prima = [riquadro.evaluate(posto)[0], pulsante.evaluate(posto)[1]]
    ferme[0].continue_()
    expect(riquadro.locator(".qrfScoreBig")).to_have_text("✓ Tutti i dati obbligatori sono presenti")
    expect(riquadro.locator(".qrfScoreHint")).to_have_text("1 suggerimento facoltativo da controllare")
    dopo = [riquadro.evaluate(posto)[0], pulsante.evaluate(posto)[1]]
    annota(f"suggerimento-{ruolo}-{nav.vista}", {"prima": prima, "dopo": dopo})
    assert abs(dopo[0] - prima[0]) < 1 and abs(dopo[1] - prima[1]) < 1, f"riquadro e pulsante: prima {prima}, dopo {dopo}"


@pytest.mark.parametrize("stato", ("bozza", "completo"))
@pytest.mark.parametrize("ruolo", ("cantina", "studio", "collaboratore", "admin"))
def prova_g11_niente_si_sposta_per_nessun_ruolo(nav, al_lavoro, ruolo, stato):  # noqa: F811
    """Dal primo disegno alla risposta, nessun pulsante, campo o collegamento della pagina cambia posto."""
    page, ferme = nav.page, []
    posti = """() => [...document.querySelectorAll('main button, main a, main input:not([type=hidden]), main summary, main select, main textarea')]
      .filter(e => e.getClientRects().length && !e.closest('#qrf-score-widget'))
      .map(e => [e.getAttribute('aria-label') || e.innerText || e.name || '', Math.round(e.getBoundingClientRect().top + scrollY)])"""
    w = apri(nav, al_lavoro, ruolo, stato)
    page.route(f"**/api/wines/{w}/compliance-report", ferme.append)
    page.reload()
    riquadro = page.locator("#qrf-score-widget")
    expect(riquadro).to_contain_text("Controllo in corso…")
    prima = page.evaluate(posti)
    with page.expect_response(f"**/api/wines/{w}/compliance-report") as attesa:
        ferme[0].continue_()
    rapporto = attesa.value.json()
    grande = page.locator(".qrfScoreBig")
    mancano, pubblica = len(rapporto["mandatory_missing"]), rapporto["can_publish"]
    assert (mancano > 0) == (stato == "bozza") and (ruolo == "admin" or pubblica == (ruolo == "cantina")), (ruolo, mancano, pubblica)
    expect(grande).to_have_text(f"Mancano {mancano} dati obbligatori" if mancano > 1 else
                                "Manca 1 dato obbligatorio" if mancano else "✓ Tutti i dati obbligatori sono presenti")
    dopo = page.evaluate(posti)
    coda = {(True, True): "completali per pubblicare.", (True, False): "la cantina può pubblicare solo quando sono completi.",
            (False, True): "puoi pubblicare.", (False, False): "la pubblicazione spetta alla cantina."}[mancano > 0, pubblica]
    expect(riquadro.locator(".qrfScoreState")).to_have_text(
        ("Sono presenti errori bloccanti: " if mancano else "Nessun errore bloccante rilevato: ") + coda
        + " Revisione umana obbligatoria: la verifica finale resta alla cantina.")
    expect(riquadro.locator(".qrfScoreHint")).to_have_count(1 if rapporto["suggestions"] else 0)
    spostati = [[p, d] for p, d in zip(prima, dopo) if p != d]
    annota(f"posti-{ruolo}-{stato}-{nav.vista}", [mancano, rapporto["suggestions"], pubblica, spostati])
    assert len(prima) > 5 and len(prima) == len(dopo)
    assert not spostati, spostati
