"""Un modulo modificato e rimandato non scala crediti in più: pagina QR Link classica e modulo Link (PostgreSQL)."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from tests.test_doppio_invio import EXTERNAL, LINK, SITE, area, site  # noqa: F401 - fixture condivise

pytestmark = pytest.mark.integration
TOGETHER = pytest.mark.parametrize("together", [True, False], ids=["insieme", "di seguito"])


def quota_used(site, page, credits=5):  # noqa: F811
    """Tre QR gratuiti già creati e crediti pronti; restituisce un modulo appena aperto."""
    path, action, fields = page
    for _ in range(3):
        assert site.send(action, {**site.open(path, action), **fields}).status_code == 303
    site.credits(credits)
    return action, {**site.open(path, action), **fields}


def twice(site, action, fields, together):  # noqa: F811
    answers = site.send_twice(action, fields) if together else [site.send(action, fields) for _ in range(2)]
    assert [a.status_code for a in answers] == [303, 303]
    return [a.headers["location"] for a in answers]


@TOGETHER
def test_changed_address_sent_twice_spends_one_credit(site, together):  # noqa: F811
    action, fields = quota_used(site, EXTERNAL)
    first = site.send(action, fields).headers["location"]
    assert (site.created(), site.spent()) == (4, 1)
    changed = {**fields, "target_url": SITE + "/nuovo"}
    one, two = twice(site, action, changed, together)
    assert one == two != first
    assert (site.created(), site.spent()) == (5, 2)
    # Anche il primo modulo, rimandato, ritrova il suo QR.
    assert site.send(action, fields).headers["location"] == first
    assert (site.created(), site.spent()) == (5, 2)


def test_changed_address_later_edited_is_neither_overwritten_nor_charged(site):  # noqa: F811
    action, fields = quota_used(site, EXTERNAL)
    site.send(action, fields)
    changed = {**fields, "target_url": SITE + "/nuovo"}
    number = int(site.send(action, changed).headers["location"].split("?")[0].rsplit("/", 1)[1])
    site.sql("UPDATE qr_items SET payload=jsonb_build_object('url', %s::text) WHERE id=%s", (SITE + "/altro", number))
    before = site.created(), site.spent()
    for _ in range(2):
        assert site.send(action, changed).headers["location"].startswith("/app/new-external?err=")
    assert (site.created(), site.spent()) == before
    assert site.sql("SELECT payload FROM qr_items WHERE id=%s", (number,))[0]["payload"] == {"url": SITE + "/altro"}


@pytest.mark.parametrize("page, change", [
    (LINK, {"name": "Listino"}), (LINK, {"kind": "pdf"}), (EXTERNAL, {"target_url": SITE + "/nuovo"}),
], ids=["link-titolo", "link-tipo", "qr-link"])
def test_original_and_changed_forms_crossing_spend_one_credit_each(site, page, change):  # noqa: F811
    action, fields = quota_used(site, page)
    forms = [fields, {**fields, **change}] * 2
    start = Barrier(4)

    def one(form):
        start.wait(10)
        return site.send(action, form).headers["location"]

    with ThreadPoolExecutor(max_workers=4) as pool:
        places = list(pool.map(one, forms))
    assert places[0] == places[2] != places[1] == places[3]
    assert (site.created(), site.spent()) == (5, 2)


@TOGETHER
def test_renamed_link_and_original_form_sent_twice_spends_at_most_one_more(site, together):  # noqa: F811
    action, fields = quota_used(site, LINK)
    number = int(site.send(action, fields).headers["location"].rsplit("/", 1)[1])
    site.sql("UPDATE qr_items SET title='Estate' WHERE id=%s", (number,))
    one, two = twice(site, action, fields, together)
    assert one == two
    assert (site.created(), site.spent()) == (5, 2)
    assert site.sql("SELECT title FROM qr_items WHERE id=%s", (number,))[0]["title"] == "Estate"


@TOGETHER
@pytest.mark.parametrize("saved", [SITE, SITE + "/altro"], ids=["stesso-indirizzo", "indirizzo-cambiato"])
def test_first_form_after_saving_its_qr_spends_nothing_more(site, saved, together):  # noqa: F811
    """Creo il QR, ne salvo la destinazione, torno Indietro e rimando il primo modulo."""
    action, fields = quota_used(site, EXTERNAL)
    first = site.send(action, fields).headers["location"].split("?")[0]
    answer = site.send(first + "/target", {"target_url": saved})
    assert answer.status_code == 303 and "msg=" in answer.headers["location"]
    rows = site.sql("SELECT payload FROM qr_items ORDER BY id")
    for place in twice(site, action, fields, together):
        assert place.startswith(first + "?msg=" if saved == SITE else "/app/new-external?err=")
    assert (site.created(), site.spent()) == (4, 1)
    assert site.sql("SELECT payload FROM qr_items ORDER BY id") == rows
    # Dopo l'avviso la pagina riaperta crea davvero un altro QR.
    assert "msg=" in site.send(action, {**site.open(*EXTERNAL[:2]), **EXTERNAL[2]}).headers["location"]
    assert (site.created(), site.spent()) == (5, 2)
