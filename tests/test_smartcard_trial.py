from datetime import datetime, timezone
from unittest.mock import patch

import pytest
from fastapi import HTTPException

from qrfacile_app import smartcard_trial as trial


@pytest.mark.parametrize("active", [True, False, None])
def test_trial_boundaries(monkeypatch, active):
    monkeypatch.setenv("QRFACILE_SMARTCARD_TRIAL", "1")
    row = (
        None
        if active is None
        else {
            "active": active,
            "expires_at": datetime(2027, 3, 29, tzinfo=timezone.utc),
        }
    )
    with (
        patch.object(trial, "status", return_value=row),
        patch("qrfacile_app.business_card_ui.form_token", return_value="test-csrf"),
    ):
        if active:
            trial.require(12)
        else:
            with pytest.raises(HTTPException) as exc:
                trial.require(12)
            assert exc.value.status_code == 403
        html = trial.panel(None, 12)
        assert ("test-csrf" in html) == (active is None)
        assert ("Prova terminata" in html) == (active is False)
        assert "Nessun rinnovo automatico" in html


def test_smartcard_prices():
    html = trial.hero()
    assert all(price in html for price in ["9,90 €", "39,90 €", "69,90 €", "4,90 €"])
    assert "90 giorni" in html and "/app/business-cards#smartcard" in html
