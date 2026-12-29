from fastapi.testclient import TestClient

from qrfacile_app.main import app


def test_pricing_page_does_not_promise_cloud_copies():
    page = TestClient(app).get("/pricing")
    assert page.status_code == 200
    assert "Backup periodici" in page.text
    assert "copie cloud" not in page.text.lower()
