"""Independent Marketing campaign rules, without billing or wine lookups."""

import re
from datetime import datetime, timezone
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from qrfacile_app.external_target import external_destination

ROME = ZoneInfo("Europe/Rome")
THEMES = {"atelier": "Atelier", "pop": "Pop", "minimal": "Essenziale"}
SOCIAL = {
    "instagram": "Instagram",
    "facebook": "Facebook",
    "linkedin": "LinkedIn",
    "youtube": "YouTube",
    "tiktok": "TikTok",
}
FIELDS = {
    "brand": ("Azienda", 80),
    "title": ("Titolo", 110),
    "body": ("Presentazione", 1800),
    "cta": ("Testo del pulsante", 48),
    "url": ("Destinazione del pulsante", 1200),
    "whatsapp": ("WhatsApp", 24),
    "coupon": ("Codice sconto", 40),
    "conditions": ("Condizioni del buono", 320),
    **{key: (label, 650) for key, label in SOCIAL.items()},
}


def instant(value):
    if not value:
        return None
    try:
        if not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d", value):
            raise ValueError
        naive = datetime.fromisoformat(value)
        time = naive.replace(tzinfo=ROME)
        if time.utcoffset() != time.replace(fold=1).utcoffset():
            raise ValueError
        return time.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        raise ValueError(
            "Scegli una data e un’ora valide e univoche per Roma."
        ) from None


def clean(values):
    data = {}
    for key, (label, limit) in FIELDS.items():
        value = str(values.get(key, "")).strip()
        if len(value) > limit or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", value):
            raise ValueError(f"{label} non valido.")
        if value and key in ("url", *SOCIAL):
            value = external_destination(value)
            if not value or urlsplit(value).scheme != "https":
                raise ValueError(f"{label} richiede un indirizzo HTTPS valido.")
        data[key] = value
    if not data["title"] or not data["brand"]:
        raise ValueError("Inserisci azienda e titolo.")
    if data["cta"] and not data["url"]:
        raise ValueError("Manca la destinazione del pulsante.")
    if data["conditions"] and not data["coupon"]:
        raise ValueError("Inserisci il codice del buono.")
    if data["whatsapp"]:
        data["whatsapp"] = re.sub(r"[\s()-]", "", data["whatsapp"])
        if not re.fullmatch(r"\+[1-9]\d{6,14}", data["whatsapp"], re.ASCII):
            raise ValueError("Usa il prefisso internazionale, per esempio +39.")
    data["theme"] = values.get("theme", "atelier")
    data["color"] = values.get("color", "#145a50")
    if data["theme"] not in THEMES or not re.fullmatch(
        r"#[a-fA-F0-9]{6}", data["color"]
    ):
        raise ValueError("Modello o colore non valido.")
    for key in ("start", "end"):
        data[key] = values.get(key, "")
    start, end = instant(data["start"]), instant(data["end"])
    if start and end and end <= start:
        raise ValueError("La fine deve essere successiva all’inizio.")
    return data


def state(live, paused, now):
    if not live:
        return "Bozza"
    if paused:
        return "Sospesa"
    start, end = instant(live["start"]), instant(live["end"])
    if start and now < start:
        return "Programmata"
    if end and now >= end:
        return "Conclusa"
    return "Attiva"


def ink(color):
    rgb = [int(color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in rgb]
    lum = sum(c * w for c, w in zip(linear, (0.2126, 0.7152, 0.0722), strict=True))
    return "#000" if lum > 0.179 else "#fff"
