"""Rafforza il controllo di accesso ai file e alle pagine di servizio."""

import json
import os
import subprocess
import sys
from contextlib import nullcontext
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_label_assignment_acl import ACTORS, READERS, acl  # noqa: F401 - fixture condivisa
from test_tenant_isolation import tenants  # noqa: F401 - fixture condivisa

from qrfacile_app import uploads_routes
from qrfacile_app.services import collaboration_access, storage

FILES = ("original.png", "thumb.webp", "optimized.jpg")


@pytest.fixture(params=["mount", "fallback"])
def files_app(request, tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "get_uploads_dir", lambda: tmp_path.resolve())
    app = FastAPI()
    if request.param == "mount":
        app.mount("/uploads", uploads_routes.VersionedUploadStaticFiles(directory=tmp_path))
    else:
        app.include_router(uploads_routes.router)
    with TestClient(app, follow_redirects=False) as http:
        yield http


def statuses(http, wine_id):
    return {http.request(method, f"/uploads/wine_assets/{wine_id}/front/{name}").status_code
            for name in FILES for method in ("GET", "HEAD")}


class Rows:
    """Risponde alle query dell'app senza database."""

    def __init__(self, status, assigned):
        self.status, self.assigned, self.sql = status, assigned, ""

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def cursor(self, **kwargs):
        return self

    def execute(self, sql, params=None):
        self.sql = sql

    def fetchone(self):
        if "wine_assets" in self.sql:
            return {"winery_id": 11, "status": self.status, "img_thumb": "wine_assets/71/front/thumb.webp",
                    "img_optimized": "wine_assets/71/front/optimized.jpg"}
        if "owner_user_id" in self.sql:
            return {"wine_id": 71, "winery_id": 11, "owner_user_id": 1}
        return {"ok": 1} if self.assigned and "label_collaborators" in self.sql else None


@pytest.mark.parametrize("assigned,expected", [(False, 403), (True, 200)])
def test_draft_files_follow_the_assignment(files_app, tmp_path, monkeypatch, assigned, expected):
    folder = tmp_path / "wine_assets/71/front"
    folder.mkdir(parents=True)
    for name in FILES:
        (folder / name).write_bytes(b"synthetic")
    for mod in (uploads_routes, collaboration_access):
        monkeypatch.setattr(mod, "pg", lambda: Rows("bozza", assigned))
    monkeypatch.setattr(uploads_routes, "require_any_role", lambda *a, **k: {"id": 6, "role": "studio"})
    assert statuses(files_app, 71) == {expected}


@pytest.mark.parametrize("actor", ACTORS)
def test_wine_files_need_label_assignment(acl, files_app, monkeypatch, actor):  # noqa: F811
    _, snapshot, db, login = acl
    monkeypatch.setattr(uploads_routes, "pg", lambda: nullcontext(db))
    db.execute("""UPDATE wine_assets SET img_thumb='wine_assets/71/front/thumb.webp',
                  img_optimized='wine_assets/71/front/optimized.jpg'""")
    login(actor)
    before = snapshot()
    assert statuses(files_app, 71) == {200 if actor in READERS else 403}
    # Le immagini pubblicate restano visibili a tutti, l'originale no.
    db.execute("UPDATE qr_items SET status='attiva' WHERE id=61")
    for name in ("thumb.webp", "optimized.jpg"):
        assert files_app.get(f"/uploads/wine_assets/71/front/{name}").status_code == 200
    original = files_app.get("/uploads/wine_assets/71/front/original.png").status_code
    assert original == (200 if actor in READERS else 403)
    db.execute("UPDATE qr_items SET status='bozza' WHERE id=61")
    assert snapshot()[1] == before[1]


def test_studio_keeps_the_files_of_the_wine_it_just_created(acl, files_app, tmp_path, monkeypatch):  # noqa: F811
    _, _, db, login = acl
    monkeypatch.setattr(uploads_routes, "pg", lambda: nullcontext(db))
    db.execute("INSERT INTO qr_wines(id,winery_id,qr_item_id,wine_name) VALUES (72,11,62,'Nuovo')")
    folder = tmp_path / "wine_assets/72/front"
    folder.mkdir(parents=True)
    for name in FILES:
        (folder / name).write_bytes(b"synthetic")
    login("studio_non_assegnato")
    assert statuses(files_app, 72) == {200}
    login("studio_solo_collegato")
    assert statuses(files_app, 72) == {403}
    # Dalla prima etichetta conta soltanto l'assegnazione.
    db.execute("INSERT INTO wine_labels(id,wine_id,winery_id) VALUES (92,72,11)")
    login("studio_non_assegnato")
    assert statuses(files_app, 72) == {403}
    db.execute("""INSERT INTO label_collaborators(wine_label_id,collaborator_user_id,can_view,can_edit,active)
                  VALUES (92,6,true,false,true)""")
    assert statuses(files_app, 72) == {200}


SERVICE_PAGES = ("/docs", "/docs/oauth2-redirect", "/redoc", "/openapi.json")
PROBE = """
import json, warnings
warnings.simplefilter("ignore")
from fastapi.testclient import TestClient
from qrfacile_app import legacy_routes, main
class Empty:
    def __enter__(self): return self
    def __exit__(self, *exc): return False
    def cursor(self, **kwargs): return self
    def execute(self, *args): pass
    def fetchone(self): return None
legacy_routes.pg = Empty
http = TestClient(main.app)
print(json.dumps([[http.get(p).status_code for p in %r], len(main.app.openapi()["paths"])]))
""" % (SERVICE_PAGES,)


@pytest.mark.parametrize("environment,expected", [("production", 404), ("", 404), ("test", 200)])
def test_service_pages_depend_on_the_environment(tmp_path, environment, expected):
    env = {k: v for k, v in os.environ.items() if k not in ("ENVIRONMENT", "DATABASE_URL", "PAYPAL_MODE")}
    env.update(APP_ENV=environment, APP_ROOT=str(tmp_path), CSRF_SECRET="x" * 40)
    result = subprocess.run([sys.executable, "-c", PROBE], cwd=Path(__file__).parents[1], env=env,
                            capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr[-2000:]
    codes, paths = json.loads(result.stdout.splitlines()[-1])
    assert codes == [expected] * len(SERVICE_PAGES)
    assert paths > 70, "app.openapi() resta disponibile agli strumenti del repository"
