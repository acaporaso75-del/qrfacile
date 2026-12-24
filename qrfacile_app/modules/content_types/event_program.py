"""Event agenda editor and read-only preview; not registered with Link."""
from __future__ import annotations

from hashlib import sha256

from qrfacile_app.modules.content_types.base import ContentError, bounded_text
from qrfacile_app.modules.content_types.event import (
    EventType,
    event_datetime,
    event_datetime_label,
    event_details_html,
)
from qrfacile_app.modules.content_types.page import draft_preview_page, field, public_page
from qrfacile_app.ui_shell import esc

MAX_SESSIONS = 12
MAX_SESSION_TITLE = 100
MAX_ROOM = 100
_EVENT = EventType()
_EVENT_FIELDS = ("title", "start", "end", "place", "text")
_SESSION_FIELDS = ("title", "start", "room")


def _canonical_datetime(value: object) -> bool:
    if not isinstance(value, str) or not value:
        return False
    try:
        return event_datetime(value) == value
    except ContentError:
        return False


def _in_event(start: str, event: dict) -> bool:
    return start >= event["start"] and (not event.get("end") or start < event["end"])


class EventProgramType:
    key = "event_program"
    label = "Programma dell'evento"

    def editor_values(self, form) -> dict:
        return {
            **{name: str(form.get(f"event_{name}") or "") for name in _EVENT_FIELDS},
            "invites": form.get("allow_invites") == "yes",
            "sessions": [
                {name: str(form.get(f"agenda_{index}_{name}") or "") for name in _SESSION_FIELDS}
                for index in range(1, MAX_SESSIONS + 1)
            ],
        }

    def parse(self, form, files, previous, *, qr_item_id: int) -> dict:
        values = self.editor_values(form)
        event = _EVENT.parse({f"event_{key}": values[key] for key in _EVENT_FIELDS},
                             {}, None, qr_item_id=qr_item_id)
        event.pop("link")
        if values["invites"]:
            event["invites"] = True
        sessions = []
        for index, value in enumerate(values["sessions"], start=1):
            if not any(part.strip() for part in value.values()):
                continue
            title = bounded_text(value["title"], MAX_SESSION_TITLE, f"titolo dell'appuntamento {index}")
            if not title:
                raise ContentError(f"Indica il titolo dell'appuntamento {index}.")
            start = event_datetime(
                value["start"], missing=f"Indica data e ora dell'appuntamento {index}.",
                invalid=f"Data e ora non valide per l'appuntamento {index}.",
            )
            if not _in_event(start, event):
                raise ContentError(f"L'appuntamento {index} è fuori dagli orari dell'evento.")
            room = bounded_text(value["room"], MAX_ROOM, f"sala dell'appuntamento {index}")
            sessions.append({"title": title, "start": start, "room": room})
        if not sessions:
            raise ContentError("Aggiungi almeno un appuntamento al programma.")
        return {**event, "sessions": sorted(sessions, key=lambda session: session["start"])}

    def is_complete(self, content: dict) -> bool:
        title, start, end = content.get("title"), content.get("start"), content.get("end", "")
        if not isinstance(title, str) or not title.strip() or not _canonical_datetime(start):
            return False
        if end != "" and (not _canonical_datetime(end) or end <= start):
            return False
        if any(not isinstance(content.get(name, ""), str) for name in ("place", "text")):
            return False
        sessions = content.get("sessions")
        if not isinstance(sessions, list) or not 1 <= len(sessions) <= MAX_SESSIONS:
            return False
        for session in sessions:
            if not isinstance(session, dict) or not isinstance(session.get("title"), str) or not session["title"].strip():
                return False
            if (not _canonical_datetime(session.get("start")) or not _in_event(session["start"], content)
                    or not isinstance(session.get("room", ""), str)):
                return False
        return True

    def editor_html(self, content: dict | None) -> str:
        content = content or {}
        saved = content.get("sessions") or []
        parts = [
            _EVENT.editor_html(content, include_link=False),
            '<label for="allow-invites"><input id="allow-invites" type="checkbox" name="allow_invites" value="yes"'
            + (" checked" if content.get("invites") else "")
            + '> Abilita conferme su invito e preferenze anonime</label>',
            '<p class="p">Aggiungi fino a dodici appuntamenti. Usa gli orari locali dell’evento.</p>',
        ]
        for index in range(1, MAX_SESSIONS + 1):
            session = saved[index - 1] if index <= len(saved) else {}
            prefix = f"agenda_{index}"
            group = (
                f'<fieldset style="min-width:0"><legend>Appuntamento {index}</legend>'
                + field(f"{prefix}_title", "Titolo dell’appuntamento", session.get("title", ""), maxlength=MAX_SESSION_TITLE)
                + field(f"{prefix}_start", "Data e ora", session.get("start", ""), type_="datetime-local")
                + field(f"{prefix}_room", "Sala (facoltativa)", session.get("room", ""), maxlength=MAX_ROOM)
                + "</fieldset>"
            )
            if index > 1:
                open_attr = " open" if any(session.values()) else ""
                group = f"<details{open_attr}><summary>Aggiungi appuntamento {index}</summary>{group}</details>"
            parts.append(group)
        return "".join(parts)

    def _render(self, content: dict) -> str:
        if not self.is_complete(content):
            raise ContentError("Completa il programma prima di aprirlo.")
        parts = [
            '<div style="overflow-wrap:anywhere">', event_details_html(content),
            '<section aria-labelledby="agenda-title"><h2 id="agenda-title">Programma</h2><ol>',
        ]
        for session in sorted(content["sessions"], key=lambda item: item["start"]):
            start = session["start"]
            parts.append(f'<li><h3>{esc(session["title"])}</h3>'
                         f'<p><time datetime="{esc(start)}">{esc(event_datetime_label(start))}</time></p>')
            if session.get("room"):
                parts.append(f'<p>Sala: {esc(session["room"])}</p>')
            parts.append("</li>")
        parts.append("</ol></section></div>")
        return "".join(parts)

    def draft_response(self, content: dict, *, return_href: str):
        return draft_preview_page(
            content["title"], self._render(content), return_href=return_href,
            note="Anteprima privata. Il programma non è pubblicato.",
        )

    def public_response(self, content: dict, *, slug: str):
        body = self._render(content)
        if content.get("invites") is True:
            options = ['<option value="">Nessuna preferenza</option>']
            for slot in content["sessions"]:
                key = sha256((slot["start"] + "|" + slot["title"]).encode("utf-8")).hexdigest()
                label = esc(event_datetime_label(slot["start"]) + " · " + slot["title"])
                options.append(f'<option value="{key}">{label}</option>')
            body += f"""
              <details><summary>Conferma la partecipazione con il codice invito</summary>
              <form method="post" action="/a/{esc(slug)}/confirm">
              <label>Codice invito<input name="invite" required maxlength="22" autocomplete="off"></label>
              <label>Vota un appuntamento (facoltativo)<select name="preference">{"".join(options)}</select></label>
              <button type="submit" class="button">Conferma una sola volta</button></form></details>"""
        return public_page(content["title"], body)
