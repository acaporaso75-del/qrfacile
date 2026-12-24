"""Menu wording and preview on the common private editor."""
from qrfacile_app.modules.content_types.restaurant_menu import RestaurantMenuType
from qrfacile_app.modules.drafts import ModuleDrafts
from qrfacile_app.modules.private_editor import EditorCopy, PrivateEditor

ROOT = "/app/menu"
MENU = RestaurantMenuType()
DRAFTS = ModuleDrafts("menu", "r", MENU.key, edit_published=True)
def build_editor(*, detail_actions=None):
    return PrivateEditor(
        detail_actions=detail_actions, root=ROOT, drafts=DRAFTS, content=MENU,
        copy=EditorCopy(
            module="QRFacile Menù", collection="I miei menù", empty="Non hai ancora menù.",
            create="Crea un menù", draft="Bozza del menù", preview="Anteprima del menù",
            back="Torna ai menù", missing="Menù non trovato", published="Menù pubblicato",
            published_note="Salvando, aggiorni il menù aperto dal QR. Non serve ristamparlo.",
            updated="Menù aggiornato.",
        ),
        preview=lambda _request, content, return_href: MENU.draft_response(content, return_href=return_href),
    )


def build_router(*, detail_actions=None):
    return build_editor(detail_actions=detail_actions).router


EDITOR = build_editor()
router = EDITOR.router
_owner = EDITOR.owner
list_menus = EDITOR.list_get
new_menu_get = EDITOR.new_get
new_menu_post = EDITOR.new_post
edit_menu_get = EDITOR.edit_get
edit_menu_post = EDITOR.edit_post
preview_menu = EDITOR.preview_get
