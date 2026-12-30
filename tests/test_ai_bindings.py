import pytest
import psycopg
from fastapi import HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from psycopg.rows import dict_row
from qrfacile_app import ai_bindings as b


def design(i=0):
    return dict(
        id=19,
        owner_id=23,
        selected=i,
        proposals=["Atelier", "Officina", "Atelier"],
        prompt=dict(
            company="<script>alert(8)</script>",
            logo="abc",
            photo="",
            accent="#449922",
            brief="hidden secret",
        ),
    )


@pytest.mark.parametrize("key", b.SAMPLES)
def test_safe_visual(key):
    marks = {b.banner(key, design(i), {"abc": "dGVzdA=="}) for i in range(3)}
    assert len(marks) == 3
    for m in marks:
        assert "<script>" not in m and "hidden secret" not in m
        if key == "wine":
            assert "alert" not in m and "img" not in m and "href" not in m
        else:
            assert "&lt;script&gt;" in m and "data:image/webp" in m


def test_response_boundary(monkeypatch):
    monkeypatch.setattr(b, "available", lambda: True)

    def broken():
        raise RuntimeError("no service")

    monkeypatch.setattr(b, "pg", broken)
    for r in [
        HTMLResponse("missing", 404),
        RedirectResponse("https://example.org"),
        HTMLResponse("<body>ok</body>"),
    ]:
        original = (r.body, list(r.raw_headers))
        assert b.decorate(r, "link", "test") is r
        assert (r.body, r.raw_headers) == original


def test_release_guard(monkeypatch):
    for k, v in dict(
        APP_ENV="production",
        PAYPAL_MODE="live",
        QRFACILE_PLANS="1",
        APP_BASE_URL="https://qrfacile.it",
        QR_AI_MODEL="/model",
        QRFACILE_AI_RELEASE="1",
        QRFACILE_AI_BINDINGS="1",
    ).items():
        monkeypatch.setenv(k, v)
    assert b.available()
    from qrfacile_app import ai_trial

    with pytest.raises(HTTPException) as exc:
        ai_trial.resolve(None, "link", "unpublished")
    assert exc.value.status_code == 404
    monkeypatch.setenv("PAYPAL_MODE", "sandbox")
    assert not b.available()


def test_off_by_default(monkeypatch):
    for name in ("APP_ENV", "QRFACILE_PLANS", "QRFACILE_PLAN_PREVIEW", "QRFACILE_AI_RELEASE",
                 "QRFACILE_AI_STUDIO", "QRFACILE_AI_BINDINGS", "QR_AI_MODEL"):
        monkeypatch.delenv(name, raising=False)
    assert not b.enabled() and not b.available()


class PublishedPage:
    """One published page, with the given passes and no graphic applied yet."""

    def __init__(self, passes=()):
        self.passes = passes

    def execute(self, query, _params):
        self.rows = self.passes if "module_passes" in query else [dict(slug="xx", title="Pagina", design_id=None)]
        return self

    def fetchall(self):
        return list(self.rows)


@pytest.mark.parametrize("live, passes, applies", [
    (False, [], True),
    (True, [dict(sku="trial", active=True)], True),
    (True, [dict(sku="trial", active=False)], False),
    (True, [], False),
])
@pytest.mark.parametrize("key", b.SAMPLES)
def test_apply_button_depends_only_on_the_plan(monkeypatch, key, live, passes, applies):
    from qrfacile_app import ai_studio, csrf_core, module_plan_ui

    monkeypatch.setattr(b, "production", lambda: live)
    for module in (ai_studio, csrf_core, module_plan_ui):
        monkeypatch.setattr(module, "csrf_input", lambda _request: "")
    data = design()
    data["prompt"]["logo"] = ""
    html = b.controls(None, PublishedPage(passes), key, 23, data, data)
    assert html.count("Applica grafica · 1 conferma AI</button>") == applies
    assert html.count("Avvia 90 giorni gratis e continua") == (live and not passes)
    assert html.count("Consulta i piani") == (bool(passes) and not applies)
    assert html.count('href="/app/new-wine-master"') == (key == "wine")


@pytest.mark.parametrize("key", b.SAMPLES)
def test_binding_database(local_test_database_url, monkeypatch, key):
    with psycopg.connect(local_test_database_url, row_factory=dict_row) as c:
        assert c.info.dbname.startswith("qrfacile_test_")
        c.execute("""
        SET LOCAL search_path TO pg_temp;
        CREATE TEMP TABLE qr_items(id int,slug text,title text,status text,module text,qr_type text,payload jsonb,owner_user_id int);
        CREATE TEMP TABLE qr_wines(qr_item_id int,winery_id int,wine_name text);
        CREATE TEMP TABLE wineries(id int,owner_user_id int);
        CREATE TEMP TABLE business_cards(slug text,owner_user_id int,published jsonb,suspended_at timestamptz);
        CREATE TEMP TABLE marketing_campaigns(slug text,owner_id int,published jsonb,paused boolean);
        CREATE TEMP TABLE ai_page_bindings(module text,slug text,owner_id int,design_id int, primary key(module,slug));
        INSERT INTO wineries VALUES(3,23);
        INSERT INTO qr_wines VALUES(1,3,'wine');
        INSERT INTO business_cards VALUES('xx',23,'{}',NULL);
        INSERT INTO marketing_campaigns VALUES('xx',23,'{}',false);
        """)
        c.execute(
            """INSERT INTO qr_items VALUES(1,'xx','page','attiva',%s,%s,'{"type":"minipage"}',23)""",
            (key, "external" if key == "link" else key),
        )
        data = design()
        data["prompt"]["logo"] = ""
        used = []
        monkeypatch.setattr(b, "allocate", lambda *a: used.append(a[2:]) or True)

        def apply(owner, previous, intent="apply"):
            b.assign(c, owner, key, "xx", previous, data, intent)

        with pytest.raises(HTTPException):
            apply(24, 0)
        apply(23, 0)
        apply(23, 19)
        with pytest.raises(HTTPException):
            apply(23, 0)
        with pytest.raises(HTTPException):
            apply(24, 19, "remove")
        assert len(used) == 1 and used[0][0] == "ai"
        assert (
            c.execute("SELECT design_id FROM ai_page_bindings").fetchone()["design_id"]
            == 19
        )
        apply(23, 19, "remove")
        assert not c.execute("SELECT * FROM ai_page_bindings").fetchone()
        assert c.execute("SELECT slug FROM qr_items").fetchone()["slug"] == "xx"
