"""Bilingual menu editor and public card, independent of Link."""
from __future__ import annotations

import re

from qrfacile_app.modules.content_types.base import ContentError, bounded_text
from qrfacile_app.modules.content_types.page import draft_preview_page, field, public_page
from qrfacile_app.ui_shell import esc

MAX_SECTIONS = 6
MAX_DISHES = 12
MAX_NAME = 80
MAX_DESCRIPTION = 220
EXTRAS = {
    "price": ("Prezzo in euro", 9),
    "allergens": ("Allergeni dichiarati dal ristorante", 180),
    "name_en": ("Nome in inglese", MAX_NAME),
    "description_en": ("Descrizione in inglese", MAX_DESCRIPTION),
    "allergens_en": ("Allergeni in inglese", 180),
}


def _extras(values):
    result = {}
    for key, (label, limit) in EXTRAS.items():
        value = bounded_text(values.get(key), limit, label)
        if not value:
            continue
        if key == "price":
            if not re.fullmatch(r"[0-9]{1,6}(?:[.,][0-9]{1,2})?", value):
                raise ContentError("Indica il prezzo in euro, per esempio 12,50.")
            whole, _, cents = value.replace(".", ",").partition(",")
            value = f"{int(whole)},{cents.ljust(2, '0')}"
        result[key] = value
    return result


class RestaurantMenuType:
    key = "restaurant_menu"
    label = "Menù ristorante"

    def editor_values(self, form) -> dict:
        """Recover the submitted fields for the editor even when validation fails."""
        sections = []
        for index in range(1, MAX_SECTIONS + 1):
            prefix = f"menu_s{index}"
            sections.append({
                "title": form.get(f"{prefix}_title") or "",
                "title_en": form.get(f"{prefix}_title_en") or "",
                "dishes": [
                    {"name": form.get(f"{prefix}_d{number}_name") or "",
                     "description": form.get(f"{prefix}_d{number}_description") or "",
                     **{k: form.get(f"{prefix}_d{number}_{k}") or "" for k in EXTRAS}}
                    for number in range(1, MAX_DISHES + 1)
                ],
            })
        return {"title": form.get("menu_title") or "", "sections": sections}

    def parse(self, form, files, previous, *, qr_item_id):
        values = self.editor_values(form)
        title = bounded_text(values["title"], MAX_NAME, "titolo del menù")
        if not title:
            raise ContentError("Indica il titolo del menù.")
        sections = []
        for index, value in enumerate(values["sections"], start=1):
            heading = bounded_text(value["title"], MAX_NAME, f"nome della sezione {index}")
            dishes = []
            for number, dish in enumerate(value["dishes"], start=1):
                name = bounded_text(dish["name"], MAX_NAME, f"nome del piatto {number}")
                description = bounded_text(
                    dish["description"],
                    MAX_DESCRIPTION,
                    f"descrizione del piatto {number} della sezione {index}",
                    multiline=True,
                )
                extras = _extras(dish)
                if (description or extras) and not name:
                    raise ContentError(f"Indica il nome del piatto {number} della sezione {index}.")
                if name:
                    dishes.append({"name": name, "description": description, **extras})
            english = bounded_text(value["title_en"], MAX_NAME, "Sezione in inglese")
            if not heading and not dishes and not english:
                continue
            if not heading:
                raise ContentError(f"Dai un nome alla sezione {index}.")
            if not dishes:
                raise ContentError(f"Aggiungi almeno un piatto nella sezione {index}.")
            sections.append({"title": heading, "dishes": dishes, **({"title_en": english} if english else {})})
        if not sections:
            raise ContentError("Aggiungi almeno una sezione con un piatto.")
        return {"title": title, "sections": sections}

    def is_complete(self, content: dict) -> bool:
        title, sections = content.get("title"), content.get("sections")
        if not isinstance(title, str) or not title.strip() or not isinstance(sections, list):
            return False
        if not 1 <= len(sections) <= MAX_SECTIONS:
            return False
        for section in sections:
            if not isinstance(section, dict) or not isinstance(section.get("title"), str) or not section["title"].strip():
                return False
            dishes = section.get("dishes")
            if not isinstance(dishes, list) or not 1 <= len(dishes) <= MAX_DISHES:
                return False
            if any(not isinstance(dish, dict) or not isinstance(dish.get("name"), str)
                   or not dish["name"].strip() for dish in dishes):
                return False
        return True

    def editor_html(self, content: dict | None) -> str:
        content = content or {}
        sections = content.get("sections") or []
        parts = [field("menu_title", "Titolo del menù", content.get("title", ""), maxlength=MAX_NAME)]
        parts.append('<p>Fino a 6 sezioni con 12 piatti ciascuna. Lascia vuoti gli spazi inutilizzati. '
                     'Controlla prezzi, traduzioni e allergeni prima di pubblicare.</p>')
        for index in range(1, MAX_SECTIONS + 1):
            prefix = f"menu_s{index}"
            section = sections[index - 1] if index <= len(sections) else {}
            dishes = section.get("dishes") or []
            group = [
                f'<fieldset style="min-width:0"><legend>Sezione {index}</legend>',
                field(f"{prefix}_title", "Nome della sezione", section.get("title", ""), maxlength=MAX_NAME),
                field(f"{prefix}_title_en", "Sezione in inglese", section.get("title_en", ""), maxlength=MAX_NAME),
            ]
            for number in range(1, MAX_DISHES + 1):
                dish = dishes[number - 1] if number <= len(dishes) else {}
                description_name = f"{prefix}_d{number}_description"
                description_id = description_name.replace("_", "-")
                opened = " open" if any(dish.values()) or number == 1 else ""
                summary = esc(dish.get("name") or f"Aggiungi piatto {number}")
                group.append(f"<details{opened}><summary>{summary}</summary>")
                group.extend((
                    field(f"{prefix}_d{number}_name", f"Nome piatto {number}", dish.get("name", ""), maxlength=MAX_NAME),
                    f'<div><label for="{description_id}">Descrizione piatto {number} (facoltativa)</label>'
                    f'<textarea id="{description_id}" class="input" name="{description_name}" rows="2" '
                    f'maxlength="{MAX_DESCRIPTION}">{esc(dish.get("description", ""))}</textarea></div>',
                ))
                for key, (label, limit) in EXTRAS.items():
                    group.append(field(f"{prefix}_d{number}_{key}", label, dish.get(key, ""), maxlength=limit))
                group.append("</details>")
            group.append("</fieldset>")
            section_html = "".join(group)
            if index >= 2:
                filled = section.get("title") or section.get("title_en") or any(any(dish.values()) for dish in dishes)
                open_attr = " open" if filled else ""
                heading = "Aggiungi una seconda sezione" if index == 2 else f"Sezione {index}"
                section_html = f"<details{open_attr}><summary>{heading}</summary>{section_html}</details>"
            parts.append(section_html)
        return "".join(parts)

    def _render(self, content: dict) -> str:
        if not self.is_complete(content):
            raise ContentError("Completa il menù prima di aprirlo.")
        parts = [f'<div style="overflow-wrap:anywhere"><h1>{esc(content["title"])}</h1>']
        for index, section in enumerate(content["sections"], start=1):
            parts.append(f'<section aria-labelledby="menu-group-{index}">'
                         f'<h2 id="menu-group-{index}">{esc(section["title"])}</h2>')
            if section.get("title_en"):
                parts.append(f'<p lang="en">{esc(section["title_en"])}</p>')
            parts.append("<ul>")
            for dish in section["dishes"]:
                parts.append(f'<li><h3>{esc(dish["name"])}</h3>')
                if dish.get("description"):
                    parts.append(f'<p class="text">{esc(str(dish["description"]))}</p>')
                if dish.get("price"):
                    parts.append(f'<strong>€ {esc(dish["price"])}</strong>')
                if dish.get("allergens"):
                    parts.append(f'<p><b>Allergeni</b> {esc(dish["allergens"])}</p>')
                if any(dish.get(k) for k in ("name_en", "description_en", "allergens_en")):
                    parts.append('<div lang="en">')
                    if dish.get("name_en"):
                        parts.append(f'<b>{esc(dish["name_en"])}</b>')
                    if dish.get("description_en"):
                        parts.append(f'<p>{esc(dish["description_en"])}</p>')
                    if dish.get("allergens_en"):
                        parts.append(f'<p><b>Allergens</b> {esc(dish["allergens_en"])}</p>')
                    parts.append("</div>")
                parts.append("</li>")
            parts.append("</ul></section>")
        parts.append("</div>")
        return "".join(parts)

    def draft_response(self, content: dict, *, return_href: str):
        return draft_preview_page(
            content["title"], self._render(content), return_href=return_href,
            note="Anteprima privata. Il menù non è pubblicato.",
        )

    def public_response(self, content: dict, *, slug: str):
        # Reporting for /d is Link-specific; Menu is not registered there.
        return public_page(content["title"], self._render(content))
