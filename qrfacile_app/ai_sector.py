"""Staging only. Local, explicit art and copy rules. Never infer business facts."""

import re
from html import escape as h

from .ai_design import SAMPLES

# id, label, match, optional curated image tile, three angles
SECTORS = {
    "solar": (
        "Energia solare",
        "fotovoltaic|pannelli solari|energie rinnovabili|energia solare|solar panel",
        None,
        (
            "Il sole sul tuo tetto",
            "Progetta il tuo impianto",
            "Energia anche dopo il tramonto",
        ),
    ),
    "wine": (
        "Enologia",
        "enologi|vigneti|vigneto|vitivinicol|cantina|winery",
        "wine",
        ("Dal vigneto", "In cantina", "Il territorio"),
    ),
    "home": (
        "Arredamento",
        "arredament|poltron|mobili di design|interior design",
        "link",
        ("Abitare gli spazi", "Materiali e finiture", "Idee per la casa"),
    ),
    "fashion": (
        "Moda",
        "boutique|pelletteria|abbigliament|moda\\b",
        "marketing",
        ("La collezione", "Dettagli di stile", "In boutique"),
    ),
    "design": (
        "Architettura",
        "architett|progettazione edilizia",
        "vcard",
        ("Il progetto", "Visioni urbane", "Spazi e materiali"),
    ),
    "ice": (
        "Gelateria",
        "gelater|gelati artigianali",
        "menu",
        ("I nostri gusti", "In laboratorio", "La tua coppa"),
    ),
    "music": (
        "Musica",
        "jazz|concert|musica dal vivo",
        "events",
        ("Sul palco", "Dietro le quinte", "Note dal vivo"),
    ),
    "space": (
        "Astronomia",
        "astronom|planetario|pianeti|sullo spazio",
        "quiz",
        ("Tra le stelle", "In orbita", "Esplora il cosmo"),
    ),
    "bike": (
        "Ciclismo",
        "ciclism|biciclett|ciclofficina",
        "warehouse",
        ("In sella", "Cura della bici", "In officina"),
    ),
    "food": (
        "Ristorazione",
        "ristorant|trattori[ae]|cucina|pizzeria",
        None,
        ("A tavola", "Dalla cucina", "Il percorso dei sapori"),
    ),
    "tech": (
        "Tecnologia",
        "informatica|software|cybersecurity|digitalizzazione",
        None,
        ("Soluzioni digitali", "Strumenti per il lavoro", "Il tuo progetto digitale"),
    ),
    "auto": (
        "Automatico",
        "",
        None,
        ("In primo piano", "Approfondisci", "Scopri di più"),
    ),
}
CONTEXT = {
    "wine": ("Scheda del vino", "Informazioni sul prodotto", "Dati dell’etichetta"),
    "vcard": ("Contatto", "Profilo professionale", "Recapiti"),
    "menu": ("Dal menù", "La selezione", "Nel dettaglio"),
    "warehouse": ("Scheda articolo", "Dati di magazzino", "Riferimento interno"),
    "events": ("In calendario", "Programma", "Appuntamenti"),
    "quiz": ("Mettiti alla prova", "Scegli una risposta", "La domanda"),
    "marketing": ("Scopri", "In evidenza", "Per te"),
}


def prepare(d, sector="auto"):
    if sector not in SECTORS:
        raise ValueError("Settore non valido")
    text = d["title"] + " " + d["brief"]
    hits = [
        k
        for k, (_, pattern, *_) in SECTORS.items()
        if pattern and re.search(r"\b(?:" + pattern + ")", text, re.IGNORECASE)
    ]
    d.update(
        sector=sector,
        topic=sector if sector != "auto" else hits[0] if len(hits) == 1 else "auto",
    )


def options(d):
    return "".join(
        f'<option value="{k}" {"selected" if k == d.get("sector", "auto") else ""}>{v[0]}</option>'
        for k, v in SECTORS.items()
    )


def illustration(topic, i):
    if topic in ("food", "tech"):
        drawing = (
            '<circle cx="180" cy="80" r="63" fill="white"/><circle cx="180" cy="80" r="48" stroke="#d3a674" fill="none"/><path d="M95 26V137M84 26V60H106V26M265 137V26Q243 60 265 79" fill="none" stroke="#5f5346" stroke-width="5"/><path d="M152 99Q142 46 206 57Q215 105 152 99" fill="#337e56"/><path d="M143 111L193 68" stroke="white" stroke-width="3"/>'
            if topic == "food"
            else '<path d="M0 50H100L130 80H230L260 110H360M0 115H115L190 40H360" stroke="#83dddd" stroke-width="4" fill="none"/><rect x="134" y="34" width="92" height="92" rx="15" fill="#203545" stroke="#83dddd"/><path d="M164 64L148 80L164 96M196 64L212 80L196 96M186 58L174 102" stroke="white" stroke-width="5" fill="none"/>'
        )
        bg = "#ead6bb" if topic == "food" else "#0a5367"
        return f'<div class="art"><svg viewBox="0 0 360 160" aria-hidden="true" style="background:{bg}">{drawing}</svg></div>'

    # Original illustration, no remote media or client assets.
    return f'''<div class="art"><svg viewBox="0 0 360 160" role="img" aria-label="Pannelli solari" preserveAspectRatio="xMidYMid slice">
    <rect width="360" height="160" fill="{("#d4efeb", "#bacfe5", "#f8dec5")[i]}"/>
    <circle cx="{(90, 265, 185)[i]}" cy="{(50, 65, 84)[i]}" r="35" fill="#ffb745"/>
    <path d="M0 94L105 70L211 93L360 54V160H0Z" fill="#719b85"/>
    <path d="M0 122L164 85L360 105V160H0Z" fill="#24605f"/>
    <g transform="translate(67 94) skewX(-23)" stroke="white" fill="#144366">
    {"".join(f'<rect x="{x * 48}" y="{y * 24}" width="46" height="22"/>' for x in range(6) for y in range(3))}</g></svg></div>'''


def compose(key, d, i, brand, art, rows):
    topic = d["topic"]
    label, _, _, angles = SECTORS[topic]
    heading = h(d["title"])
    text = angles[i]
    if key in CONTEXT:
        text = CONTEXT[key][i] + (
            " · " + text
            if key in ("events", "marketing", "quiz") and topic != "auto"
            else ""
        )
    tag = label if topic != "auto" else SAMPLES[key][0]
    note = ""
    button = ""
    if topic == "solar" and key in ("link", "marketing"):
        note = (
            "Quanto spazio hai sul tetto? Scopri come usarlo per produrre energia per la tua impresa.",
            "In quali ore lavora la tua azienda? Partiamo dai tuoi consumi per valutare il fotovoltaico.",
            "Scopri quando ha senso conservare l’energia prodotta di giorno per usarla la sera.",
        )[i]
        button = (
            "Scopri il fotovoltaico",
            "Parliamo del progetto",
            "Approfondisci l’accumulo",
        )[i]
    elif key in ("link", "marketing"):
        button = ("Esplora", "Scopri di più", "Contattaci")[i]
    if button:
        button = f'<a class="cta" href="/app/ai/{key}/prova?choice={i}">Personalizza · {button} →</a>'
    if d.get("guided"):
        button = ""
        if d.get("message"):
            note = d["message"]
        if d.get("actions"):
            from .ai_trial import destination

            kind, caption, raw = d["actions"][0]
            link = destination(key, kind, raw)
            button = f'<a class="cta" rel="noopener noreferrer" href="{h(link)}">{h(caption)} <b>↗</b></a>'
        if key == "quiz":
            button = "".join(
                f"<details><summary>Scelgo {x}</summary>{'Risposta corretta' if d['answer'] == x else 'Riprova'}</details>"
                for x in ("A", "B")
            )
    intro = f'<div class="eyebrow">{h(tag)}</div>'
    title = f"<h3>{heading}</h3>"
    lead = f'<div class="angle">{h(text)}</div>'
    if note:
        lead += f"<p>{h(note)}</p>"
    strip = f'<div class="facts">{rows}</div>'
    return (
        f'{brand}{art}<div class="copy">{intro}{title}{lead}{strip}{button}</div>',
        f'{brand}<div class="hero">{art}<div>{intro}{title}</div></div><div class="copy">{lead}{button}{strip}</div>',
        f'{brand}<div class="copy">{intro}{title}{art}{lead}{strip}{button}</div>',
    )[i]
