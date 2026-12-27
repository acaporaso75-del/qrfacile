"""Regression cases for the public sample controls and private return journey."""
import pytest
from qrfacile_app import ai_studio as studio, ai_design, ai_bindings
from qrfacile_app.showcase import gallery


@pytest.mark.parametrize("key", ai_design.SAMPLES)
def test_choices_are_distinct_and_safe(key):
    html = studio.cards(key, ai_design.sample(key), list(ai_design.STYLES)[:3])
    for n in range(3):
        assert f'href="/app/ai/{key}?choose={n}"' in html
    assert html.count('<details class="example">') == (6 if key == 'quiz' else 3)
    assert '<span class="hint">' not in html
    assert '<form' not in html and '/publish' not in html


@pytest.mark.parametrize("key", ai_design.SAMPLES)
def test_gallery_and_return_follow_release(key, monkeypatch):
    monkeypatch.setattr(ai_design, "enabled", lambda: False)
    assert not ai_design.resume_link(key)
    assert '/ai-demo/' not in gallery(key, "")
    monkeypatch.setattr(ai_design, "enabled", lambda: True)
    assert f'/app/ai/{key}?resume=1' in ai_design.resume_link(key)
    assert gallery(key, "").count('/ai-demo/') == 8


def test_vcf_is_not_a_customer_record(monkeypatch):
    monkeypatch.setattr(studio, "enabled", lambda: True)
    response = studio.example_contact()
    assert b'luca@example.invalid' in response.body
    assert response.body.endswith(b'END:VCARD\r\n')
    assert response.headers["content-disposition"].startswith("attachment")


def test_unknown_ids_cannot_become_links():
    assert ai_bindings.qr_path(None, "vcard", 7, 'a?b#c') == "/app/business-cards/a%3Fb%23c/qr.png"
