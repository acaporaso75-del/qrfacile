from starlette.requests import Request
from types import SimpleNamespace
import pytest
from qrfacile_app import landing_routes as routes


def render(key, env="staging", enabled=True, public=False):
    with pytest.MonkeyPatch.context() as m:
        m.setenv("APP_ENV",env)
        m.setenv("QRFACILE_PUBLIC_SHOWCASE", "1" if public else "0")
        for k in ("SHOWCASE","VCARD_CUSTOMERS","VCARD_PILOT","MARKETING"):
            m.setenv("QRFACILE_"+k,"1")
        m.setenv("QRFACILE_MARKETING_START","2026-01-01T10:00:00+00:00")
        m.setattr(routes.switches,"is_enabled",lambda k:enabled or k!="events")
        req=Request(dict(type="http",method="GET",scheme="https",path="/",query_string=("modulo="+key).encode(),
                         headers=[(b"host",b"example.invalid")],app=SimpleNamespace(state=SimpleNamespace(gs1_print=True))))
        return routes.home(req).body.decode()


@pytest.mark.parametrize("key",["wine","link","marketing","menu","events","vcard","warehouse","quiz"])
def test_direct(key):
    html=render(key)
    assert html.count('name="qrGallery"')==8
    assert f'aria-controls="sample-{key}" checked' in html
    assert html.count('<h1 ')==1
    assert html.count('id="moduli"')==1
    assert 'href="/guide/retroetichetta"' in html


def test_restricted():
    assert 'qrGallery' not in render("menu","production")
    assert 'qrGallery' not in render("menu",enabled=False)
    assert 'aria-controls="sample-wine" checked' in render("xxx")


@pytest.mark.parametrize("key",["menu","marketing","warehouse","events","quiz","wine","link","vcard"])
def test_direct_registration(key):
    panel = render(key).split(f'id="sample-{key}"')[1].split('</article>')[0]
    assert ('href="/register-business"' in panel) == (key != "wine")
    assert ('href="/register-winery"' in panel) == (key in {"wine","vcard"})
    assert ('href="/register-studio"' in panel) == (key=="vcard")
    assert ('href="/pricing"' in panel) == (key in {"wine","link"})
    if key not in {"wine", "link", "vcard"}:
        assert 'href="/app/start"' in panel
        assert f'href="/app/{key}"' in panel

def test_production_showcase_requires_explicit_activation_and_active_modules():
    assert 'qrGallery' in render("menu", "production", public=True)
    assert 'qrGallery' not in render("menu", "production", enabled=False, public=True)

@pytest.mark.parametrize("enabled", [False, True])
def test_wine_is_a_direct_entry_even_when_ai_is_enabled(monkeypatch, enabled):
    from qrfacile_app import ai_design, ai_studio, start_ui
    from qrfacile_app.showcase import gallery

    monkeypatch.setattr(ai_design, "enabled", lambda: enabled)
    target = 'href="/app/modules/wine/activate"'
    html = gallery("link", "")
    assert target + ' aria-label="Apri QRFacile Wine"' in html
    wine = html.split('id="sample-wine"')[1].split("</article>")[0]
    assert wine.split("<a ", 1)[1].startswith(target)
    assert ('href="/ai-demo/wine"' in wine) == enabled
    for demo in (False, True):
        assert target + '>Wine</a>' in ai_studio.page("link", "", demo).body.decode()
    tile = start_ui._tile("dashboard", "QRFacile Wine", "Lotti", "W")
    assert 'value="dashboard"' in tile and '/app/ai/wine' not in tile
