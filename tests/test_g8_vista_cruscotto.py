"""Cruscotto, testata e Area Studio: parole giuste per chi guarda, foto del retro facoltativa e nessun invito a registrarsi a chi è entrato."""
import re

import pytest
from starlette.requests import Request
from test_accessibility_fixes import _ratio
from test_g4_accesso_vino_nuovo import mondo  # noqa: F401 - fixture condivisa
from test_g4_sola_vista import ROLES, fill, helper, suggested, whole
from tests.test_g6_sito_accesso import AREA, AREE, browser, stato, utente  # noqa: F401 - fixture compresa

from qrfacile_app import dashboard_ui, ui_shell
from qrfacile_app.auth_core import COOKIE
from qrfacile_app.services.invitations import create_invitation

COMPLETE = {
    "wine_id": 3, "wine_name": "Falanghina", "winery_name": "Cantina", "slug": "S1", "status": "bozza", "ingredient_count": 1,
    "allergen_count": 1, "nutrition_ok": True, "recycle_count": 4, "front_thumb": "f.webp", "back_thumb": "",
}
NAME = {"studio": "Studio grafico", "collaborator": "Collaboratore"}


def words(html):
    html = re.sub(r"(?s)<(style|script)\b.*?</\1>", " ", html)
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


# ---------------------------------------------------------------- foto: fronte necessario, retro facoltativo


@pytest.mark.parametrize("status", ["bozza", "attiva"])
def test_the_front_photo_is_enough(status):
    row = {**COMPLETE, "status": status}
    assert dashboard_ui._lot_flags(row)["images"] is True
    assert "✓ Immagini" in words(dashboard_ui._checks_html(row))
    assert "Immagini completo" in words(dashboard_ui._onboarding_html([row], "winery"))
    badge = words(dashboard_ui._compliance_badge_html(row))
    assert "Dati obbligatori completi" in badge and "Facoltativo: aggiungi la foto del retro" in badge


@pytest.mark.parametrize("back", ["", "b.webp"], ids=["nessuna foto", "solo il retro"])
def test_without_the_front_photo_the_wine_is_still_incomplete(back):
    row = {**COMPLETE, "front_thumb": "", "back_thumb": back}
    assert dashboard_ui._lot_flags(row)["images"] is False
    assert "! Immagini" in words(dashboard_ui._checks_html(row))
    assert "Immagini 0/1 lotti" in words(dashboard_ui._onboarding_html([row], "winery"))
    counts = dashboard_ui._dashboard_counts([row])
    assert (counts["complete"], counts["incomplete"]) == (0, 1)
    badge = words(dashboard_ui._compliance_badge_html(row))
    assert "Quasi completo Manca: foto del fronte" in badge and "retro" not in badge
    assert dashboard_ui._next_step([row], "winery")[0] == "Carica la foto dell’etichetta"


# ---------------------------------------------------------------- parole e colori del cruscotto


@pytest.mark.parametrize("role", ["winery", "studio", "admin"])
def test_with_every_wine_online_the_button_says_what_it_opens(role):
    label, text, href = dashboard_ui._next_step([{**COMPLETE, "status": "attiva"}], role)
    assert (label, href) == ("Crea un nuovo lotto", "/app/new-wine") and "I tuoi vini sono online." in text


@pytest.mark.integration
def test_the_dashboard_speaks_plain_italian(mondo):  # noqa: F811
    wine, owner = mondo.vino(mondo.mia), mondo.mia["titolare"]
    html = whole(mondo, owner, "/app/dashboard?view=full")
    shown = words(html) + " ".join(re.findall(r'(?:placeholder|alt|aria-label)="([^"]*)"', html))
    shown += words(whole(mondo, owner, "/app/dashboard?q=inesistente"))
    for word in ("Preview", "slug", "Wine", "tecnica"):
        assert not re.search(rf"\b{word}\b", shown, re.I), word
    assert f'<a class="btn" href="/preview/{wine["slug"]}" target="_blank">Anteprima della pagina</a>' in html


@pytest.mark.integration
def test_white_text_on_the_status_circles_is_readable(mondo):  # noqa: F811
    mondo.vino(mondo.mia)
    css = mondo.apre(mondo.mia["titolare"], "/app/dashboard?view=full").text
    for selector in (".dashboardOnboardingCheck span", ".dashboardOnboardingCheck.ok span", ".dashboardMiniCheck.ok b", ".dashboardMiniCheck.ko b"):
        rule = re.search(rf"(?m)^\s*{re.escape(selector)} \{{([^}}]*)\}}", css)[1]
        assert _ratio("#ffffff", re.search(r"background:(#[0-9a-f]{6})", rule)[1]) >= 4.5, selector


# ---------------------------------------------------------------- collaboratore


def side_role(html):
    return re.search(r'<div class="sidebarUserRole">([^<]*)</div>', html)[1]


@pytest.mark.integration
@ROLES
def test_the_menu_and_the_empty_dashboard_name_the_real_role(mondo, role):  # noqa: F811
    person = mondo.persona(role)
    html = whole(mondo, person)
    assert side_role(html) == NAME[role]
    page = words(html[html.index("<main"):])
    assert "Inizia collegando una cantina" in page and NAME[role] in page
    if role == "collaborator":
        assert not re.search("Studio grafico|account Studio|tuo studio|tra Studio e", page)
    for path in ("/studio", "/app/start", "/app/new-wine-master"):
        assert side_role(whole(mondo, person, path)) == NAME[role], path


@pytest.mark.integration
def test_the_name_of_the_role_gives_no_permission(mondo):  # noqa: F811
    wine = mondo.vino(mondo.mia)
    menus, answers = [], []
    for role in NAME:
        person = helper(mondo, role, False, False, wine)
        menus.append(re.findall(r'<a href="([^"]+)" class="navItem">', whole(mondo, person)))
        answers.append([mondo.apre(person, path).status_code for path in (f"/app/wine/{wine['id']}", "/admin", "/app/winery/settings")])
    assert menus[0] == menus[1] and answers[0] == answers[1] and answers[0][1:] == [403, 403]


@pytest.mark.integration
@ROLES
def test_without_a_winery_the_new_label_page_says_what_to_do(mondo, role):  # noqa: F811
    person = mondo.persona(role)
    html = whole(mondo, person, "/app/new-wine-master")
    main = html[html.index("<main"):]
    assert "Nessuna cantina disponibile" in main and "Chiedi alla cantina di invitarti." in main
    assert '<a class="btn btn-primary" href="/studio"' in main and "Vai ad Area Studio" in main
    assert "Errore" not in main and "<form" not in main.replace('<form class="logoutForm"', "")
    assert mondo.apre(person, "/studio").status_code == 200


# ---------------------------------------------------------------- Area Studio


@pytest.mark.integration
@ROLES
def test_the_labels_of_a_winery_are_described_in_italian(mondo, role):  # noqa: F811
    wine = mondo.vino(mondo.mia)
    person = helper(mondo, role, True, False, wine)
    html = whole(mondo, person, f"/studio/winery/{mondo.mia['id']}")
    pills = re.findall(r"<span class='pill[^']*'>([^<]*)</span>", html[html.index('class="studioLabelGrid"'):])
    assert pills == ["Fronte", "Lingua: italiano", "Bozza"]


@pytest.mark.integration
def test_every_value_of_a_recent_invitation_has_its_name(mondo):  # noqa: F811
    person = mondo.persona("studio")
    create_invitation(invite_type="winery", inviter=person, recipient_email="ospite@example.invalid", winery_id=None,
                      permissions={"can_view": True})
    html = whole(mondo, person, "/studio")
    row = re.search(r"(?s)<tr role=\"row\">(.*?)</tr>", html[html.index("<tbody"):])[1]
    assert re.findall(r'data-label="([^"]*)"', row) == ["Email cantina", "Stato", "Creato", "Scadenza", "Azioni"]
    assert "ospite@example.invalid" in row and "Reinvia" in row


# ---------------------------------------------------------------- testata delle pagine pubbliche

REGISTER = re.compile(r"/login|/register-|Accedi|Registrati")


def request(session=""):
    headers = [(b"cookie", f"{COOKIE}={session}".encode())] if session else []
    return Request({"type": "http", "method": "GET", "path": "/", "query_string": b"", "headers": headers, "state": {}})


def header(**options):
    html = ui_shell.page_public(title="T", subtitle="S", body_html="<p>corpo</p>", **options)
    return html.split('class="row topbar-actions"', 1)[1].split("<main", 1)[0]


@pytest.mark.parametrize("role, area", AREE.items())
def test_who_is_signed_in_finds_only_their_area(stato, role, area):  # noqa: F811
    stato.utente = utente(role)
    top = header(request=request("buona"))
    assert re.findall(r'<a class="btn" href="([^"]*)">([^<]*)</a>', top) == [(area, AREA)]
    assert not REGISTER.search(top) and "ada@example.test" not in top


@pytest.mark.parametrize("session, exists", [("", True), ("scaduta", True), ("buona", False)], ids=["visitatore", "scaduta", "senza-utente"])
def test_a_visitor_finds_the_same_buttons_as_before(stato, session, exists):  # noqa: F811
    stato.utente = utente() if exists else None
    top = header(request=request(session))
    assert top == header()
    assert re.findall(r">([^<>]+)</a>", top) == ["Accedi", "Registrati come Cantina", "Registrati come Studio Grafico"]


def test_without_the_request_nobody_is_looked_up(stato, monkeypatch):  # noqa: F811
    from qrfacile_app import auth_core

    stato.utente = utente()
    monkeypatch.setattr(auth_core, "_session_user_id", lambda _token: pytest.fail("nessuna richiesta: non si cerca"))
    assert "Accedi" in header() and AREA not in header()


def test_the_buttons_chosen_by_the_page_stay(stato):  # noqa: F811
    stato.utente = utente()
    top = header(request=request("buona"), actions_html='<a class="btn" href="/">Home</a>')
    assert 'href="/">Home</a>' in top and AREA not in top


def test_prices_are_never_kept_by_a_cache_for_who_is_signed_in(stato):  # noqa: F811
    stato.utente = utente()
    signed, visitor = browser("buona").get("/pricing"), browser().get("/pricing")
    assert signed.headers["cache-control"] == "private, no-store" and "no-store" not in visitor.headers.get("cache-control", "")
    assert all("cookie" in answer.headers["vary"].lower() for answer in (signed, visitor))
