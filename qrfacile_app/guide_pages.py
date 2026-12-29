import re

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse

from qrfacile_app.auth_core import get_current_user
from qrfacile_app.auth_routes import public_page_response
from qrfacile_app.gs1 import enabled as gs1_enabled
from qrfacile_app.ui_shell import page_public

router = APIRouter()
# Shown to a business account in place of the button: that page is not open to it.
NO_FORMATS = "<p>I formati ed EAN si gestiscono da un account cantina o studio.</p>"


def is_business(request: Request) -> bool:
    try:
        return (get_current_user(request).get("role") or "").lower().strip() == "business"
    except HTTPException:  # a visitor
        return False


def _actions() -> str:
    return """
    <a class="btn" href="/">Home</a>
    <a class="btn" href="/pricing">Prezzi</a>
    <a class="btn" href="/support">Supporto</a>
    <a class="btn" href="/login">Accedi</a>
    <a class="btn btn-primary" href="/register-winery">Inizia gratis</a>
    """


GUIDE_STYLE = """
<style>
.guideWrap {
  max-width:1180px;
  margin:0 auto;
}

.guideHero {
  border:1px solid rgba(2,8,23,.08);
  border-radius:32px;
  overflow:hidden;
  box-shadow:0 28px 95px rgba(2,8,23,.10);
  background:
    radial-gradient(circle at 8% 12%, rgba(191,245,230,.62), transparent 34%),
    radial-gradient(circle at 92% 8%, rgba(207,232,255,.58), transparent 34%),
    linear-gradient(135deg,rgba(255,255,255,.98),rgba(248,252,250,.94));
  padding:38px;
}

.guideEyebrow {
  display:inline-flex;
  padding:7px 12px;
  border-radius:999px;
  background:rgba(20,184,166,.10);
  color:#0f766e;
  font-size:12px;
  font-weight:950;
  letter-spacing:.08em;
  text-transform:uppercase;
}

.guideTitle {
  margin-top:14px;
  font-size:clamp(34px,5vw,58px);
  line-height:1;
  font-weight:950;
  letter-spacing:-1.8px;
  color:#0f172a;
}

.guideSub {
  max-width:720px;
  margin-top:14px;
  color:#475569;
  font-size:16px;
  font-weight:720;
  line-height:1.55;
}

.guideActions {
  display:flex;
  gap:10px;
  flex-wrap:wrap;
  margin-top:22px;
}

.guideGrid {
  display:grid;
  grid-template-columns:repeat(3,minmax(0,1fr));
  gap:16px;
  margin-top:18px;
}

.guideCard {
  border:1px solid rgba(2,8,23,.08);
  border-radius:24px;
  background:rgba(255,255,255,.88);
  box-shadow:0 14px 45px rgba(2,8,23,.055);
  padding:22px;
}

.guideIcon {
  width:46px;
  height:46px;
  border-radius:18px;
  display:flex;
  align-items:center;
  justify-content:center;
  background:linear-gradient(135deg,rgba(191,245,230,.82),rgba(207,232,255,.78));
  border:1px solid rgba(2,8,23,.07);
  font-size:22px;
}

.guideCard h2 {
  margin:16px 0 8px;
  font-size:22px;
  font-weight:950;
  letter-spacing:-.25px;
  color:#0f172a;
}

.guideCard p,
.guideCard li {
  color:#475569;
  font-size:14px;
  font-weight:720;
  line-height:1.6;
}

.guideCard ul {
  margin:14px 0 0;
  padding-left:20px;
}

#ean-cantina p,
#ean-cantina li {
  font-weight:450;
  font-size:15px;
}

#ean-cantina ol { padding-left:1.45rem; }
#ean-cantina li + li { margin-top:.6rem; }
#ean-cantina a:not(.btn) {
  color:#115e59;
  text-decoration:underline;
  text-underline-offset:.16em;
}

.guideCardAction {
  margin-top:18px;
}

@media(max-width:900px) {
  .guideGrid {
    grid-template-columns:1fr;
  }
}

@media(max-width:560px) {
  .guideHero,
  .guideCard {
    padding:22px;
  }

  .guideActions .btn,
  .guideCardAction .btn {
    width:100%;
  }
}
</style>
"""


EAN_GUIDE = """
      <section id="ean-cantina" class="guideCard" aria-labelledby="ean-cantina-title" style="margin-top:18px">
        <h2 id="ean-cantina-title">Ottenere e importare gli EAN della cantina</h2>
        <p>Salva un GTIN per ciascun formato commerciale. Una bottiglia da 750 ml e un Magnum
        possono avere codici diversi. I lotti della stessa referenza riprendono l’EAN già salvato.</p>
        <ol>
          <li><strong>Hai già un EAN?</strong> Copia le cifre sotto il codice a barre della tua referenza.
          Se ti mancano i codici, <a href="https://gs1it.org/iscriviti/">richiedili a GS1 Italy</a>
          e assegnali ai prodotti della cantina in <a href="https://codifico.gs1it.org/">Codifico</a>.</li>
          <li><strong>Scarica i numeri.</strong> In Codifico apri <strong>Strumenti → Esporta</strong>
          e scegli di esportare le anagrafiche in formato Excel. Per QRFacile serve il foglio .xlsx
          con i numeri GTIN, la descrizione e il contenuto. Codifico permette anche di scaricare
          le immagini dei barcode finalizzati dalla <strong>Area di Download</strong>.</li>
          <li><strong>Importa in QRFacile.</strong> In <strong>Crea lotto → Gestisci formati ed EAN</strong>,
          carica l’Excel, premi <strong>Vedi anteprima</strong> e conferma. Se il nome non coincide
          con quello di QRFacile, usa il modello con i nomi già compilati. Incolla i GTIN come testo e indica la capacità.
          Puoi lasciare vuote le righe che completerai in seguito.</li>
          <li><strong>Riusa i dati.</strong> Quando crei un lotto, scegli il formato salvato.
          Capacità e GTIN tornano disponibili per il QR GS1, il codice a barre e i file di stampa.
          La stessa anagrafica alimenta <a href="#retroetichetta">la bozza della retroetichetta</a>.</li>
        </ol>
        <p><a href="https://gs1it.org/servizi/codifico/">Guida ufficiale Codifico</a> ·
        <a href="https://gs1it.org/servizi/verified-by-gs1/">Verifica un codice su GS1 Italy</a></p>
        <a class="btn btn-primary" href="/app/wine-formats">Apri Formati ed EAN</a>
      </section>
"""


@router.get("/guide", response_class=HTMLResponse)
def guide(request: Request):
    body = """
    <section class="guideWrap">
      <div class="guideHero">
        <div class="guideEyebrow">QRFACILE · Guide operative</div>
        <h1 class="guideTitle">Manuali operativi QRFACILE</h1>
        <div class="guideSub">
          Guide pratiche per cantine, studi grafici e stampa QR.
        </div>
        <div class="guideActions">
          <a class="btn btn-primary" href="/login">Accedi</a>
          <a class="btn" href="/register-winery">Inizia gratis</a>
          <a class="btn" href="/support">Supporto</a>
          {ean_link}
        </div>
      </div>

      <div class="guideGrid">
        <div class="guideCard">
          <div class="guideIcon">1</div>
          <h2>Manuale Cantina</h2>
          <p>
            Percorso operativo per creare e gestire le etichette digitali dei vini
            dall’account cantina fino alla pubblicazione del QR.
          </p>
          <ul>
            <li>Registrazione e accesso alla dashboard.</li>
            <li>Creazione lotto vino e dati principali.</li>
            <li>Compilazione dati obbligatori.</li>
            <li>Controllo dell’anteprima tecnica.</li>
            <li>Pubblicazione controllata.</li>
            <li>QR da scaricare per stampa e archivio.</li>
          </ul>
          <div class="guideCardAction">
            <a class="btn btn-primary" href="/static/manuali/manuale_cantina.pdf" target="_blank">Scarica PDF</a>
          </div>
        </div>

        <div class="guideCard">
          <div class="guideIcon">2</div>
          <h2>Manuale Studio Grafico</h2>
          <p>
            Guida per usare QRFACILE nel tuo studio, collaborare con le cantine
            e preparare materiali pronti per la produzione.
          </p>
          <ul>
            <li>Inviti alle cantine e collegamento cliente.</li>
            <li>Area di lavoro di ogni cantina e gestione operativa.</li>
            <li>Permessi di vista, modifica e creazione.</li>
            <li>Preparazione immagini ed etichette.</li>
            <li>File del QR pronti per la tipografia.</li>
            <li>Supporto al cliente durante il lavoro.</li>
          </ul>
          <div class="guideCardAction">
            <a class="btn btn-primary" href="/static/manuali/manuale_studio.pdf" target="_blank">Scarica PDF</a>
          </div>
        </div>

        <div class="guideCard">
          <div class="guideIcon">3</div>
          <h2>Guida QR e stampa</h2>
          <p>
            Indicazioni pratiche per usare correttamente i file QR generati da QRFACILE
            in tipografia e sui materiali stampati.
          </p>
          <ul>
            <li>Formati PNG, SVG, PDF e ZIP.</li>
            <li>Dimensione minima consigliata.</li>
            <li>Margine bianco libero intorno al QR.</li>
            <li>Contrasto e leggibilità in stampa.</li>
            <li>Test scansione prima della produzione.</li>
            <li>Uso corretto in tipografia.</li>
          </ul>
          <div class="guideCardAction">
            <a class="btn btn-primary" href="/static/manuali/manuale_qr_stampa.pdf" target="_blank">Scarica PDF</a>
          </div>
        </div>
      </div>

      """ + GUIDE_STYLE + """
    </section>
    """

    ean_link = '<a class="btn" href="#ean-cantina">Guida EAN e Codifico</a>' if gs1_enabled(request) else ""
    body = body.replace("{ean_link}", ean_link, 1)
    if ean_link:
        from qrfacile_app.retro_ui import render_guide_section

        ean_guide = re.sub(".*/app/wine-formats.*", NO_FORMATS, EAN_GUIDE) if is_business(request) else EAN_GUIDE
        body = body.replace(GUIDE_STYLE, ean_guide + render_guide_section() + GUIDE_STYLE, 1)

    return public_page_response(request, page_public(
        title="QRFACILE · Manuali operativi",
        subtitle="Guide",
        body_html=body,
        actions_html=_actions(),
    ))
