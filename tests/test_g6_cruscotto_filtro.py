"""Con una ricerca o un filtro, i numeri del cruscotto dicono che contano solo i lotti trovati."""
import re

import pytest
from test_g4_accesso_vino_nuovo import mondo  # noqa: F401 - fixture condivisa
from test_g4_sola_vista import ROLES, fill, helper, whole
from test_g5_cruscotto import many

pytestmark = pytest.mark.integration
FOUND = "(solo lotti trovati)"
SENTENCE = "I numeri contano solo i lotti trovati con "


def numbers(html):
    """[(scritta, numero)] dei tre riquadri in alto."""
    return [(" ".join(text.split()), int(n)) for text, n in
            re.findall(r'(?s)<div class="dashboardStat">\s*<span>([^<]*)</span>\s*<b>(\d+)</b>', html)]


def two_wines(mondo):  # noqa: F811
    online, draft = mondo.vino(mondo.mia, "Greco Online"), mondo.vino(mondo.mia, "Fiano Bozza")
    fill(mondo, online, front=True, published=True)
    return online, draft


def expected(suffix, *values):
    return [(f"{name}{suffix}", n) for name, n in zip(("Lotti completi", "Incompleti", "Pubblicati"), values)]


@pytest.mark.parametrize("query,reason,values", [
    ("q=fiano", "questa ricerca", (0, 1, 0)), ("q=greco", "questa ricerca", (1, 0, 1)), ("q=inesistente", "questa ricerca", (0, 0, 0)),
    ("work=self", "questo filtro", (1, 1, 1)), ("work=pending", "questo filtro", (0, 0, 0)),
])
def test_the_numbers_say_they_count_only_the_lots_found(mondo, query, reason, values):  # noqa: F811
    two_wines(mondo)
    admin = mondo.persona("admin")
    mondo.db.execute("UPDATE users SET admin_active_winery_id=%s WHERE id=%s", (mondo.mia["id"], admin["id"]))
    for person in (mondo.mia["titolare"], admin):
        html = whole(mondo, person, f"/app/dashboard?{query}")
        assert numbers(html) == expected(f" {FOUND}", *values)
        assert html.count(SENTENCE + reason + ".") == 1


def test_without_a_filter_the_numbers_count_every_lot(mondo):  # noqa: F811
    two_wines(mondo)
    for path in ("/app/dashboard", "/app/dashboard?q=%20", "/app/dashboard?work=all", "/app/dashboard?work=sconosciuto"):
        html = whole(mondo, mondo.mia["titolare"], path)
        assert numbers(html) == expected("", 1, 1, 1) and "lotti trovati" not in html, path


@ROLES
def test_who_works_for_the_winery_reads_it_only_when_searching(mondo, role):  # noqa: F811
    online, draft = two_wines(mondo)
    person = helper(mondo, role, False, False, online)
    mondo.etichetta(draft, person)
    # Per queste persone il filtro «Chi lavora» non esiste: i numeri restano quelli di tutti i vini condivisi.
    html = whole(mondo, person, "/app/dashboard?work=pending")
    assert numbers(html) == expected("", 1, 1, 1) and "Togli il filtro" not in html
    html = whole(mondo, person, "/app/dashboard?q=fiano")
    assert numbers(html) == expected(f" {FOUND}", 0, 1, 0) and SENTENCE + "questa ricerca." in html


def test_with_too_many_results_the_numbers_say_both_things(mondo):  # noqa: F811
    many(mondo)
    html = whole(mondo, mondo.mia["titolare"], "/app/dashboard?q=greco")
    assert numbers(html) == expected(" (sui 200 mostrati)", 0, 200, 0)
    assert "I numeri contano solo i 200 lotti mostrati tra quelli trovati con questa ricerca." in html
