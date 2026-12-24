"""Link: the QR redirects to any http(s) address."""
from __future__ import annotations

from qrfacile_app.external_target import external_destination

from fastapi.responses import RedirectResponse, Response

from qrfacile_app.modules.content_types.base import ContentError
from qrfacile_app.ui_shell import esc

MAX_URL_LENGTH = 2000


def link_destination(url: object) -> str | None:
    # Old Link cards accepted spaces in paths. Encode them before validation.
    # An encoded space in the authority is still rejected by external_destination.
    if not isinstance(url, str) or len(url) > MAX_URL_LENGTH:
        return None
    return external_destination(url.replace(" ", "%20"))


def valid_url(url: str) -> bool:
    return link_destination(url) is not None


class LinkType:
    key = "link"
    label = "Link"

    def parse(self, form, files, previous, *, qr_item_id):
        url = (form.get("link_url") or "").strip()
        if not valid_url(url):
            raise ContentError("Inserisci un indirizzo web valido che inizi con https:// (massimo 2000 caratteri).")
        return {"url": url}

    def is_complete(self, content: dict) -> bool:
        return valid_url(content.get("url") or "")

    def public_response(self, content: dict, *, slug: str) -> Response:
        target = link_destination(content.get("url"))
        if not target:
            return Response(status_code=404, headers={"Cache-Control": "no-store"})
        return RedirectResponse(target, status_code=302, headers={"Cache-Control": "no-store",
                                "Referrer-Policy": "no-referrer", "X-Robots-Tag": "noindex, nofollow"})

    def editor_html(self, content: dict | None) -> str:
        value = esc((content or {}).get("url", ""))
        return f"""
        <label for="link-url">Indirizzo a cui porta il QR</label>
        <input id="link-url" class="input" name="link_url" value="{value}" placeholder="https://..." inputmode="url">
        <p class="p" style="font-size:14px">Il sito, la pagina Instagram, la prenotazione online: quello che vuoi.</p>
        """
