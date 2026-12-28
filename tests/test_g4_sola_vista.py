"""Dati, foto ed etichetta del vino: chi può solo guardare non trova comandi di modifica, gli altri sì."""
import re

import pytest
from test_g4_accesso_vino_nuovo import mondo  # noqa: F401 - fixture condivisa
from test_print_send_and_files import ADMIN, OWNER, STUDIO, area, mailbox  # noqa: F401 - fixture condivise

from qrfacile_app import label_media_ui, recycling_guidance_ui, recycling_validation_ui, wine_compliance_ui, wine_images_ui

DATA, PHOTOS, LABEL = "/app/wine/71/compliance", "/app/wine/71/images", "/app/label/91/image"
COLLABORATOR = (3, "collaborator")
ONLY_VIEW = "Qui puoi solo guardare: se vuoi modificare, chiedi alla cantina Cantina A il permesso di modifica."
NO_EDIT = {
    "tutta la cantina": "UPDATE studio_clients SET can_edit=false",
    "questa etichetta": "UPDATE label_collaborators SET can_edit=false",
}
CHANGES = {
    f"{DATA}/add-ingredient", f"{DATA}/add-allergen", f"{DATA}/remove-ingredient", f"{DATA}/remove-allergen",
    f"{DATA}/save", f"{PHOTOS}/upload",
}


@pytest.fixture
def pages(area, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setenv("UPLOADS_DIR", str(tmp_path))
    # Come nell'app vera: la pagina dei dati passa prima dalla guida al riciclo.
    for module in (recycling_guidance_ui, recycling_validation_ui, wine_compliance_ui, wine_images_ui, label_media_ui):
        area.client.app.include_router(module.router)
    area.db.execute("""
        CREATE TABLE ingredients_master(id bigint PRIMARY KEY, name text);
        INSERT INTO ingredients_master VALUES (4,'Uva'),(5,'Acido tartarico');
        CREATE TABLE allergens_master(id bigint PRIMARY KEY, name text);
        INSERT INTO allergens_master VALUES (7,'Latte');
        CREATE TABLE wine_assets(id bigserial PRIMARY KEY, wine_id bigint, kind text, img_original text,
            img_optimized text, img_thumb text, updated_at bigint, UNIQUE (wine_id, kind));
        ALTER TABLE wine_labels ADD label_img_original text, ADD label_img_optimized text, ADD label_img_thumb text;
    """)
    area.actor.value = STUDIO
    return area


def opened(pages, path):
    answer = pages.client.get(path)
    assert answer.status_code == 200, answer.text
    return re.sub(r"(?s)<(style|script)\b.*?</\1>", " ", answer.text)


def saved(pages):
    """Tutto ciò che le pagine dei dati, delle foto e dell'etichetta potrebbero cambiare."""
    tables = ("wine_ingredients", "wine_allergens", "wine_nutrition", "wine_meta", "wine_recycle_items", "wine_assets", "wine_labels")
    return {table: pages.db.execute(f"SELECT * FROM {table} ORDER BY 1,2").fetchall() for table in tables}


def actions(html):
    return {a for a in re.findall(r'<form\b[^>]*\baction="([^"]+)"', html) if a.startswith(("/app/wine/", "/app/label/"))}


@pytest.mark.integration
@pytest.mark.parametrize("actor", [STUDIO, COLLABORATOR], ids=["studio", "collaboratore"])
@pytest.mark.parametrize("limit", NO_EDIT.values(), ids=NO_EDIT)
def test_who_can_only_view_finds_the_data_and_no_command(pages, actor, limit):
    pages.db.execute(limit)
    pages.actor.value = actor
    for path in (DATA, PHOTOS):
        html = opened(pages, path)
        assert actions(html) == set()
        assert html.count(ONLY_VIEW) == 1
        assert "Qui trovi" in html and not re.search("Compila ingredienti|Carica le immagini", html)
        # Fuori dai riquadri disattivati non resta alcun campo da compilare.
        free = re.sub(r"(?s)<fieldset disabled\b.*?</fieldset>", " ", html)
        fields = re.findall(r"<(?:input|select|textarea)\b[^>]*>", free)
        assert [f for f in fields if 'type="hidden"' not in f] == []
    data = opened(pages, DATA)
    for saved in ('value="GL 71"', 'value="Vetro verde"', 'value="310"', "solfiti", ">storia</textarea>"):
        assert saved in data


@pytest.mark.integration
@pytest.mark.parametrize("limit", NO_EDIT.values(), ids=NO_EDIT)
def test_the_server_still_refuses_every_change(pages, limit):
    pages.db.execute(limit)
    before = saved(pages)
    for path in sorted(CHANGES | {f"{DATA}/move-ingredient", f"{PHOTOS}/delete", LABEL}):
        photo = {"files": {"image": ("a.png", b"x", "image/png")}} if path in (f"{PHOTOS}/upload", LABEL) else {}
        answer = pages.client.post(path, data={"name": "Latte", "ingredient_id": 4, "direction": "down", "kind": "front"}, **photo)
        assert answer.status_code == 403, path
    assert saved(pages) == before


@pytest.mark.integration
@pytest.mark.parametrize("actor", [OWNER, STUDIO, COLLABORATOR, ADMIN], ids=["cantina", "studio", "collaboratore", "admin"])
def test_who_can_edit_keeps_every_command(pages, actor):
    pages.actor.value = actor
    data, photos = opened(pages, DATA), opened(pages, PHOTOS)
    assert CHANGES <= actions(data) | actions(photos)
    for html in (data, photos):
        assert "Qui puoi solo guardare" not in html and "Qui trovi" not in html and "<fieldset disabled" not in html
    assert ">Salva</button>" in data and "Salva e vai al controllo" in data and "Calcola</button>" in data
    added = pages.client.post(f"{DATA}/add-allergen", data={"name": "Uova di prova"})
    assert added.status_code == 303 and "msg=" in added.headers["location"]
    assert "Rimuovi Uova di prova" in opened(pages, DATA)


@pytest.mark.integration
def test_label_photo_page_says_who_to_ask(pages):
    pages.db.execute("UPDATE label_collaborators SET can_media=false")
    html = opened(pages, LABEL)
    assert actions(html) == set() and 'type="file"' not in html
    assert "Per caricare immagini serve il permesso sui media." in html
    assert "Chiedilo alla cantina Cantina A." in html
    pages.db.execute("UPDATE label_collaborators SET can_media=true")
    html = opened(pages, LABEL)
    assert actions(html) == {LABEL} and "Chiedilo alla cantina" not in html


# ---------------------------------------------------------------- cruscotto

COMPLETE, LOOK = "Completa i dati obbligatori", "Guarda i dati"


@pytest.mark.integration
@pytest.mark.parametrize("role", ["studio", "collaborator"])
@pytest.mark.parametrize("general,create,label,allowed", [
    (False, True, None, False), (True, True, None, True), (False, False, True, False), (True, False, False, False), (True, False, True, True),
], ids=["crea ma non modifica", "crea e modifica", "cantina in sola vista", "etichetta in sola vista", "etichetta da modificare"])
def test_dashboard_card_offers_to_complete_only_to_who_can_edit(mondo, role, general, create, label, allowed):  # noqa: F811
    person, wine = mondo.persona(role), mondo.vino(mondo.mia)
    mondo.collega(person, mondo.mia, modifica=general, crea=create)
    if label is not None:
        mondo.etichetta(wine, person, modifica=label)
    html = mondo.apre(person, "/app/dashboard").text
    card = re.search(rf'(?s)<article id="wine-{wine["id"]}".*?</article>', html)[0]
    page = f"/app/wine/{wine['id']}/compliance"
    links = re.findall(r'<a class="btn[^"]*" href="([^"]+)">([^<]+)</a>', card)
    assert ((page, COMPLETE) in links, (page, LOOK) in links) == (allowed, not allowed)
    # Il pulsante dice la verità: la pagina si apre a entrambi, la modifica riesce solo a chi vede «Completa».
    assert mondo.apre(person, page).status_code == 200
    assert mondo.invia(person, f"{page}/add-allergen", name="Uova di prova").status_code == (303 if allowed else 403)


@pytest.mark.integration
def test_dashboard_card_of_the_winery_does_not_change(mondo):  # noqa: F811
    mondo.vino(mondo.mia)
    html = mondo.apre(mondo.mia["titolare"], "/app/dashboard").text
    assert COMPLETE in html and LOOK not in html
