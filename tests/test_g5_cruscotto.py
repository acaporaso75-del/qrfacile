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
    assert suggested(html) == ("/app/new-wine", "Crea un nuovo lotto")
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
        # Who can only look may read what is wrong, in brackets, but not how to correct it.
        assert re.search(rf"<li><b>{label}</b>( \([^<)]+\))?</li>", seen)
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


# ---------------------------------------------------------------- filtri e ricerche


GUIDE = "Il tuo primo vino"


def owner_with_an_online_wine(mondo):  # noqa: F811
    """Un vino online gestito dalla cantina e una bozza più recente affidata a uno studio; nessun invito in attesa."""
    online, draft = mondo.vino(mondo.mia, "Greco Online"), mondo.vino(mondo.mia, "Fiano Bozza")
    fill(mondo, online, front=True, published=True)
    studio = mondo.persona("studio")
    mondo.collega(studio, mondo.mia)
    mondo.etichetta(draft, studio)
    return online, draft


@pytest.mark.parametrize("view", ["", "&view=full"], ids=["normale", "intera"])
@pytest.mark.parametrize("query,words", [("work=pending", "questo filtro"), ("q=inesistente", "questa ricerca"),
                                         ("q=greco&work=assigned", "questa ricerca")], ids=["filtro", "ricerca", "insieme"])
def test_nothing_found_keeps_the_filters_and_offers_every_wine(mondo, view, query, words):  # noqa: F811
    owner_with_an_online_wine(mondo)
    html = main_part(whole(mondo, mondo.mia["titolare"], f"/app/dashboard?{query}{view}"))
    assert cards(html) == [] and GUIDE not in html
    assert 'name="q"' in html and 'name="work"' in html
    assert suggested(html) == ("/app/dashboard", "Vedi tutti i vini")
    assert f"Nessun vino trovato con {words}." in html
    assert "Crea la prima etichetta" not in html and "Crea il primo lotto" not in html
    assert ("modifica la ricerca" in html or "Azzera ricerca" in html) == ("q=" in query)


@pytest.mark.parametrize("query", ["work=assigned", "q=fiano"], ids=["filtro", "ricerca"])
def test_only_drafts_found_do_not_bring_back_the_first_wine_guide(mondo, query):  # noqa: F811
    _, draft = owner_with_an_online_wine(mondo)
    html = whole(mondo, mondo.mia["titolare"], f"/app/dashboard?{query}")
    assert cards(html) == [draft["id"]] and GUIDE not in html and 'name="work"' in html


def test_without_filters_the_first_wine_guide_stays(mondo):  # noqa: F811
    mondo.vino(mondo.mia)
    for path in ("/app/dashboard", "/app/dashboard?work=all", "/app/dashboard?work=sconosciuto"):
        assert GUIDE in whole(mondo, mondo.mia["titolare"], path), path


@pytest.mark.parametrize("query", ["work=self", "q=greco"], ids=["filtro", "ricerca"])
def test_all_online_is_said_only_of_the_wines_shown(mondo, query):  # noqa: F811
    online, _ = owner_with_an_online_wine(mondo)
    html = whole(mondo, mondo.mia["titolare"], f"/app/dashboard?{query}")
    assert cards(html) == [online["id"]]
    assert "I tuoi vini sono online" not in html and "I vini mostrati sono online." in html


def test_viewer_searching_reads_only_about_the_wines_shown(mondo):  # noqa: F811
    wine = mondo.vino(mondo.mia, "Greco Online")
    fill(mondo, wine, front=True, published=True)
    viewer = helper(mondo, "studio", False, False, wine)
    assert "I vini che segui sono online." in whole(mondo, viewer)
    html = whole(mondo, viewer, "/app/dashboard?q=greco")
    assert "I vini che segui sono online" not in html and "I vini mostrati sono online." in html


# ---------------------------------------------------------------- testi solo per chi può


def test_the_opening_text_and_the_empty_list_fit_the_person(mondo):  # noqa: F811
    wine = mondo.vino(mondo.mia)
    viewer, start = helper(mondo, "studio", False, False, wine), "Crea prima l’etichetta/prodotto"
    assert start not in whole(mondo, viewer)
    creator = mondo.persona("studio")
    mondo.collega(creator, mondo.altra)
    html = whole(mondo, creator)
    assert start in html and "Crea il primo lotto vino" in html and "ricerca." not in html and "Azzera ricerca" not in html


@ROLES
def test_a_refused_publication_is_told_without_asking_the_viewer_to_complete(mondo, role):  # noqa: F811
    wine = mondo.vino(mondo.mia)
    viewer, editor = (helper(mondo, role, edit, False, wine) for edit in (False, True))
    path = f"/app/wine/{wine['id']}/review?err=dati_mancanti"
    seen = whole(mondo, viewer, path)
    assert "Prima di pubblicare completa" not in seen and "Pubblicazione non riuscita. Mancano: ingredienti" in seen
    assert "Pubblicazione non riuscita. Prima di pubblicare completa: ingredienti" in whole(mondo, editor, path)


# ---------------------------------------------------------------- «Nuova etichetta» con più cantine


NEW, ASK = "/app/new-wine-master", "chiedi alla cantina il permesso di creare"


def choices(html):
    menu = re.search(r'(?s)<select[^>]*name="winery_id".*?</select>', html)
    return [int(n) for n in re.findall(r"<option value='(\d+)'", menu[0])] if menu else None


def masters(mondo):  # noqa: F811
    return [(r["winery_id"], r["name"]) for r in mondo.db.execute("SELECT winery_id, name FROM wines_master ORDER BY id")]


@ROLES
def test_new_label_lists_only_the_wineries_where_one_may_create(mondo, role):  # noqa: F811
    person, third = mondo.persona(role), mondo.cantina("Cantina Terza")
    mondo.collega(person, mondo.mia, crea=False)
    mondo.collega(person, mondo.altra)
    mondo.collega(person, third, modifica=False, crea=False)
    html = whole(mondo, person, NEW)
    assert choices(html) == [mondo.altra["id"]] and "Cantina Terza" not in html and "Cantina Mia" not in html
    # Anche arrivando da una cantina in cui non si può creare.
    assert choices(whole(mondo, person, f"{NEW}?winery_id={mondo.mia['id']}")) == [mondo.altra["id"]]
    # Il server decide come prima, cantina per cantina.
    for winery, code in ((mondo.mia, 403), (third, 403), (mondo.altra, 303)):
        assert mondo.invia(person, NEW, winery_id=winery["id"], name="Vino Nuovo").status_code == code
    assert masters(mondo) == [(mondo.altra["id"], "Vino Nuovo")]
    # Con una sola cantina che permette di creare, il cruscotto offre i pulsanti.
    assert ("/app/new-wine-master", "Nuova etichetta") in buttons(main_part(whole(mondo, person)))


@ROLES
def test_new_label_explains_when_no_winery_lets_create(mondo, role):  # noqa: F811
    person = mondo.persona(role)
    for winery in (mondo.mia, mondo.altra):
        mondo.collega(person, winery, crea=False)
    html = main_part(whole(mondo, person, NEW))
    assert ASK in html and choices(html) is None and "Crea etichetta" not in html and "Crea subito un lotto" not in html
    assert mondo.invia(person, NEW, winery_id=mondo.mia["id"], name="Vino Nuovo").status_code == 403
    assert masters(mondo) == []


def test_owner_and_admin_keep_their_new_label_form(mondo):  # noqa: F811
    assert choices(whole(mondo, mondo.mia["titolare"], NEW)) == [mondo.mia["id"]]
    assert set(choices(whole(mondo, mondo.persona("admin"), NEW))) == {mondo.mia["id"], mondo.altra["id"]}
