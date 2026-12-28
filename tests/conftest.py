from __future__ import annotations

import os
from urllib.parse import urlsplit

import pytest


# The application defaults to production when no environment is declared.
# Tests must opt into their non-production runtime before importing app modules.
os.environ.setdefault("APP_ENV", "test")


@pytest.fixture(scope='module')
def local_test_database_url():
    url = os.getenv("QRFACILE_TEST_DATABASE_URL", "").strip()
    if not url:
        pytest.skip("QRFACILE_TEST_DATABASE_URL non configurata")
    parsed = urlsplit(url)
    if parsed.hostname not in {"localhost", "127.0.0.1", "::1"}:
        pytest.fail("I test migrazione possono contattare soltanto PostgreSQL locale")
    if not parsed.path.lstrip("/").startswith("qrfacile_test_"):
        pytest.fail("Il database temporaneo deve iniziare con qrfacile_test_")
    return url
