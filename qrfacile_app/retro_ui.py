"""Guide, configuration and download for the staging back-label pilot."""

from urllib.parse import urlencode

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from psycopg.rows import dict_row

from qrfacile_app.db import pg
from qrfacile_app.export_qr_ui import _require_export_access, _wine
from qrfacile_app.gs1 import gtin14
from qrfacile_app.gs1_print import render_asset
from qrfacile_app.gs1_ui import _access, _LotNotReady, _page, _print_lot
from qrfacile_app.guide_pages import NO_FORMATS, is_business
from qrfacile_app.retro_label import (
    HARDWARE_CHECKED, HARDWARE_UNTIL, PACKAGES, PRINTERS, RATES_FROM, RATES_UNTIL, STYLES,
    applicable_price, back_label,
)
from qrfacile_app.ui_shell import esc, page_public, top_actions

router = APIRouter()
FORMATS = "/app/wine-formats"
NO_EAN = ("Questo lotto non ha un codice a barre (EAN) e non si può aggiungere dopo. Chiedi alla cantina di creare "
          "un nuovo lotto con un formato che ha l’EAN, oppure di darti il permesso di creare lotti.")
OTHER_CODE = "Se serve un EAN-13, si sceglie quando si crea un nuovo lotto."
ASK_OTHER_CODE = ("Se serve un EAN-13, chiedi alla cantina di creare un nuovo lotto con un formato che ha l’EAN-13, "
                  "oppure di darti il permesso di creare lotti.")
SAMPLE_EAN = "9506000134352"
SAMPLE_URL = f"https://gs1.org/01/0{SAMPLE_EAN}/10/ESEMPIO"
SAMPLE = {"winery_name": "Cantina dimostrativa", "wine_name": "Vino di esempio",
          "lot": "ESEMPIO", "volume_ml": 750, "alcohol": 13}


FIC = "https://eur-lex.europa.eu/eli/reg/2011/1169"
SPIRITS = "https://eur-lex.europa.eu/eli/reg/2019/787"
BEVERAGES = {
    "vino": ("Vino", SAMPLE, "", ""),
    "liquori": (
        "Liquori e distillati",
        {"winery_name": "Distilleria dimostrativa", "wine_name": "Liquore di esempio",
         "lot": "DEMO-LIQ", "volume_ml": 500, "alcohol": 28},
        "Raccogli denominazione legale e categoria, quantità, titolo alcolometrico, operatore e allergeni pertinenti. "
        "Verifica le regole della categoria prima di usare nomi riservati o indicazioni geografiche.",
        SPIRITS,
    ),
    "birra": (
        "Birra",
        {"winery_name": "Birrificio dimostrativo", "wine_name": "Birra di esempio",
         "lot": "DEMO-BIR", "volume_ml": 330, "alcohol": 5},
        "Raccogli denominazione, quantità, titolo alcolometrico se applicabile, operatore e allergeni, "
        "come i cereali contenenti glutine quando presenti. Verifica le regole italiane della denominazione.",
        FIC,
    ),
    "analcoliche": (
        "Bevande analcoliche",
        {"winery_name": "Produttore dimostrativo", "wine_name": "Bibita di esempio",
         "lot": "DEMO-ANA", "volume_ml": 250, "alcohol": None},
        "Prepara denominazione, quantità, ingredienti, allergeni, dichiarazione nutrizionale e dati dell’operatore. "
        "Verifica le eventuali esenzioni e le regole specifiche del prodotto.",
        FIC,
    ),
}


def _beverage(key):
    if key not in BEVERAGES:
        raise HTTPException(422, "Categoria non disponibile")
    return BEVERAGES[key]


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
        <p>Esplora in anteprima anche
        <a href="/guide/retroetichetta?bevanda=liquori">liquori e distillati</a>,
        <a href="/guide/retroetichetta?bevanda=birra">birra</a> e
        <a href="/guide/retroetichetta?bevanda=analcoliche">bevande analcoliche</a>.</p>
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


def _formats_button(request, winery_id, style="btn btn-primary"):
    """Il pulsante per i formati della cantina, oppure niente: decide la stessa regola della pagina dei formati."""
    try:
        _access(request, winery_id)
    except HTTPException as refused:
        if refused.status_code != 403:
            raise
        return ""
    return f'<a class="{style}" href="{FORMATS}?winery_id={int(winery_id)}">Apri Formati ed EAN</a>'


class _WrongCode(HTTPException):
    """Il codice a barre salvato non è valido: non si disegna nulla e si dice come farlo correggere."""

    def __init__(self, user, gtin):
        detail = (f"Il codice a barre salvato per questo lotto ({gtin}) non è valido: c’è almeno una cifra sbagliata. "
                  "Confrontalo con quello ricevuto da GS1. Un codice già salvato non si cambia da qui: "
                  "scrivi all’Assistenza indicando il lotto e il codice giusto.")
        if str(user.get("role") or "").lower() == "studio":
            detail += " Avvisa anche la cantina."
        super().__init__(409, detail)
        self.user, self.href, self.label = user, "/support", "Scrivi all’assistenza"


def _ready_lot(request, wine_id):
    """Come _print_lot; se il codice salvato è sbagliato lo dice, invece di fermarsi con un errore."""
    try:
        return _print_lot(request, wine_id)
    except ValueError:
        user = _require_export_access(request, wine_id)
        with pg() as conn, conn.cursor(row_factory=dict_row) as cur:
            cur.execute("SELECT gtin FROM wine_gs1_lots WHERE wine_id=%s", (wine_id,))
            gtin = (cur.fetchone() or {}).get("gtin") or ""
        try:
            gtin14(gtin)
        except ValueError as wrong:
            raise _WrongCode(user, gtin) from wrong
        raise


def _not_ready(request, wine_id, missing):
    """Al lotto manca l'EAN o la pubblicazione, o il codice è sbagliato: che cosa fare, oppure a chi chiederlo."""
    text = missing.detail
    button = f'<a class="btn btn-primary" href="{missing.href}">{missing.label}</a>'
    if missing.href == FORMATS:
        with pg() as conn, conn.cursor(row_factory=dict_row) as cur:
            winery_id = _wine(cur, wine_id)["winery_id"]
        button = _formats_button(request, winery_id)
        if not button:
            text = NO_EAN
    return _page("Retroetichetta", f"""
      <section class="card">
        <h1>Retroetichetta</h1>
        <p>{esc(text)}</p>
        <div class="row">
          {button}
          <a class="btn" href="/app/wine/{wine_id}">Torna al lotto</a>
        </div>
      </section>
    """, missing.user, status=409)


def _configurator(request, style, package, wine_id=None, beverage="vino"):
    template = _style(style)
    title, price, description = _quote(package)
    beverage_field = ""
    checks = ""
    bottle = beverage == "vino"
    guidance = ("Per il vino fermo in Italia completa la verifica di denominazione, provenienza, imbottigliatore, "
                "allergeni, diciture e requisiti grafici. Verifica la grafica su carta e le richieste di ciascun distributore.")
    if wine_id is None:
        root = "/guide/retroetichetta"
        name, _, checklist, source = _beverage(beverage)
        beverage_field = f'<label for="retro-beverage">Tipo di prodotto</label><select id="retro-beverage" name="bevanda">{_options(((key, data[0]) for key, data in BEVERAGES.items()), beverage)}</select>'
        note = 'I dati mostrati sono dimostrativi. Apri un lotto della tua cantina per scaricare la tua bozza.'
        download = '<a class="btn" href="/app/wine-formats">Gestisci i tuoi formati ed EAN</a>'
        if bottle and is_business(request):
            download = NO_FORMATS
        if not bottle:
            note = f'{esc(name)} · Anteprima con dati dimostrativi'
            guidance = esc(checklist)
            checks = f'<p><a href="{source}">Consulta il regolamento europeo</a></p>'
            download = f'<a class="btn" href="/support?{urlencode({"subject": f"Retroetichetta - {name}"})}">Chiedi informazioni per il tuo prodotto</a>'
        user = None
    else:
        user, wine, _, ean = _ready_lot(request, wine_id)
        root = f"/app/wine/{wine_id}/retro"
        note = f'Lotto {esc(wine["lot"])} · ' + (f'EAN-13 {esc(ean)}' if ean else 'il codice di questo formato non è un EAN-13: nella bozza c’è solo il QR')
        download = f'<a class="btn btn-primary" href="{root}/bozza.pdf?stile={style}">Scarica bozza PDF</a>'
        checks = f'<p><a href="/app/wine/{wine_id}/compliance-report">Apri il report del lotto</a></p>'
        if not ean:
            button = _formats_button(request, wine["winery_id"], "btn")
            checks += f'<p>{OTHER_CODE}</p><p>{button}</p>' if button else f'<p>{ASK_OTHER_CODE}</p>'
    asset_url = f"{root}/anteprima.svg?{urlencode({'stile': style, 'bevanda': beverage})}"
    bottle_preview = f"""
      <figure class="retro-mockup">
        <div class="retro-scene">
          <img src="/static/retro-bottiglia.webp" alt="Bottiglia vista da dietro in studio">
          <img class="retro-overlay" src="{esc(asset_url)}" alt="">
        </div>
        <figcaption>Bottiglia in studio · {esc(template.name)}</figcaption>
      </figure>""" if bottle else ""
    form = f"""
      <link rel="stylesheet" href="/static/retro-label.css">
      <div class="retro-layout">
        <div class="retro-controls">
          <h1>Prepara la retroetichetta</h1>
          <p>{note}</p>
          <form method="get" action="{root}" class="retro-form">
            {beverage_field}
            <label for="retro-style">Modello grafico</label>
            <select id="retro-style" name="stile">
              {_options(((key, value.name) for key, value in STYLES.items()), style)}
            </select>
            <label for="retro-package">Dove la userai</label>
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
          <h2>Verifica prima di stampare</h2>
          <p>{guidance}</p>
          {checks}
          {download}
          <p><a href="/guide#retroetichetta">Guida retroetichetta</a> ·
          <a href="/guide#stampanti-cantina">Confronta le stampanti Snapweb</a></p>
        </div>
        <div class="retro-visuals">
          {bottle_preview}
          <figure class="retro-flat{" retro-flat-demo" if not bottle else ""}">
            <img src="{esc(asset_url)}" alt="Bozza della retroetichetta, modello {esc(template.name)}">
            <figcaption>Bozza in piano · 75 × 95 mm</figcaption>
          </figure>
        </div>
      </div>"""
    if user is not None:
        return _page("Retroetichetta", form, user)
    return HTMLResponse(page_public(title="QRFacile · Prova la retroetichetta", subtitle="Retroetichetta",
                                    body_html=form, actions_html=top_actions(("/guide", "Torna alle guide"))))


@router.get("/guide/retroetichetta")
def guide_preview(request: Request, stile: str = "avorio", percorso: str = "base", bevanda: str = "vino"):
    return _configurator(request, stile, percorso, beverage=bevanda)


@router.get("/app/wine/{wine_id}/retro")
def lot_preview(request: Request, wine_id: int, stile: str = "avorio", percorso: str = "base"):
    try:
        return _configurator(request, stile, percorso, wine_id)
    except (_LotNotReady, _WrongCode) as missing:
        return _not_ready(request, wine_id, missing)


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
def guide_artwork(stile: str = "avorio", bevanda: str = "vino"):
    _, sample, _, _ = _beverage(bevanda)
    url = SAMPLE_URL.rsplit("/", 1)[0] + "/" + sample["lot"]
    return _asset(sample, url, SAMPLE_EAN, stile, "svg")


@router.get("/app/wine/{wine_id}/retro/anteprima.svg")
def lot_artwork(request: Request, wine_id: int, stile: str = "avorio"):
    _, wine, url, ean = _ready_lot(request, wine_id)
    return _asset(wine, url, ean, stile, "svg")


@router.get("/app/wine/{wine_id}/retro/bozza.pdf")
def lot_pdf(request: Request, wine_id: int, stile: str = "avorio"):
    _, wine, url, ean = _ready_lot(request, wine_id)
    return _asset(wine, url, ean, stile, "pdf")
