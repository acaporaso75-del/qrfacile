"""First local Menu slice: fill two sections and preview them privately."""
from __future__ import annotations

import re

import pytest

from qrfacile_app.modules.content_types import CONTENT_TYPES, ContentError
from qrfacile_app.modules.content_types.restaurant_menu import RestaurantMenuType
from qrfacile_app.modules.registry import MODULES, RESERVED_PREFIXES


@pytest.fixture
def menu():
    return RestaurantMenuType()


def _form():
    return {
        "menu_title": "  Carta del giorno  ",
        "menu_s1_title": " Primi ",
        "menu_s1_d1_name": "Tagliatelle",
        "menu_s1_d1_description": "  Al pomodoro\r\nCon basilico  ",
        "menu_s1_d2_name": "Ravioli",
        "menu_s2_title": "Dolci",
        "menu_s2_d1_name": "Crostata",
    }


def test_menu_parse_preserves_section_and_dish_order(menu):
    content = menu.parse(_form(), {}, None, qr_item_id=0)
    assert content == {
        "title": "Carta del giorno",
        "sections": [
            {"title": "Primi", "dishes": [
                {"name": "Tagliatelle", "description": "Al pomodoro\nCon basilico"},
                {"name": "Ravioli", "description": ""},
            ]},
            {"title": "Dolci", "dishes": [{"name": "Crostata", "description": ""}]},
        ],
    }
    assert menu.is_complete(content)
    assert not menu.is_complete({"title": "Carta", "sections": [{"title": "Primi", "dishes": []}]})


@pytest.mark.parametrize(("updates", "message"), [
    ({"menu_title": " "}, "titolo del menù"),
    ({"menu_s1_title": ""}, "nome alla sezione 1"),
    ({"menu_s2_d1_name": ""}, "un piatto nella sezione 2"),
    ({"menu_s1_d1_name": ""}, "nome del piatto 1 della sezione 1"),
    ({"menu_s1_d1_description": "a" * 221}, "220 caratteri"),
])
def test_menu_rejects_incomplete_sections_with_a_specific_message(menu, updates, message):
    with pytest.raises(ContentError, match=message):
        menu.parse({**_form(), **updates}, {}, None, qr_item_id=0)


def test_editor_has_unique_labels_and_restores_the_saved_sections(menu):
    content = menu.parse(_form(), {}, None, qr_item_id=0)
    html = menu.editor_html(content)
    ids = re.findall(r'<(?:input|textarea)[^>]*\bid="([^"]+)"', html)
    labels = set(re.findall(r'<label for="([^"]+)"', html))
    assert len(set(ids)) == len(ids) == 1 + 6 * (2 + 12 * 7)
    assert set(ids) == labels
    assert '<details open>' in html and "Aggiungi una seconda sezione" in html
    assert 'value="Tagliatelle"' in html and 'value="Crostata"' in html
    assert "<details>" in menu.editor_html(None)


def test_private_preview_uses_shared_page_and_escapes_the_restaurant_text(menu):
    raw = {**_form(), "menu_s2_d1_description": '<b>Servita con crema</b>'}
    response = menu.draft_response(menu.parse(raw, {}, None, qr_item_id=0), return_href="/app/menu/new")
    html = response.body.decode()
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    assert response.headers["x-robots-tag"] == "noindex"
    assert "Anteprima privata. Il menù non è pubblicato." in html
    assert '<a href="/app/menu/new">Torna alla bozza</a>' in html
    assert html.index("<h1>Carta del giorno</h1>") < html.index(">Primi</h2>") < html.index(">Dolci</h2>")
    assert html.index("<h3>Tagliatelle</h3>") < html.index("<h3>Ravioli</h3>")
    assert "&lt;b&gt;Servita con crema&lt;/b&gt;" in html
    assert "<b>Servita con crema</b>" not in html and "<script" not in html
    assert 'href="/app/link/' not in html and "/segnala/" not in html


def test_prototype_does_not_add_a_link_type_or_turn_on_menu(menu):
    assert menu.key not in CONTENT_TYPES and "menu" not in MODULES
    assert "r" in RESERVED_PREFIXES


def test_menu_prices_allergens_and_english(menu):
    data = dict(_form(), menu_s1_title_en="Pasta", menu_s1_d1_price="9.5",
                menu_s1_d1_allergens="Grano e <uova>", menu_s1_d1_name_en="Fresh pasta",
                menu_s1_d1_allergens_en="Wheat and eggs")
    content = menu.parse(data, {}, None, qr_item_id=1)
    html = menu.public_response(content, slug="MENU").body.decode()
    assert "€ 9,50" in html and "Grano e &lt;uova&gt;" in html
    assert "Fresh pasta" in html and "Wheat and eggs" in html
    with pytest.raises(ContentError, match="prezzo"):
        menu.parse(dict(data, menu_s1_d1_price="-1"), {}, None, qr_item_id=1)
