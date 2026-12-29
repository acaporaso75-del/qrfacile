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
        assert "Qui trovi" in html and not re.search("Compila ingredienti|Carica le immagini|Carica fronte e retro|Compila dati", html)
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
    assert "Carica fronte e retro" in photos and "Compila dati obbligatori" in photos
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


PHOTO, SEE_PHOTOS = "Carica la foto dell’etichetta", "Guarda le foto"
INVITES = re.compile("Completa i dati|Carica la foto|aggiungi la foto|Riparti da|Torna a correggere|Prima di pubblicare completa|Carica o sostituisci")


def fill(mondo, wine, front=False, published=False):  # noqa: F811
    w = wine["id"]
    mondo.db.execute("INSERT INTO wine_meta (wine_id, extra_ingredients) VALUES (%s,'Uva')", (w,))
    mondo.db.execute("INSERT INTO wine_allergens (wine_id, custom_text) VALUES (%s,'Solfiti')", (w,))
    mondo.db.execute("INSERT INTO wine_nutrition (wine_id, energy_kj, energy_kcal) VALUES (%s,312,75)", (w,))
    mondo.db.execute("INSERT INTO wine_recycle_items (wine_id, component, product, code) VALUES (%s,'bottle','Vetro verde','GL 71')", (w,))
    if front:
        mondo.db.execute("INSERT INTO wine_assets (wine_id, kind, img_thumb, updated_at) VALUES (%s,'front','x/thumb.webp',1)", (w,))
    if published:
        mondo.db.execute("UPDATE qr_items SET status='attiva' WHERE id=%s", (wine["qr"],))


def whole(mondo, person, path="/app/dashboard"):  # noqa: F811
    answer = mondo.apre(person, path)
    assert answer.status_code == 200, answer.text
    return re.sub(r"(?s)<(style|script)\b.*?</\1>", " ", answer.text)


def suggested(html):
    """(indirizzo, testo) del pulsante nel riquadro «Passo consigliato»."""
    return re.search(r'(?s)class="dashboardNextActions">\s*<a [^>]*href="([^"]+)">([^<]+)<', html).groups()


def helper(mondo, role, edit, create, wine):  # noqa: F811
    """Con ``create`` il vino resta senza etichette, altrimenti la sua etichetta è affidata a questa persona."""
    person = mondo.persona(role)
    mondo.collega(person, mondo.mia, modifica=edit, crea=create)
    if not create:
        mondo.etichetta(wine, person, modifica=edit)
    return person


ROLES = pytest.mark.parametrize("role", ["studio", "collaborator"])
CREATE = pytest.mark.parametrize("create", [True, False], ids=["crea", "non crea"])
STATES = {  # dati salvati, passo per chi guarda, passo per chi modifica
    "dati mancanti": (None, ("compliance", LOOK), ("compliance", COMPLETE)),
    "foto mancante": ({}, ("images", SEE_PHOTOS), ("images", PHOTO)),
    "tutto pronto": ({"front": True}, ("review", "Anteprima"), ("review", "Anteprima")),
}


@pytest.mark.integration
@ROLES
@CREATE
@pytest.mark.parametrize("data,look,change", STATES.values(), ids=STATES)
def test_the_whole_dashboard_invites_to_change_only_who_can(mondo, role, create, data, look, change):  # noqa: F811
    wine = mondo.vino(mondo.mia)
    if data is not None:
        fill(mondo, wine, **data)
    base = f"/app/wine/{wine['id']}"
    viewer, editor = (helper(mondo, role, edit, create, wine) for edit in (False, True))
    seen, full = whole(mondo, viewer), whole(mondo, editor)
    assert not INVITES.search(seen), INVITES.search(seen)
    assert suggested(seen) == (f"{base}/{look[0]}", look[1])
    assert suggested(full) == (f"{base}/{change[0]}", change[1])
    # Chi modifica ha l'invito sia nel passo consigliato sia nella scheda del vino.
    if change[1] in (COMPLETE, PHOTO):
        assert full.count(f">{change[1]}</a>") == 2 and seen.count(f">{look[1]}</a>") == 2
    for person, html in ((viewer, seen), (editor, full)):
        assert mondo.apre(person, suggested(html)[0]).status_code == 200
    # Foto e dati: gli inviti dicono la stessa cosa del rispettivo salvataggio.
    for person, allowed in ((viewer, False), (editor, True)):
        assert mondo.invia(person, f"{base}/compliance/add-allergen", name="Uova di prova").status_code == (303 if allowed else 403)
        assert mondo.invia(person, f"{base}/images/delete", kind="back").status_code == (303 if allowed else 403)


@pytest.mark.integration
@ROLES
def test_the_suggested_step_is_about_a_wine_that_can_be_changed(mondo, role):  # noqa: F811
    person = mondo.persona(role)
    mondo.collega(person, mondo.mia, crea=False)
    mine, only_seen = mondo.vino(mondo.mia), mondo.vino(mondo.mia)
    mondo.etichetta(mine, person)
    mondo.etichetta(only_seen, person, modifica=False)
    html = whole(mondo, person)
    assert suggested(html) == (f"/app/wine/{mine['id']}/compliance", COMPLETE)
    fill(mondo, mine, front=True)
    assert suggested(whole(mondo, person)) == (f"/app/wine/{mine['id']}/review", "Anteprima")
    mondo.db.execute("UPDATE qr_items SET status='attiva' WHERE id=%s", (mine["qr"],))
    assert suggested(whole(mondo, person)) == (f"/app/wine/{only_seen['id']}/compliance", LOOK)


@pytest.mark.integration
def test_who_cannot_create_is_not_sent_to_create(mondo):  # noqa: F811
    wine = mondo.vino(mondo.mia)
    fill(mondo, wine, front=True, published=True)
    viewer = helper(mondo, "studio", False, False, wine)
    assert suggested(whole(mondo, viewer)) == (f"/e/{wine['slug']}", "Apri pagina pubblica")
    assert suggested(whole(mondo, viewer, "/app/dashboard?q=inesistente")) == ("/app/dashboard", "Vedi tutti i vini")
    creator = mondo.persona("studio")
    mondo.collega(creator, mondo.mia)
    mondo.etichetta(wine, creator)
    assert suggested(whole(mondo, creator)) == ("/app/new-wine", "Crea un nuovo lotto")


@pytest.mark.integration
@ROLES
@CREATE
def test_final_check_invites_to_correct_only_who_can(mondo, role, create):  # noqa: F811
    wine = mondo.vino(mondo.mia)
    base = f"/app/wine/{wine['id']}"
    viewer, editor = (helper(mondo, role, edit, create, wine) for edit in (False, True))
    seen = whole(mondo, viewer, f"{base}/review")
    assert not INVITES.search(seen), INVITES.search(seen)
    assert "ingredienti" in seen and "chiedilo alla cantina" in seen
    assert re.search(rf'href="{base}/compliance">Guarda i dati</a>', seen)
    for person in (editor, mondo.mia["titolare"]):
        full = whole(mondo, person, f"{base}/review")
        assert full.count(">Completa i dati</a>") == 2 and full.count(">Torna a correggere</a>") == 1
        assert "Prima di pubblicare completa" in full and LOOK not in full
