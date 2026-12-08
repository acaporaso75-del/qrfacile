"""Guide, configuration and download for the staging back-label pilot."""

from urllib.parse import urlencode

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, Response

from qrfacile_app.gs1_print import render_asset
from qrfacile_app.gs1_ui import _page, _print_lot
from qrfacile_app.retro_label import (
    HARDWARE_CHECKED, HARDWARE_UNTIL, PACKAGES, PRINTERS, RATES_FROM, RATES_UNTIL, STYLES,
    applicable_price, back_label,
)
from qrfacile_app.ui_shell import esc, page_public, top_actions

router = APIRouter()
SAMPLE_EAN = "9506000134352"
SAMPLE_URL = f"https://gs1.org/01/0{SAMPLE_EAN}/10/ESEMPIO"
SAMPLE = {"winery_name": "Cantina dimostrativa", "wine_name": "Vino di esempio",
          "lot": "ESEMPIO", "volume_ml": 750, "alcohol": 13}


def _style(key):
    if key not in STYLES:
        raise HTTPException(422, "Modello non disponibile")
    return STYLES[key]


def _quote(package):
    if package not in PACKAGES:
        raise HTTPException(422, "Percorso non disponibile")
    title, low, high, description = PACKAGES[package]
    price = f"€ {low}–{high}" if applicable_price(RATES_FROM, RATES_UNTIL) else "Su preventivo"
    return title, price, description


def _options(options, current):
    return "".join(
        f'<option value="{key}" {"selected" if key == current else ""}>{esc(label)}</option>'
        for key, label in options
    )


def _quote_cards():
    return "".join(
        f'<article class="retro-tile"><h3>{esc(title)}</h3><p class="retro-price">{esc(price)}</p><p>{esc(detail)}</p></article>'
        for title, price, detail in (_quote(key) for key in PACKAGES)
    )


def _hardware():
    show_price = applicable_price(HARDWARE_CHECKED, HARDWARE_UNTIL)
    cards = []
    for printer in PRINTERS:
        price = f'€ {printer.observed_price} IVA inclusa' if show_price else 'Prezzo sul sito Snapweb'
        cards.append(f"""
          <article class="retro-tile">
            <h3>{esc(printer.name)}</h3><p>{esc(printer.resolution)} · {esc(printer.method)}</p>
            <p>{esc(printer.use)}</p><p class="retro-price">{esc(price)}</p>
            <a href="{esc(printer.url)}" rel="noopener noreferrer">Apri {esc(printer.name.split(' · ')[0])} su Snapweb</a>
          </article>""")
    stamp = f" Prezzi rilevati l’{HARDWARE_CHECKED:%d/%m/%Y}." if show_price else ""
    return f"""
      <section id="stampanti-cantina" class="retro-section" aria-labelledby="stampanti-title">
        <h2 id="stampanti-title">Scegli una stampante su Snapweb</h2>
        <p>Confronta risoluzione e tecnologia. Prezzo e disponibilità correnti sono sulla scheda prodotto.
        {stamp}</p>
        <div class="retro-grid">{''.join(cards)}</div>
        <p>Modelli candidati, da provare con driver, rotolo, materiale e lettore della cantina.
        Per la retro completa usa il PDF a dimensione reale. Per i soli codici, QRFacile esporta
        anche ZPL a 203 e 300 dpi dal flusso «Stampa in cantina».</p>
      </section>"""


def render_guide_section():
    return f"""
      <link rel="stylesheet" href="/static/retro-label.css">
      <section id="retroetichetta" class="guideCard retro-section" aria-labelledby="retro-guide-title" style="margin-top:18px">
        <h2 id="retro-guide-title">Prepara la retroetichetta in cantina</h2>
        <ol>
          <li><a href="#ean-cantina">Salva o importa il tuo EAN</a>. Una volta abbinato al formato, si riusa nei lotti.</li>
          <li>Apri il lotto pubblicato, scegli <strong>Stampa in cantina → Prepara la retroetichetta</strong>
          e confronta i modelli sulla bottiglia.</li>
          <li>Scarica la bozza da 75 × 95 mm. Per una prova da PC, scegli «Dimensioni effettive»
          nel driver e controlla su un rotolo che entrambi i codici si leggano e che il QR apra il lotto giusto.</li>
          <li>Prima della vendita verifica le diciture per categoria e mercato. Per la GDO chiedi
          le specifiche del distributore e verifica i simboli stampati con il suo lettore.
          <a href="https://gs1it.org/servizi/verifica-certificazione-codici-a-barre/">Verifica GS1 Italy dei codici stampati</a>.</li>
        </ol>
        <a class="btn btn-primary" href="/guide/retroetichetta">Prova i modelli con un lotto di esempio</a>
        <h3>Quanto può costare</h3>
        <div class="retro-grid">{_quote_cards()}</div>
        {_price_note()}
        <a class="btn" href="/support?subject=Preventivo%20retroetichetta">Richiedi un preventivo</a>
        {_hardware()}
      </section>"""


def _price_note():
    return f"""
      <p>Stime orientative del servizio, IVA esclusa. Stampa, materiali e verifiche esterne si quotano a parte.
      Fasce di guida datate {RATES_FROM:%d/%m/%Y} e visibili fino al {RATES_UNTIL:%d/%m/%Y}.</p>"""


def _configurator(request, style, package, wine_id=None):
    template = _style(style)
    title, price, description = _quote(package)
    checks = ''
    if wine_id is None:
        root = "/guide/retroetichetta"
        note = 'I dati mostrati sono dimostrativi. Apri un lotto della tua cantina per scaricare la tua bozza.'
        download = '<a class="btn" href="/app/wine-formats">Gestisci i tuoi formati ed EAN</a>'
        user = None
    else:
        user, wine, _, ean = _print_lot(request, wine_id)
        root = f"/app/wine/{wine_id}/retro"
        note = f'Lotto {esc(wine["lot"])} · ' + (f'EAN-13 {esc(ean)}' if ean else 'EAN-13 non disponibile per questo GTIN')
        download = f'<a class="btn btn-primary" href="{root}/bozza.pdf?stile={style}">Scarica bozza PDF</a>'
        checks = f'<p><a href="/app/wine/{wine_id}/compliance-report">Apri il report del lotto</a></p>'
    form = f"""
      <link rel="stylesheet" href="/static/retro-label.css">
      <div class="retro-layout">
        <div class="retro-controls">
          <h1>Prepara la retroetichetta</h1>
          <p>{note}</p>
          <form method="get" action="{root}" class="retro-form">
            <label for="retro-style">1. Modello grafico</label>
            <select id="retro-style" name="stile">
              {_options(((key, value.name) for key, value in STYLES.items()), style)}
            </select>
            <label for="retro-package">2. Dove la userai</label>
            <select id="retro-package" name="percorso">
              {_options(((key, value[0]) for key, value in PACKAGES.items()), package)}
            </select>
            <button type="submit" class="btn">Aggiorna anteprima e stima</button>
          </form>
          <section class="retro-tile" aria-labelledby="retro-estimate">
            <h2 id="retro-estimate">{esc(title)}</h2>
            <p class="retro-price">{esc(price)}</p><p>{esc(description)}</p>
            {_price_note()}
            <a href="/support?{urlencode({'subject': f'Preventivo retroetichetta - {title}'})}">Chiedi il preventivo</a>
          </section>
          <h2>3. Verifica prima di stampare</h2>
          <p>La bozza riprende i dati disponibili del lotto. Per il vino fermo in Italia completa la verifica di
          denominazione, provenienza, imbottigliatore, allergeni, diciture e requisiti grafici.
          Verifica la grafica su carta e le richieste di ciascun distributore.</p>
          {checks}
          {download}
          <p><a href="/guide#retroetichetta">Guida retroetichetta</a> ·
          <a href="/guide#stampanti-cantina">Confronta le stampanti Snapweb</a></p>
        </div>
        <div class="retro-visuals">
          <figure class="retro-mockup">
            <div class="retro-scene">
              <img src="/static/retro-bottiglia.webp" alt="Bottiglia vista da dietro in studio">
              <img class="retro-overlay" src="{root}/anteprima.svg?stile={style}" alt="">
            </div>
            <figcaption>Bottiglia in studio · {esc(template.name)}</figcaption>
          </figure>
          <figure class="retro-flat">
            <img src="{root}/anteprima.svg?stile={style}" alt="Bozza della retroetichetta, modello {esc(template.name)}">
            <figcaption>Bozza in piano · 75 × 95 mm</figcaption>
          </figure>
        </div>
      </div>"""
    if user is not None:
        return _page("Retroetichetta", form, user)
    return HTMLResponse(page_public(title="QRFacile · Prova la retroetichetta", subtitle="Retroetichetta",
                                    body_html=form, actions_html=top_actions(("/guide", "Torna alle guide"))))


@router.get("/guide/retroetichetta")
def guide_preview(request: Request, stile: str = "avorio", percorso: str = "base"):
    return _configurator(request, stile, percorso)


@router.get("/app/wine/{wine_id}/retro")
def lot_preview(request: Request, wine_id: int, stile: str = "avorio", percorso: str = "base"):
    return _configurator(request, stile, percorso, wine_id)


def _asset(wine, url, ean, style, fmt):
    try:
        raw, mime = render_asset(back_label(wine, url, ean, _style(style)), fmt, 1, 203)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    headers = {"Cache-Control": "no-store"}
    if fmt == "pdf":
        headers["Content-Disposition"] = 'attachment; filename="retroetichetta-bozza.pdf"'
    return Response(raw, media_type=mime, headers=headers)


@router.get("/guide/retroetichetta/anteprima.svg")
def guide_artwork(stile: str = "avorio"):
    return _asset(SAMPLE, SAMPLE_URL, SAMPLE_EAN, stile, "svg")


@router.get("/app/wine/{wine_id}/retro/anteprima.svg")
def lot_artwork(request: Request, wine_id: int, stile: str = "avorio"):
    _, wine, url, ean = _print_lot(request, wine_id)
    return _asset(wine, url, ean, stile, "svg")


@router.get("/app/wine/{wine_id}/retro/bozza.pdf")
def lot_pdf(request: Request, wine_id: int, stile: str = "avorio"):
    _, wine, url, ean = _print_lot(request, wine_id)
    return _asset(wine, url, ean, stile, "pdf")
