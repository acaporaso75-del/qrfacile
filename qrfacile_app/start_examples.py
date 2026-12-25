"""Read-only examples for the module chooser. No account data or remote assets."""
from html import escape

# Accent, paper, drawing, heading, sample content, first step.
EXAMPLES = {
    "menu": ("#913616", "#fff0d9",
        '<circle cx="32" cy="33" r="20" fill="white"/><circle cx="32" cy="33" r="14"/>'
        '<path d="M6 14v15q4 5 8 0V14M10 14v38M57 51V14q-7 8-5 20h5"/>'
        '<path fill="#f3a043" d="M23 39q5-20 18-14-2 15-18 14Z"/><path d="m23 39 11-9"/>',
        "Osteria del Borgo", (("Gnocchi al ragù", "12 €"), ("Falanghina al calice", "5 €")),
        "Crea la categoria Primi, poi aggiungi un piatto e il prezzo."),
    "events": ("#433591", "#eeeaff",
        '<rect x="10" y="13" width="44" height="41" rx="8" fill="white"/>'
        '<path d="M11 25h42M21 8v10M43 8v10"/><path fill="#ffbc51" d="m32 28 3 6 7 1-5 5 1 7-6-3-6 3 1-7-5-5 7-1Z"/>',
        "Calici al tramonto", (("18:00 · Visita guidata", "Vigneto"), ("19:30 · Degustazione", "Terrazza")),
        "Dai un nome all’evento e inserisci la prima attività con ora e luogo."),
    "quiz": ("#20549a", "#e0f3ff",
        '<path fill="white" d="M16 9h32q9 0 9 10v17q0 10-10 10H30L16 56V46Q7 46 7 36V19Q7 9 16 9Z"/>'
        '<path d="M24 23c0-11 17-11 16 0 0 6-8 5-8 10"/><circle cx="32" cy="39" r="1"/>',
        "Quale uva è a bacca bianca?", (("A · Falanghina", "Corretta"), ("B · Aglianico", "")),
        "Scrivi la prima domanda, aggiungi le alternative e indica la risposta giusta."),
    "warehouse": ("#12614f", "#d9f6e8",
        '<path fill="#ffce88" d="m8 20 24-12 24 12v26L32 58 8 46Z"/>'
        '<path d="m8 20 24 12 24-12M32 32v26M20 14l24 12v10l-6 3V29L14 17M15 39l9 5"/>',
        "Tappi in sughero", (("Codice articolo", "TAP-024"), ("Ubicazione", "Scaffale B · 03")),
        "Registra un articolo e indica dove trovarlo. Il QR è riservato al personale autorizzato."),
    "vcard": ("#863661", "#ffe7f1",
        '<rect x="6" y="13" width="52" height="38" rx="7" fill="white"/>'
        '<circle cx="22" cy="27" r="6" fill="#ffb5a1"/><path d="M12 43q10-15 20 0M37 24h13M37 32h10M37 40h7"/>',
        "Giulia Rossi", (("Cantina del Borgo", "Accoglienza"), ("Salva in rubrica", "↓")),
        "Inserisci nome, ruolo e recapiti. Controlla l’anteprima prima di pubblicare."),
    "marketing": ("#922c44", "#ffe7df",
        '<path fill="white" d="M8 16h48v10a6 6 0 0 0 0 12v10H8V38a6 6 0 0 0 0-12Z"/>'
        '<path d="M42 17v30" stroke-dasharray="3 5"/><path d="m20 39 11-14"/>'
        '<circle cx="20" cy="26" r="3" fill="#ffa368"/><circle cx="31" cy="38" r="3" fill="#ffa368"/>',
        "Weekend in cantina", (("Buono degustazione", "−10%"), ("Codice di esempio", "CALICE10")),
        "Scegli un’offerta e imposta il periodo di validità della campagna."),
    "link": ("#155873", "#ddf4fc",
        '<g transform="rotate(-40 32 32)" fill="white"><rect x="4" y="21" width="25" height="22" rx="10"/>'
        '<rect x="35" y="21" width="25" height="22" rx="10"/><path d="M21 32h22"/></g>'
        '<path d="M12 12l5 5M24 6v7M6 24h7"/>',
        "La nostra carta dei vini", (("Destinazione", "Catalogo PDF"), ("Dopo la scansione", "Si apre il file")),
        "Incolla il link al catalogo. Potrai cambiarlo mantenendo lo stesso QR."),
}


def example(mode, title):
    if mode not in EXAMPLES:
        return ""
    ink, paper, drawing, heading, lines, hint = EXAMPLES[mode]
    rows = "".join(f"<div><span>{escape(a)}</span><b>{escape(b)}</b></div>" for a, b in lines)
    return f"""
    <details class="qr-demo" style="--ink:{ink};--paper:{paper}">
      <summary><svg aria-hidden="true" width="42" height="42" viewBox="0 0 64 64"
          fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round"
          stroke-linejoin="round">{drawing}</svg>
        <span>Vedi esempio<span class="qr-demo-name"> · {escape(title)}</span></span>
      </summary>
      <div class="qr-sample">
        <small>Esempio illustrativo · {escape(title)}</small>
        <h3>{escape(heading)}</h3>{rows}
      </div>
      <p><strong>Per iniziare</strong> · {escape(hint)}</p>
    </details>"""


CSS = """
.qr-choice {display:flex;flex-direction:column;min-width:0;align-self:start;gap:4px;overflow-wrap:anywhere}
.qr-choice .start-tile {width:100%;box-sizing:border-box}
.qr-demo {background:var(--paper);color:var(--ink);border-radius:16px;text-align:left;font:15px/1.45 system-ui,sans-serif}
.qr-demo summary {display:flex;align-items:center;gap:10px;cursor:pointer;list-style:none;padding:6px 16px;font-weight:700}
.qr-demo summary::-webkit-details-marker {display:none}
.qr-demo summary:focus-visible {outline:3px solid var(--ink);outline-offset:-3px;border-radius:16px}
.qr-demo summary::after {content:'+';font-size:22px;margin-left:auto}
.qr-demo[open] summary::after {content:'−'}
.qr-demo-name {position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}
.qr-sample {background:white;border-radius:12px;padding:16px;margin:0 12px}
.qr-sample small {font-weight:700;letter-spacing:.03em}
.qr-sample h3 {font: bold 22px/1.15 Georgia,serif;color:var(--ink);margin:8px 0 14px}
.qr-sample div {display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap;border-top:1px dashed #cbd5e1;padding:8px 0;color:#192838}
.qr-sample b {color:var(--ink)}
.qr-demo p {padding:12px 18px 16px;margin:0;color:#243444}
"""
