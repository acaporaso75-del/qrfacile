"""Private Event agenda editor on the shared, owner-scoped draft routes."""
from dataclasses import replace

from qrfacile_app.modules.content_types.event_program import EventProgramType
from qrfacile_app.modules.drafts import ModuleDrafts
from qrfacile_app.modules.private_editor import DetailActions, EditorCopy, PrivateEditor

ROOT = "/app/events"
PROGRAM = EventProgramType()
DRAFTS = ModuleDrafts("events", "a", PROGRAM.key)

_COPY = EditorCopy(
    module="QRFacile Eventi", collection="I miei programmi", empty="Non hai ancora programmi.",
    create="Crea un programma", draft="Bozza del programma", preview="Controlla il programma",
    back="Torna ai programmi", missing="Programma non trovato", published="Programma pubblicato",
    published_note="Salvando, aggiorni il programma aperto dal QR. Non serve ristamparlo.",
    updated="Programma aggiornato.",
)


def build_editor(*, detail_actions: DetailActions | None = None, edit_published: bool = False) -> PrivateEditor:
    drafts = replace(DRAFTS, edit_published=True) if edit_published else DRAFTS
    return PrivateEditor(
        root=ROOT, drafts=drafts, content=PROGRAM, copy=_COPY, detail_actions=detail_actions,
        preview=lambda _request, content, return_href: PROGRAM.draft_response(content, return_href=return_href),
    )


EDITOR = build_editor()
router = EDITOR.router
