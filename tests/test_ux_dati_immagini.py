"""Dati obbligatori e immagini: errori riconoscibili, nessun dato perso, parole semplici."""
import re
from io import BytesIO
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from PIL import Image
from test_wine_mandatory_data_corrections import FULL, post, site  # noqa: F401 - fixture condivisa

from qrfacile_app import (
    csrf_core,
    recycling_guidance_ui,
    recycling_validation_ui,
    wine_compliance_ui,
    wine_images_ui,
)
from qrfacile_app.services.nutrition_validation import validate_nutrition_form

PAGE = "/app/wine/71/compliance"
IMAGES = "/app/wine/71/images"
BOTTLE = {"rec_bottle_product": "Vetro verde", "rec_bottle_code": "GL 71"}
TEXTS = {"extra_ingredients": "Uva, tannini", "story_text": "Vigna alta", "public_theme": "minimal"}


@pytest.fixture
def ui(site, monkeypatch, tmp_path):  # noqa: F811
    """Le pagine nello stesso ordine dell'app vera: prima quella con la guida al riciclo."""
    _, db = site
    db.execute("ALTER TABLE wine_recycle_items ADD updated_at bigint, ADD UNIQUE (wine_id, component)")
    db.commit()
    monkeypatch.setenv("UPLOADS_DIR", str(tmp_path))
    monkeypatch.setattr(wine_images_ui, "pg", wine_compliance_ui.pg)
    app = FastAPI()
    for module in (recycling_guidance_ui, recycling_validation_ui, wine_compliance_ui, wine_images_ui):
        app.include_router(module.router)
    with TestClient(app, follow_redirects=False, headers={"origin": "http://testserver"}) as client:
        yield client, db


def said(location):
    query = parse_qs(urlsplit(location).query)
    return {key: query[key][0] for key in ("msg", "err") if key in query}


def upload(client, name, content_type, data):
    response = client.post(f"{IMAGES}/upload", data={"kind": "front"}, files={"image": (name, data, content_type)})
    assert response.status_code == 303
    return said(response.headers["location"])


def png():
    out = BytesIO()
    Image.new("RGB", (80, 80)).save(out, "PNG")
    return out.getvalue()


@pytest.mark.parametrize("path", [PAGE, IMAGES])
def test_error_is_an_alert_and_never_ok(ui, path):
    html = ui[0].get(path, params={"err": "Manca <questo>"}).text
    box = re.search(r"<div[^>]*note-err[^>]*>.*?</div>", html, re.S)
    assert box and re.search(r"role=['\"]alert['\"]", box[0])
    assert "Manca &lt;questo&gt;" in box[0] and "OK:" not in html


@pytest.mark.parametrize("path", [PAGE, IMAGES])
def test_success_is_announced_and_page_has_one_title(ui, path):
    html = ui[0].get(path, params={"msg": "Fatto"}).text
    box = re.search(r"<div[^>]*note-ok[^>]*>.*?</div>", html, re.S)
    assert box and "Fatto" in box[0] and re.search(r"role=['\"]status['\"]", box[0])
    assert len(re.findall(r"<h1\b", html)) == 1


@pytest.mark.parametrize("name,content_type,data,words", [
    ("a.heic", "image/heic", b"x" * 100, "JPG, PNG o WebP"),
    ("a.png", "image/png", b"x" * 100, "Immagine non valida"),
    ("a.png", "image/png", b"x" * (wine_images_ui.MAX_UPLOAD_BYTES + 1), "5 MB"),
    ("a.png", "image/png", b"", "vuoto"),
], ids=["heic", "finta", "troppo grande", "vuota"])
def test_refused_image_is_an_error(ui, name, content_type, data, words):
    result = upload(ui[0], name, content_type, data)
    assert "msg" not in result and words in result["err"]


def test_good_image_is_a_success(ui):
    client, _ = ui
    assert set(upload(client, "a.png", "image/png", png())) == {"msg"}
    html = client.get(IMAGES, params={"msg": "Caricato"}).text
    assert "Foto caricata." in html and 'alt="Fronte – Test"' in html


def test_images_page_does_not_offer_a_save_that_saves_nothing(ui):
    html = re.sub(r"<nav\b.*?</nav>", "", ui[0].get(IMAGES).text, flags=re.S)
    assert not re.search(r"<a[^>]*>Salva</a>", html)
    assert f'href="{PAGE}#ingredienti"' not in html
    assert re.search(r'<a[^>]*href="/app/wine/71/review"[^>]*data-images-continue', html)


@pytest.mark.parametrize("action,data", [
    ("add-ingredient", {"name": " "}),
    ("add-allergen", {"name": " "}),
    ("save", {**FULL, "energy_kj": "300", "energy_kcal": "300"}),
    ("save", {**FULL, "rec_bottle_product": "Vetro verde"}),
])
def test_refused_data_is_an_error(ui, action, data):
    result = said(post(ui[0], action, **data))
    assert set(result) == {"err"}


def test_packaging_errors_use_the_names_shown_on_the_page(ui):
    client, _ = ui
    missing = said(post(client, "save", **FULL, rec_bottle_product="Vetro verde", rec_closure_product="Sughero"))["err"]
    assert "Bottiglia, Tappo" in missing
    wrong = said(post(client, "save", **FULL, rec_bottle_product="Vetro verde", rec_bottle_code="FOR 51"))["err"]
    assert "Bottiglia" in wrong and "bottle" not in wrong


@pytest.mark.parametrize("change,words", [
    ({"sugars": "2"}, "Gli zuccheri non possono superare i carboidrati."),
    ({"saturates": "2"}, "Gli acidi grassi saturi non possono superare i grassi."),
    ({"salt": "-1"}, "Sale"),
    ({"protein": "101"}, "Proteine"),
    ({"fat": "poco"}, "Grassi"),
])
def test_every_nutrition_error_names_its_field(change, words):
    messages = [issue.message for issue in validate_nutrition_form({**FULL, **change}).errors]
    assert len(messages) == 1 and words in messages[0]


def saved(db):
    meta = db.execute("SELECT extra_ingredients, story_text FROM wine_meta WHERE wine_id=71").fetchone()
    codes = db.execute("SELECT component, code FROM wine_recycle_items WHERE wine_id=71").fetchall()
    return meta, {row["component"]: row["code"] for row in codes}


SAVED = ({"extra_ingredients": "Uva, tannini", "story_text": "Vigna alta"}, {"bottle": "GL 71"})


def test_work_done_so_far_is_saved_without_nutrition(ui):
    client, db = ui
    result = said(post(client, "save", **TEXTS, **BOTTLE))
    assert set(result) == {"msg"} and "valori nutrizionali" in result["msg"]
    assert saved(db) == SAVED
    # Un vuoto non diventa mai zero: nessuna riga, quindi la pubblicazione resta bloccata.
    assert db.execute("SELECT 1 FROM wine_nutrition").fetchall() == []


def test_incomplete_nutrition_is_refused_as_a_whole_but_the_rest_is_saved(ui):
    client, db = ui
    location = post(client, "save", **TEXTS, **BOTTLE, **{**FULL, "sugars": "", "salt": ""})
    error = said(location)["err"]
    assert "Zuccheri" in error and "Sale" in error and "Grassi" not in error
    assert location.endswith("#nutrition-sugars")
    assert saved(db) == SAVED
    assert db.execute("SELECT 1 FROM wine_nutrition").fetchall() == []


def test_blanking_saved_nutrition_keeps_it_and_says_so(ui):
    client, db = ui
    db.execute("INSERT INTO wine_nutrition VALUES (71,300,72,1,1,1,1,1,1)")
    db.commit()
    result = said(post(client, "save", **TEXTS))
    assert set(result) == {"err"}
    assert db.execute("SELECT energy_kj, salt FROM wine_nutrition").fetchall() == [{"energy_kj": 300, "salt": 1}]


def test_a_blank_can_never_reach_the_database_as_zero(ui):
    _, db = ui
    with db.cursor() as cur, pytest.raises(ValueError):
        wine_compliance_ui._upsert_nutrition(cur, 71, 300, 72, "0", "0", "", "0", "0", "0")


def test_packaging_error_does_not_store_anything(ui):
    client, db = ui
    post(client, "save", **TEXTS, **FULL, rec_bottle_product="Vetro verde")
    assert saved(db) == (None, {})


def test_same_allergen_is_not_added_twice(ui):
    client, db = ui
    for name in ("Solfiti", "solfiti", "Lupini", "lupini"):
        post(client, "add-allergen", name=name)
    assert db.execute("SELECT count(*) AS n FROM wine_allergens").fetchone()["n"] == 2
    assert "già nell'elenco" in said(post(client, "add-allergen", name="Solfiti"))["msg"]


def test_ingredient_written_by_hand_is_shown_as_present(ui):
    client, _ = ui
    post(client, "add-ingredient", name="Tannino di castagno")
    html = client.get(PAGE).text
    assert "Nessun ingrediente selezionato" not in html
    assert "Dal testo libero: <b>Tannino di castagno</b>" in html


def test_sections_are_real_tabs_and_help_sits_with_packaging(ui):
    html = ui[0].get(PAGE).text
    for tab_id in re.findall(r'aria-controls="([^"]+)"', html):
        for section in tab_id.split():
            assert f'id="{section}"' in html
    assert html.count("aria-controls=") == 4 and "tabpanel" in html
    packaging = html[html.index('id="riciclabilita"'):html.index('id="altre-opzioni"')]
    assert 'id="qrf-recycling-alert"' in packaging and "Catalogo riciclabilità" in packaging
    assert html.count('id="qrf-recycling-alert"') == html.count("Catalogo riciclabilità") == 1


def test_browser_draft_leaves_hidden_fields_to_the_server(ui):
    """Le prove con il browser verificano l'effetto; qui resta il presidio nella suite normale."""
    html = ui[0].get(PAGE).text
    assert "Array.from(form.elements)" in html and "input:not([type=hidden]),select,textarea" in html
    assert "querySelectorAll('input[name],select[name],textarea[name]')" not in html


@pytest.mark.parametrize("path", [PAGE, IMAGES])
def test_pages_use_plain_italian(ui, path):
    html = ui[0].get(path).text
    # La barra dei sette passi appartiene a guided_flow.py: qui conta il testo di queste pagine.
    main = re.sub(r"<(style|script|nav)\b.*?</\1>", "", html[html.index("<section"):html.index("</section>")], flags=re.S)
    text = re.sub(r"<[^>]+>", " ", main)
    for word in ("Preview", "Step", "Export", "Overview", "packaging", "upload"):
        assert not re.search(rf"\b{word}\b", text, re.I), word


def fill_all(db, *, status, extra="Uva", allergen=True, bottle=("Vetro verde", "GL 71"), nutrition=True):
    db.execute("INSERT INTO wine_meta(wine_id, extra_ingredients, story_text) VALUES (71,%s,'Prima')", (extra,))
    if allergen:
        db.execute("INSERT INTO wine_allergens VALUES (71,NULL,'Solfiti')")
    if nutrition:
        db.execute("INSERT INTO wine_nutrition VALUES (71,300,72,0,0,0,0,0,0)")
    if bottle:
        db.execute("INSERT INTO wine_recycle_items(wine_id,component,product,code) VALUES (71,'bottle',%s,%s)", bottle)
    db.execute("UPDATE qr_items SET status=%s WHERE id=61", (status,))
    db.commit()


def whole_form(**changes):
    return {**FULL, "extra_ingredients": "Uva", "story_text": "Dopo", "public_theme": "minimal", **BOTTLE, **changes}


REMOVALS = {
    "ingredienti": {"extra_ingredients": ""},
    "riciclabilità": {"rec_bottle_product": "", "rec_bottle_code": ""},
}
WRONG_NUTRITION = {"energy_kj": "300", "energy_kcal": "300"}


@pytest.mark.parametrize("nutrition", [{}, WRONG_NUTRITION, dict.fromkeys(FULL, "")], ids=["giusta", "errata", "vuota"])
@pytest.mark.parametrize("name", REMOVALS)
def test_published_wine_keeps_its_last_mandatory_data(ui, name, nutrition):
    client, db = ui
    fill_all(db, status="attiva")
    error = said(post(client, "save", **whole_form(**REMOVALS[name], **nutrition)))["err"]
    assert "pubblicato" in error and name in error
    assert saved(db) == ({"extra_ingredients": "Uva", "story_text": "Prima"}, {"bottle": "GL 71"})


@pytest.mark.parametrize("name", REMOVALS)
def test_draft_wine_can_still_be_emptied(ui, name):
    client, db = ui
    fill_all(db, status="bozza")
    assert set(said(post(client, "save", **whole_form(**REMOVALS[name])))) == {"msg"}


def test_published_free_text_can_go_when_the_list_has_an_ingredient(ui):
    client, db = ui
    fill_all(db, status="attiva")
    post(client, "add-ingredient", name="Uva")
    assert set(said(post(client, "save", **whole_form(extra_ingredients="")))) == {"msg"}


def test_old_incomplete_published_wine_is_corrected_one_piece_at_a_time(ui):
    client, db = ui
    fill_all(db, status="attiva", extra="", allergen=False, bottle=None, nutrition=False)
    blank = dict.fromkeys(FULL, "")
    texts = {"extra_ingredients": "", "public_theme": "minimal"}
    assert set(said(post(client, "save", **blank, **texts, story_text="Uno"))) == {"msg"}
    assert set(said(post(client, "save", **blank, **{**texts, "extra_ingredients": "Uva"}, story_text="Due"))) == {"msg"}
    assert set(said(post(client, "save", **whole_form()))) == {"msg"}
    assert saved(db) == ({"extra_ingredients": "Uva", "story_text": "Dopo"}, {"bottle": "GL 71"})


def test_old_packaging_without_code_does_not_stop_other_corrections(ui):
    client, db = ui
    fill_all(db, status="attiva", bottle=("Vetro verde", None))
    old = {"rec_bottle_product": "Vetro verde", "rec_bottle_code": ""}
    assert set(said(post(client, "save", **whole_form(**old)))) == {"msg"}
    assert saved(db)[0]["story_text"] == "Dopo"
    changed = {**old, "rec_bottle_product": "Vetro bianco"}
    assert "Bottiglia" in said(post(client, "save", **whole_form(**changed)))["err"]


def answer(client, **data):
    token = csrf_core.csrf_token_for_request(Request({"type": "http", "headers": []}))
    response = client.post(f"{PAGE}/save", data=data, headers={"x-csrf-token": token, "accept": "application/json"})
    assert response.status_code == 200
    return response.json()


def test_page_script_is_told_exactly_what_was_saved(ui):
    client, _ = ui
    whole = answer(client, **whole_form(), continue_to="review")
    assert whole["saved"] == "all" and whole["location"].startswith("/app/wine/71/review?msg=")
    part = answer(client, **whole_form(**WRONG_NUTRITION))
    assert part["saved"] == "sections" and "err" in said(part["location"])
    assert answer(client, **whole_form(rec_bottle_code=""))["saved"] == ""


def version(client):
    return re.search(r'name="form_version" value="([^"]+)"', client.get(PAGE).text)[1]


def test_a_page_left_behind_does_not_overwrite_newer_data(ui):
    client, db = ui
    old = version(client)
    assert set(said(post(client, "save", **whole_form(form_version=old)))) == {"msg"}
    error = said(post(client, "save", **whole_form(form_version=old, extra_ingredients="Altro")))["err"]
    assert "un'altra scheda" in error
    assert saved(db)[0]["extra_ingredients"] == "Uva"
    assert set(said(post(client, "save", **whole_form(form_version=version(client), extra_ingredients="Altro")))) == {"msg"}


def test_browser_draft_belongs_to_the_signed_in_user(ui):
    html = ui[0].get(PAGE).text
    assert "'qrfacile:u1:wine:71:draft'" in html and "example.invalid:wine" not in html


def test_images_page_without_script_says_what_continue_does(ui):
    html = ui[0].get(IMAGES).text
    note = re.search(r"<div[^>]*data-images-plain>(.*?)</div>", html, re.S)
    assert note and "«Continua» non salva le foto" in note[1]
    assert re.search(r"data-images-continue>Continua</a>", html)
