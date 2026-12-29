"""Guida del primo vino: il QR si scarica appena esiste il lotto e la foto del retro, facoltativa, non ferma il percorso."""
import re

import pytest
from test_g4_accesso_vino_nuovo import mondo  # noqa: F401 - fixture condivisa
from test_g4_sola_vista import ROLES, fill, helper, whole

from qrfacile_app.dashboard_ui import _first_wine_checklist

QR, PHOTO, PUBLISH = "Scarica il QR per la tipografia", "Foto dell’etichetta", "Controlla e pubblica"
DATA = {"ingredient_count": 1, "allergen_count": 1, "nutrition_ok": True, "recycle_count": 1}


def row(**values):
    return {"wine_id": 9, "wine_name": "Aglianico", "status": "bozza", "slug": "ABC", **values}


def steps(html):
    """Per ogni passo della guida: indirizzo del collegamento (None se è solo testo) e stato scritto sotto."""
    found = re.findall(r'<li class="firstWineStep[^"]*">.*?<b>(?:<a href="([^"]+)">)?([^<]+)(?:</a>)?</b><small>([^<]+)</small>', html)
    return {label: (href or None, state) for href, label, state in found}


@pytest.mark.parametrize("role", ["winery", "admin"])
@pytest.mark.parametrize("values", [{}, DATA, {**DATA, "front_thumb": "a", "back_thumb": "b"}], ids=["vuoto", "dati", "foto"])
def test_the_qr_step_is_a_link_as_soon_as_the_lot_exists(role, values):
    assert steps(_first_wine_checklist([row(**values)], 1, role))[QR] == ("/app/wine/9/export", "Puoi farlo già ora")


@pytest.mark.parametrize("rows,masters", [([], 0), ([], 1), ([row(slug="")], 1), ([row(slug=None)], 1)],
                         ids=["niente", "solo il vino", "codice vuoto", "senza codice"])
def test_without_a_qr_the_step_stays_plain_text(rows, masters):
    html = _first_wine_checklist(rows, masters, "winery")
    assert steps(html)[QR] == (None, "Dopo") and "/export" not in html


def test_the_optional_back_photo_does_not_stop_the_guide():
    html = _first_wine_checklist([row(**DATA, front_thumb="a")], 1, "winery")
    assert steps(html)[PHOTO] == (None, "Fatto")
    assert steps(html)[PUBLISH] == ("/app/wine/9/review", "Da fare adesso")
    assert f'href="/app/wine/9/review">Continua: {PUBLISH}</a>' in html


@pytest.mark.parametrize("photos", [{}, {"back_thumb": "b"}], ids=["nessuna", "solo il retro"])
def test_the_front_photo_is_still_asked(photos):
    found = steps(_first_wine_checklist([row(**DATA, **photos)], 1, "winery"))
    assert found[PHOTO] == ("/app/wine/9/images", "Da fare adesso") and found[PUBLISH] == (None, "Dopo")


@pytest.mark.integration
@pytest.mark.parametrize("who", ["cantina", "admin"])
@pytest.mark.parametrize("complete", [False, True], ids=["bozza vuota", "dati e fronte"])
def test_who_finds_the_link_really_downloads_the_qr(mondo, who, complete):  # noqa: F811
    wine, person = mondo.vino(mondo.mia), mondo.mia["titolare"]
    if complete:
        fill(mondo, wine, front=True)
    if who == "admin":
        person = mondo.persona("admin")
        mondo.db.execute("UPDATE users SET admin_active_winery_id=%s WHERE id=%s", (mondo.mia["id"], person["id"]))
    href, _state = steps(whole(mondo, person))[QR]
    assert href == f"/app/wine/{wine['id']}/export"
    page = whole(mondo, person, href)
    file = re.search(r'href="([^"]+/export/file\?preset=a4_pdf[^"]*)"', page)[1].replace("&amp;", "&")
    answer = mondo.apre(person, file)
    assert answer.status_code == 200 and answer.content.startswith(b"%PDF")
    if complete:
        assert steps(whole(mondo, person))[PUBLISH][0] == f"/app/wine/{wine['id']}/review"


@pytest.mark.integration
def test_the_guide_never_points_to_the_wine_of_someone_else(mondo):  # noqa: F811
    wine = mondo.vino(mondo.mia)
    admin = mondo.persona("admin")
    mondo.db.execute("UPDATE users SET admin_active_winery_id=%s WHERE id=%s", (mondo.altra["id"], admin["id"]))
    for person in (mondo.altra["titolare"], admin):
        html = whole(mondo, person)
        assert steps(html)[QR] == (None, "Dopo") and f"/app/wine/{wine['id']}" not in html
        assert mondo.apre(person, f"/app/wine/{wine['id']}/export").status_code == 403


@pytest.mark.integration
@ROLES
def test_who_works_for_the_winery_gets_no_new_link_to_the_qr(mondo, role):  # noqa: F811
    wine = mondo.vino(mondo.mia)
    person = helper(mondo, role, True, False, wine)
    html = whole(mondo, person)
    assert steps(html) == {} and f"/app/wine/{wine['id']}/export" not in html
    assert mondo.apre(person, f"/app/wine/{wine['id']}/export").status_code == 403
