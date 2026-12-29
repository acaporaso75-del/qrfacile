"""Parole semplici per permessi, tipo e lingua di un'etichetta: servono solo a mostrarle, mai a decidere un permesso."""
from __future__ import annotations

from typing import Any, Mapping

ADD_LABEL_HINT = "apri «Altre opzioni» e premi «+ Etichetta»"
NOT_ASSIGNED = "Nessuna etichetta di questo vino è assegnata a te. Per lavorarci chiedi alla cantina."
LABEL_ASSIGNED = "Studio o collaboratore assegnato all'etichetta"
MANAGED_BY_WINERY = "Fatto: ora se ne occupa direttamente la cantina."

_PERMISSIONS = (
    ("can_view", "può guardare"), ("can_edit", "può modificare"), ("can_media", "può gestire le immagini"),
    ("can_export", "può scaricare il QR"), ("can_publish", "può pubblicare"),
)
_LABEL_TYPES = {"front": "Fronte", "back": "Retro"}
_LANGUAGES = {"it": "italiano", "en": "inglese", "de": "tedesco", "fr": "francese", "es": "spagnolo"}


def permission_words(row: Mapping[str, Any]) -> str:
    given = [words for key, words in _PERMISSIONS if row.get(key)]
    if given == ["può guardare"]:
        return "può solo guardare"
    return ", ".join(given) or "nessun permesso"


def label_type_name(value: Any) -> str:
    text = str(value or "").strip()
    return _LABEL_TYPES.get(text.lower(), text.capitalize())


def language_words(value: Any) -> str:
    text = str(value or "").strip()
    return f"Lingua: {_LANGUAGES.get(text.lower(), text)}" if text else ""
