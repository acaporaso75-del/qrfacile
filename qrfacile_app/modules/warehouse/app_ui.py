"""Private item cards reusing the shared owner-scoped draft editor."""
from qrfacile_app.modules.content_types.warehouse_item import WarehouseItemType
from qrfacile_app.modules.drafts import ModuleDrafts
from qrfacile_app.modules.private_editor import DetailActions, EditorCopy, PrivateEditor

ROOT = "/app/warehouse"
ITEM = WarehouseItemType()
# The eventual scan URL stays inside the signed-in area, not on a public prefix.
DRAFTS = ModuleDrafts("warehouse", "app/warehouse/qr", ITEM.key, edit_published=True)

_COPY = EditorCopy(
    module="QRFacile Magazzino", collection="Le mie schede articolo", empty="Non hai ancora schede.",
    create="Aggiungi un articolo", draft="Bozza della scheda articolo", preview="Controlla la scheda",
    back="Torna alle schede", missing="Scheda non trovata",
    published="Scheda pronta per il QR interno", published_status="QR interno pronto",
    published_note="Le modifiche aggiornano la scheda aperta dal QR interno. Non serve ristamparlo.",
    updated="Scheda aggiornata.",
)


def build_editor(*, detail_actions: DetailActions | None = None) -> PrivateEditor:
    return PrivateEditor(
        root=ROOT, drafts=DRAFTS, content=ITEM, copy=_COPY, detail_actions=detail_actions,
        preview=lambda _request, content, return_href: ITEM.draft_response(content, return_href=return_href),
    )


EDITOR = build_editor()
router = EDITOR.router
