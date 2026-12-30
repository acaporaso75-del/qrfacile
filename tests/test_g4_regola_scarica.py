"""«Scarica QR» compare solo a chi può davvero scaricare (PostgreSQL)."""
from __future__ import annotations

import pytest
from psycopg.rows import dict_row
from test_ux_difetti_browser import ASK_WINERY, studio, studio_site  # noqa: F401 - fixture condivise

from qrfacile_app import export_qr_ui
from qrfacile_app.services.collaboration_access import studio_exportable_wines

pytestmark = pytest.mark.integration


@pytest.mark.parametrize("active", [True, False])
@pytest.mark.parametrize("can_view", [True, False])
@pytest.mark.parametrize("can_export", [True, False])
def test_button_and_download_follow_one_rule(studio, active, can_view, can_export):  # noqa: F811
    """Il vino 72 ha due etichette: la prima si può solo vedere, della seconda decide la prova."""
    client, db = studio
    db.execute("""INSERT INTO label_collaborators(wine_label_id,collaborator_user_id,active,can_view,can_export)
                  VALUES (93,3,%s,%s,%s)""", (active, can_view, can_export))
    allowed = active and can_view and can_export
    with db.cursor(row_factory=dict_row) as cur:
        assert (72 in studio_exportable_wines(cur, 3)) is allowed
        assert export_qr_ui._studio_can_export_wine(cur, 3, 72) is allowed
    for path in ("/studio/winery/11", "/app/dashboard"):
        text = client.get(path).text
        assert "Vino Condiviso" in text and ASK_WINERY in text
        assert ("/app/wine/72?tab=export" in text) is allowed
