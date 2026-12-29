"""Cruscotto, scheda e fine del percorso: ognuno trova soltanto ciò che può fare, e i numeri dicono che cosa contano."""
import re

import pytest
from test_g4_accesso_vino_nuovo import mondo  # noqa: F401 - fixture condivisa
from test_g4_sola_vista import INVITES, ROLES, fill, helper, suggested, whole

pytestmark = pytest.mark.integration
CREATE_LINKS = re.compile(r'<a [^>]*href="/app/new-wine(?:-master)?"')
CORRECT = re.compile(r"\bCompleta\b|Continua compilazione|>Gestisci<|[Cc]orregg")
MANY = 205


def buttons(html):
    """(indirizzo, testo) dei pulsanti che sono collegamenti."""
    return re.findall(r'<a class="btn[^"]*"[^>]* ?href="([^"]+)"[^>]*>\s*([^<]+?)\s*</a>', html)


def main_part(html):
    """La pagina senza il menu laterale. I pulsanti in alto usano gli apici semplici: qui diventano come gli altri."""
    return re.search(r"(?s)<main\b.*</main>", html)[0].replace("'", '"')


@ROLES
@pytest.mark.parametrize("edit", [True, False], ids=["modifica", "guarda"])
def test_only_who_can_create_finds_the_links_to_create(mondo, role, edit):  # noqa: F811
    wine = mondo.vino(mondo.mia)
    helper_without = helper(mondo, role, edit, False, wine)
    for path in ("/app/dashboard", "/app/dashboard?q=inesistente"):
        assert not CREATE_LINKS.search(main_part(whole(mondo, helper_without, path))), path
    creator = mondo.persona(role)
    mondo.collega(creator, mondo.mia, modifica=edit)
    mondo.etichetta(wine, creator, modifica=edit)
    for person in (creator, mondo.mia["titolare"]):
        html = main_part(whole(mondo, person, "/app/dashboard?view=full"))
        # In alto e nel riquadro di apertura; «Nuovo lotto» in alto (senza vini il resto resta spento).
        assert buttons(html).count(("/app/new-wine-master", "Nuova etichetta")) == 2
        assert ("/app/new-wine", "Nuovo lotto") in buttons(html)


SHARE = "La cantina deve ancora condividere un vino con te"


@ROLES
def test_without_wines_and_without_a_search_nothing_says_not_found(mondo, role):  # noqa: F811
    person = mondo.persona(role)
    mondo.collega(person, mondo.mia, crea=False)
    mondo.vino(mondo.mia)  # esiste, ma non è ancora condiviso
    html = whole(mondo, person)
    assert SHARE in html
    assert suggested(html) == ("/studio", "Vai ad Area Studio")
    for wrong in ("con questa ricerca", "Nessun risultato", "modifica la ricerca", "non ha ancora cantine collegate"):
        assert wrong not in html, wrong
    searched = whole(mondo, person, "/app/dashboard?q=inesistente")
    assert "Nessun vino trovato con questa ricerca." in searched and SHARE not in searched
    assert suggested(searched) == ("/app/dashboard", "Vedi tutti i vini")


@ROLES
def test_who_may_create_and_has_no_wines_starts_from_the_first(mondo, role):  # noqa: F811
    person = mondo.persona(role)
    mondo.collega(person, mondo.mia)
    html = whole(mondo, person)
    assert SHARE not in html and suggested(html) == ("/app/new-wine-master", "Nuova etichetta")


@ROLES
def test_without_a_winery_the_page_still_explains_how_to_connect(mondo, role):  # noqa: F811
    person = mondo.persona(role)
    for seen in (None, False):
        if seen is not None:
            mondo.collega(person, mondo.mia, vede=False)
        html = whole(mondo, person)
        assert "Inizia collegando una cantina" in html and SHARE not in html


# ---------------------------------------------------------------- più di 200 lotti


def many(mondo, how_many=MANY):  # noqa: F811
    """Tanti lotti della stessa cantina: il primo, il più vecchio, è l'unico con un nome diverso."""
    old = mondo.vino(mondo.mia, "Aglianico Antico")
    mondo.db.execute(
        """WITH qr AS (
             INSERT INTO qr_items (owner_user_id,winery_id,qr_type,status,slug,created_at,updated_at)
             SELECT %s,%s,'cantina','bozza','TANTI'||n,1,1 FROM generate_series(2,%s) n RETURNING id, slug)
           INSERT INTO qr_wines (qr_item_id,winery_id,wine_name,lot,expires_at,created_at,updated_at)
           SELECT id,%s,'Greco Tanti',slug,4000000000,1,1 FROM qr ORDER BY id""",
        (mondo.mia["titolare"]["id"], mondo.mia["id"], how_many, mondo.mia["id"]))
    return old


def cards(html):
    return [int(n) for n in re.findall(r'<article id="wine-(\d+)"', html)]


def test_older_lots_are_announced_and_the_search_finds_them(mondo):  # noqa: F811
    old, owner = many(mondo), mondo.mia["titolare"]
    html = whole(mondo, owner)
    assert len(cards(html)) == 200 and old["id"] not in cards(html)
    assert "Qui vedi i 200 lotti più recenti" in html and "Ce ne sono altri più vecchi" in html
    assert 'name="q"' in html
    # I numeri dicono su che cosa sono contati e la guida del primo vino non copre la pagina.
    assert html.count("(sui 200 mostrati)") == 3
    assert "I numeri contano solo i 200 lotti mostrati." in html
    assert "Il tuo primo vino" not in html
    for search in ("aglianico", "ANTICO", old["slug"].lower()):
        found = whole(mondo, owner, f"/app/dashboard?q={search}")
        assert cards(found) == [old["id"]] and "più recenti" not in found and "(sui " not in found
    broad = whole(mondo, owner, "/app/dashboard?q=greco")
    assert len(cards(broad)) == 200 and "Scrivi un testo più preciso" in broad


def test_exactly_200_lots_need_no_notice(mondo):  # noqa: F811
    many(mondo, 200)
    html = whole(mondo, mondo.mia["titolare"], "/app/dashboard?view=full")
    assert len(cards(html)) == 200
    assert "più recenti" not in html and "mostrati" not in html


def test_the_suggested_step_does_not_speak_for_the_hidden_lots(mondo):  # noqa: F811
    many(mondo)
    mondo.db.execute("UPDATE qr_items SET status='attiva'")
    for table, columns, values in (
        ("wine_meta", "wine_id, extra_ingredients", "id,'Uva'"), ("wine_allergens", "wine_id, custom_text", "id,'Solfiti'"),
        ("wine_nutrition", "wine_id, energy_kj, energy_kcal", "id,312,75"),
        ("wine_recycle_items", "wine_id, component, product, code", "id,'bottle','Vetro verde','GL 71'"),
    ):
        mondo.db.execute(f"INSERT INTO {table} ({columns}) SELECT {values} FROM qr_wines")
    html = whole(mondo, mondo.mia["titolare"])
    assert suggested(html) == ("/app/new-wine", "Tutto pronto")
    assert "I tuoi vini sono online" not in html and "I 200 lotti mostrati sono online" in html


# ---------------------------------------------------------------- scheda, controllo e fine per chi guarda


@ROLES
@pytest.mark.parametrize("create", [True, False], ids=["crea", "non crea"])
@pytest.mark.parametrize("data,look,change", [
    (None, ("compliance", "Guarda i dati"), "compliance#ingredienti"), ({}, ("images", "Guarda le foto"), "images"),
], ids=["dati mancanti", "foto mancante"])
def test_the_wine_page_invites_to_fill_in_only_who_can(mondo, role, create, data, look, change):  # noqa: F811
    wine = mondo.vino(mondo.mia)
    if data is not None:
        fill(mondo, wine, **data)
    base = f"/app/wine/{wine['id']}"
    viewer, editor = (helper(mondo, role, edit, create, wine) for edit in (False, True))
    seen = main_part(whole(mondo, viewer, base))
    assert "Continua compilazione" not in seen and ">Gestisci<" not in seen
    assert (f"{base}/{look[0]}", look[1]) in buttons(seen)
    assert "chi ha il permesso di modifica" in seen
    for person in (editor, mondo.mia["titolare"]):
        full = main_part(whole(mondo, person, base))
        assert (f"{base}/{change}", "Continua compilazione") in buttons(full)
        assert full.count(">Gestisci</a>") == 2 and "chi ha il permesso di modifica" not in full


@ROLES
def test_final_check_rows_are_links_only_for_who_can_correct(mondo, role):  # noqa: F811
    wine = mondo.vino(mondo.mia)
    fill(mondo, wine, front=True)
    mondo.db.execute("DELETE FROM wine_allergens")
    mondo.db.execute("UPDATE wine_recycle_items SET code='PAP 22'")
    base = f"/app/wine/{wine['id']}"
    viewer, editor = (helper(mondo, role, edit, False, wine) for edit in (False, True))
    rows = re.compile(rf'<li><a href="{base}/compliance#(\w+)"><b>([^<]+)</b>( — [^<]+)?</a></li>')
    links = rows.findall(whole(mondo, editor, f"{base}/review"))
    assert {("ingredienti", "Allergeni", "")} <= set(links) and any(detail for _, _, detail in links)
    seen = whole(mondo, viewer, f"{base}/review")
    assert not rows.search(seen) and not INVITES.search(seen)
    for _, label, detail in links:
        assert f"<li><b>{label}</b></li>" in seen
        assert not detail or detail not in seen


@ROLES
def test_last_page_asks_to_complete_only_who_can(mondo, role):  # noqa: F811
    wine = mondo.vino(mondo.mia)
    base = f"/app/wine/{wine['id']}"
    viewer, editor = (helper(mondo, role, edit, False, wine) for edit in (False, True))
    for published in (False, True):
        if published:
            mondo.db.execute("UPDATE qr_items SET status='attiva'")
        seen, full = (main_part(whole(mondo, person, f"{base}/complete")) for person in (viewer, editor))
        assert not CORRECT.search(seen), CORRECT.search(seen)
        assert "Completa" in full
        for html in (seen, full):
            assert (f"{base}/review", "Vai al controllo finale") in buttons(html)
    assert "ingredienti" in seen and "chiedilo alla cantina" in seen
