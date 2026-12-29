"""Le pagine mostrano un comando solo a chi il server lo permette."""
import pytest

from qrfacile_app import dashboard_ui, labels_search, wine_hub_ui
from qrfacile_app.collaboration_access_ui import _access_html
from tests.test_label_assignment_acl import acl, tenants  # noqa: F401 - fixture condivise
from tests.test_studio_privacy import ACTORS, site  # noqa: F401 - fixture condivisa

INVITE, SELF = "value='invite'", "value='self'"
STUDIOS = [{"studio_user_id": 4, "studio_name": "Ada", "company_name": "Ada", "email": "ada@example.invalid", "can_edit": True}]


@pytest.mark.integration
@pytest.mark.parametrize("actor,shown", [("cantina", True), ("admin", True), ("studio", False), ("collaboratore", False)])
def test_search_links_the_studios_page_only_to_who_can_open_it(site, actor, shown):  # noqa: F811
    client, login, _ = site
    login(*ACTORS[actor])
    answer = client.get("/app/labels/search")
    assert answer.status_code == 200
    assert ("/app/winery/settings" in answer.text) is shown


@pytest.mark.integration
@pytest.mark.parametrize("change", ["UPDATE studio_clients SET can_edit=false", "UPDATE label_collaborators SET can_edit=false"],
                         ids=["tutta la cantina", "questa etichetta"])
def test_history_offers_the_restore_only_with_the_edit_permission(acl, change):  # noqa: F811
    client, _, db, login = acl
    login("collaboratore")
    form, note = 'action="/app/label/91/rollback/1"', "chiedi alla cantina il permesso di modifica"
    before = client.get("/app/label/91/history").text
    assert form in before and note not in before
    db.execute(change)
    after = client.get("/app/label/91/history")
    assert after.status_code == 200 and "Snapshot #1" in after.text
    assert form not in after.text and note in after.text


@pytest.mark.parametrize("role,offered", [("winery", True), ("admin", False)])
def test_access_center_sends_only_the_winery_to_the_invitation(role, offered):
    label = {"label_id": 9, "label_type": "front", "language": "it"}
    html = _access_html(7, {"labels": [label], "studios": []}, role)
    assert ("#invite-studio" in html) is offered
    assert ("l’invito lo manda la cantina" in html) is not offered
    # Con uno studio collegato assegnano tutti e due.
    assert "/app/label/9/acl/assign" in _access_html(7, {"labels": [label], "studios": STUDIOS}, role)


@pytest.mark.parametrize("role,offered", [("winery", True), ("admin", False)])
def test_management_choice_offers_the_invitation_only_to_the_winery(role, offered):
    dashboard = dashboard_ui._inline_management_controls({"wine_id": 7, "winery_id": 2}, role, {7: [{"label_id": 9}]}, {2: STUDIOS})
    hub = wine_hub_ui._management_section([{"id": 9}], {}, role, 7, STUDIOS)
    for html in (dashboard, hub):
        assert SELF in html and "value='studio:4'" in html
        assert (INVITE in html) is offered


def test_assigned_can_be_a_studio_or_a_collaborator():
    row = {"label_id": 9, "label_count": 1, "assigned_count": 1, "assigned_label_count": 1, "assigned_studio_names": "Ada"}
    assert "Assegnata a: Ada" in labels_search._worker_badge_html(row, "winery")
    for role in ("winery", "studio"):
        assert "<b>Studio o collaboratore</b>" in dashboard_ui._worker_summary_html(row, role)
    assert "Assegnato a: Ada" in wine_hub_ui._management_section([{"id": 9}], {9: {"assigned": "Ada", "active_studio_user_id": 4}}, "studio", 7, [])
    assert wine_hub_ui._known_text(wine_hub_ui._NOTICES, "Studio o collaboratore assegnato al lotto") and wine_hub_ui._known_text(wine_hub_ui._ERRORS, "Studio o collaboratore non valido")
