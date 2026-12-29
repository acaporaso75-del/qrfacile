"""Illustrated module gallery for the public home page."""
from html import escape
from qrfacile_app.start_examples import EXAMPLES

WINE = ("#763451", "#ffe4ea",
    '<path fill="white" d="M14 6h11v12q6 6 6 14v24H8V32q0-8 6-14Z"/>'
    '<path fill="#d88498" d="M8 32h23v15H8zM14 12h11V6H14Z"/>'
    '<path fill="white" d="M39 22h17q5 22-8 22T39 22Z"/>'
    '<path d="M48 44v12m-7 0h14M39 32h18"/>',
    "Falanghina del Sannio", (("Lotto", "L26"), ("Allergeni", "Solfiti")),
    "Inserisci i dati del vino, crea il lotto e controlla la scheda prima di stampare.")

MODULES = {
    "wine": ("Wine", "Dalla bottiglia alla scheda del vino", "Chi scansiona l’etichetta legge ingredienti, allergeni e valori nutrizionali.", "Apri QRFacile Wine", "/app/modules/wine/activate", "3 QR gratuiti · Poi crediti Wine"),
    "link": ("Link", "Il catalogo cambia, il QR resta", "Aggiorna il PDF della tua carta dei vini senza ristampare i segnatavolo.", "Crea un QR Link", "/register-business", "3 QR gratuiti · Poi crediti Link"),
    "marketing": ("Marketing", "Un buono per tornare in cantina", "Mostra un’offerta a chi scansiona la locandina e consulta le aperture della campagna.", "Apri Marketing", "/app/marketing", ""),
    "vcard": ("Biglietti", "Dal biglietto alla rubrica", "Il cliente salva il tuo contatto sul telefono. Se cambi numero, aggiorni la scheda.", "Apri Biglietti", "/app/business-cards", "Per aziende, professionisti, cantine e studi"),
    "menu": ("Menù", "Il piatto del giorno è già in tavola", "Il cliente consulta prezzi e allergeni dal tavolo, in italiano o in inglese.", "Apri Menù", "/app/menu", ""),
    "events": ("Eventi", "Tutto il programma in tasca", "I tuoi ospiti ritrovano orari e sale sullo stesso invito anche se cambia il programma.", "Apri Eventi", "/app/events", ""),
    "quiz": ("Quiz", "Una sfida tra i calici", "Dopo la degustazione, i partecipanti rispondono dal telefono e scoprono le soluzioni.", "Apri Quiz", "/app/quiz", ""),
    "warehouse": ("Magazzino", "Dove sono i tappi?", "Il personale autorizzato scansiona il QR per ritrovare articoli, ubicazioni e giacenze.", "Apri Magazzino", "/app/warehouse", "Accesso riservato"),
}


def gallery(selected, beta_end):
    if selected not in MODULES:
        selected = "wine"
    controls, panels, rules = [], [], []
    from .ai_design import enabled as ai_enabled
    for key, (label, heading, desc, cta, path, note) in MODULES.items():
        ink, paper, drawing, name, rows, hint = WINE if key == "wine" else EXAMPLES[key]
        if key == "marketing" and beta_end:
            note = f"Beta gratuita fino al {escape(beta_end)} (Italia). Nessun rinnovo automatico."
        secondary = '<a href="/pricing">Prezzi e crediti</a>'
        if key == "wine":
            secondary = '<a href="/register-winery">Registra una cantina</a>' + secondary
        elif key == "vcard":
            secondary = (
                '<a href="/register-business">Registrati come azienda o professionista</a>'
                '<p>Hai una cantina o uno studio grafico? <a href="/register-winery">Registrati come cantina</a>'
                ' o <a href="/register-studio">come studio</a>.</p>'
            )
        elif key in ("menu", "marketing", "events", "warehouse", "quiz"):
            secondary = (
                '<a href="/register-business">Crea un account aziendale</a>'
                f'<p>Usa la registrazione QRFacile Link. Dopo la conferma via email, '
                f'accedi e scegli <b>{label}</b> dal <a href="/app/start">Centro Moduli</a>.</p>'
            )
        colors = f'style="--tone:{ink};--tint:{paper}"'
        art = f'<svg aria-hidden="true" viewBox="0 0 64 64" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round">{drawing}</svg>'
        checked = " checked" if key == selected else ""
        if key == "wine":
            controls.append(f"""<div class="wineEntry" {colors}>
              <a href="{path}" aria-label="Apri QRFacile Wine"><span>{art}Wine ↗</span></a>
              <label><input type="radio" name="qrGallery" value="wine" aria-controls="sample-wine"{checked}>
              <span>Esempio</span></label></div>""")
        else:
            controls.append(f"""<label {colors}><input type="radio" name="qrGallery" value="{key}" aria-controls="sample-{key}"{checked}>
          <span>{art}{label}</span></label>""")
        rules.append(f'.q8:has(input[value="{key}"]:checked) #sample-{key} {{display:grid}}')
        lines = "".join(f'<div><span>{escape(a)}</span><b>{escape(b)}</b></div>' for a,b in rows)
        ai = f'<a href="/ai-demo/{key}">Prova le tre grafiche AI →</a>' if ai_enabled() else ""
        primary = f'<a href="{path}">{cta} →</a>'
        actions = primary + secondary + ai if key == "wine" else ai + primary + secondary
        panels.append(f"""<article id="sample-{key}" {colors} aria-label="{label}">
          <div class="q8copy"><small>QRFacile · {label}</small><h2>{heading}</h2><p>{desc}</p></div>
          <div class="q8art"><div class="q8mock">{art}<small>Esempio · {label}</small><h3>{escape(name)}</h3>{lines}</div></div>
          <div class="q8go"><p><b>Per iniziare</b> · {escape(hint)}</p>
          {actions}
          <small>{note}</small></div></article>""")
    return f"""<section class="q8" id="scegli" aria-labelledby="scegli-title">
    <div id="mktModules"></div><div id="moduli">
    <header><small>QRFacile · 8 moduli</small>
    <h1 id="scegli-title">Cosa vuoi far scoprire <em>con un QR?</em></h1>
    <p>Tocca Wine per gestire etichette e lotti. Per la scheda dimostrativa tocca Esempio.</p></header>
    <div class="q8pick" role="group" aria-label="Scegli un modulo">{''.join(controls)}</div>
    <div class="q8view" aria-live="polite">{''.join(panels)}</div>
    </div><style>{STYLE}{''.join(rules)}</style></section>"""


STYLE = """
.q8 {max-width:1180px;margin:0 auto 32px;color:#102e36;overflow-wrap:anywhere}
.q8 * {box-sizing:border-box}
.q8 header {text-align:center;padding:clamp(12px,2vw,28px) 0;background:none;display:block;position:static}
.q8 small {display:block;font-size:12px;letter-spacing:.09em;text-transform:uppercase;font-weight:800;color:#09685e}
.q8 h1 {font-size:clamp(30px,4.2vw,62px);letter-spacing:-.045em;line-height:1.04;margin:10px 0;color:#102e36}
.q8 em {font-style:normal;color:#08776b}
.q8 p {font-size:clamp(15px,1.3vw,18px);line-height:1.45;margin:8px 0;color:#35515a}
.q8pick {display:grid;grid-template-columns:repeat(8,minmax(0,1fr));gap:10px;margin-bottom:16px}
.q8pick label {margin:0;position:relative;cursor:pointer;min-width:0}
.q8pick input[type=radio] {position:absolute;width:1px;height:1px;opacity:0;padding:0;left:50%;top:50%}
.q8pick span {display:flex;flex-direction:column;align-items:center;justify-content:center;gap:4px;
 background:white;color:var(--tone);font-weight:750;font-size:14px;min-height:100%;padding:10px 0;border:2px solid #dfe9e8;border-radius:18px}
.q8pick svg {width:48px;height:48px}
.q8pick .wineEntry {display:grid;grid-template-rows:1fr auto;gap:3px;min-width:0}
.q8pick .wineEntry a {text-decoration:none}
.q8pick .wineEntry a span {background:var(--tone);color:white;border-color:var(--tone)}
.q8pick .wineEntry label span {min-height:44px;padding:3px 0}
.q8pick .wineEntry a:focus-visible {outline:3px solid #1460bc;outline-offset:2px}
.q8pick input:checked+span,.q8pick label:hover span {border-color:var(--tone);background:var(--tint)}
.q8pick input:checked+span {box-shadow:inset 0 -4px var(--tone)}
.q8pick input:focus-visible+span {outline:3px solid #1460bc;outline-offset:2px}
.q8 article {display:none;grid-template-columns:1.1fr 1fr;grid-template-areas:'copy art' 'go art';gap:0 6%;
 background:linear-gradient(125deg,#fff 10%,var(--tint));border:1px solid #dae4e4;border-radius:28px;padding:clamp(20px,3.2vw,48px)}
.q8copy {grid-area:copy}
.q8 h2 {font-size:clamp(24px,2.7vw,40px);line-height:1.06;letter-spacing:-.03em;margin:10px 0;color:#102e36}
.q8 article small,.q8mock b {color:var(--tone)}
.q8art {grid-area:art;display:grid;align-items:center;padding:22px 4%;background:radial-gradient(ellipse,var(--tint) 62%,transparent 63%)}
.q8mock {color:var(--tone);position:relative;background:white;border-radius:20px;box-shadow:0 14px 30px #1528371a;padding:24px;border:1px solid #102e361a}
.q8mock svg {width:78px;position:absolute;right:8px;top:-24px;transform:rotate(9deg);background:var(--tint);padding:8px;border-radius:24px}
.q8mock small {padding-right:60px}
.q8mock h3 {font:bold clamp(22px,2.2vw,32px)/1.12 Georgia,serif;color:inherit;margin:18px 0}
.q8mock div {display:flex;flex-wrap:wrap;justify-content:space-between;gap:4px;padding:10px 0;border-top:1px dashed #ccd4d5;color:#253940}
.q8go {grid-area:go}
.q8go p {font-size:15px}
.q8go a {display:inline-flex;align-items:center;justify-content:center;min-height:46px;color:#14514d;font-weight:750;margin:8px 12px 4px 0}
.q8go > a:first-of-type {padding:10px 16px;border-radius:12px;color:#fff;background:#075e56;text-decoration:none}
.q8go p a {display:inline;margin:0;font-size:inherit}
.q8go small {text-transform:none;letter-spacing:0;font-size:13px;margin-top:8px}
@supports not selector(:has(*)) {.q8pick {display:none}.q8 article {display:grid;margin-bottom:16px}}
@media(max-width:900px){.q8pick {grid-template-columns:repeat(4,minmax(0,1fr))}}
@media(max-width:680px){
 .q8pick {gap:5px;margin-bottom:10px}
 .q8pick svg {width:32px;height:32px}
 .q8pick span {font-size:clamp(10px,2.85vw,14px);padding:6px 0;gap:2px;letter-spacing:-.02em;border-radius:12px}
 .q8 article {grid-template-columns:minmax(0,1fr);grid-template-areas:'copy' 'art' 'go';border-radius:18px;padding:16px}
 .q8art {padding:18px 0 4px}
 .q8mock {padding:14px;font-size:14px}
 .q8mock h3 {margin:12px 0}
 .q8mock svg {width:54px;top:-12px;border-radius:15px}
 .q8mock div {padding:6px 0}
 .q8go a {font-size:14px;margin-right:8px}
 .q8 header {padding:4px 0}
 .q8 header p {font-size:14px}
}
"""
