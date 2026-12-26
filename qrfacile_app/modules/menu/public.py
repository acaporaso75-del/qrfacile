"""QRFacile menu · public. """
from fastapi import Request
from fastapi.responses import Response

from qrfacile_app.modules.content_types.restaurant_menu import RestaurantMenuType
from qrfacile_app.modules.public import resolve_module_qr

_MENU_TYPE = RestaurantMenuType()
_MENU_TYPES = {_MENU_TYPE.key: _MENU_TYPE}


def resolve_menu_qr(request: Request, slug: str) -> Response:
    return resolve_module_qr(request, slug, module="menu", content_types=_MENU_TYPES)
