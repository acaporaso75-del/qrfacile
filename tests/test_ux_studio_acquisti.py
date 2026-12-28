"""Area studio, inviti, acquisti, dati fiscali, moduli e aspetto comune: testi chiari e numeri giusti."""
from __future__ import annotations

import re
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest
from starlette.requests import Request
from test_accessibility_fixes import _ratio
from test_audit_invitations_database import OWNER, STUDIO, db, pending, site  # noqa: F401 - fixture condivise
from test_studio_privacy import site as privacy_site  # noqa: F401 - fixture condivisa

from qrfacile_app import billing_ui, external_qr_ui, start_ui, studio_area, ui_shell, winery_settings_ui
from qrfacile_app.modules import switches
from qrfacile_app.services import invitations

CSS = (Path(__file__).resolve().parents[1] / "static" / "app.css").read_text(encoding="utf-8")
TOKEN = re.compile(r"/app/invite/\w+/accept/([A-Za-z0-9_-]{43})")


def words(html):
    """Testo visibile, senza stili, script e marcatori."""
    html = re.sub(r"(?s)<(style|script)\b.*?</\1>", " ", html)
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


# ---------------------------------------------------------------- area studio


@pytest.fixture
def studio_home(privacy_site, monkeypatch):  # noqa: F811
    client, login, conn = privacy_site
    conn.execute("""
        ALTER TABLE wineries ADD logo_path text;
        ALTER TABLE studio_clients ADD recommended_pack text;
        ALTER TABLE studio_invites ADD token text, ADD inviter_user_id int, ADD recommended_pack text, ADD created_at bigint;
        ALTER TABLE invites ADD winery_id int, ADD invitee_email text, ADD status text, ADD invite_type text,
          ADD expires_at timestamptz;
        INSERT INTO qr_items(id,slug) VALUES (64,'terzo');
        INSERT INTO qr_wines(id,winery_id,qr_item_id,wine_name) VALUES (73,11,64,'Vino Riservato');
        INSERT INTO wine_labels VALUES (94,73,11,64,'front','it',true,0,1,null,null);
        UPDATE wine_labels SET public_enabled=true WHERE id=91;
    """)
    monkeypatch.setattr(studio_area, "pg", lambda: nullcontext(conn))
    monkeypatch.setattr(ui_shell, "_credits_for_email", lambda *a: None)
    client.app.include_router(studio_area.router)
    return client, login, conn


def metrics(html):
    block = re.search(r'(?s)<div class="studioClientMetrics">(.*?)</div>\s*</div>', html)[1]
    return {name: int(value) for name, value in re.findall(r"<span>(\w+)</span><b>(\d+)</b>", block)}


@pytest.mark.parametrize("uid,role,expected", [
    (3, "studio", {"Vini": 2, "Etichette": 2, "Pubbliche": 1, "Bozze": 1}),
    (7, "studio", {"Vini": 1, "Etichette": 1, "Pubbliche": 0, "Bozze": 1}),
    (5, "admin", {"Vini": 3, "Etichette": 4, "Pubbliche": 2, "Bozze": 2}),
])
def test_totals_match_the_labels_the_person_can_open(studio_home, uid, role, expected):
    client, login, _ = studio_home
    login(uid, role)
    page = client.get("/studio").text
    assert metrics(page) == expected
    assert re.search(rf"Etichette(?: assegnate)?: {expected['Etichette']}\b", words(page))


def test_studio_without_view_permission_sees_no_label(studio_home):
    client, login, conn = studio_home
    conn.execute("UPDATE studio_clients SET can_view=false WHERE studio_user_id=3")
    login(3, "studio")
    assert set(metrics(client.get("/studio").text).values()) == {0}
    assert "Vino Condiviso" not in client.get("/studio/winery/11").text


def test_studio_pages_speak_plain_italian(studio_home):
    client, login, _ = studio_home
    login(3, "studio")
    home, winery = client.get("/studio").text, client.get("/studio/winery/11").text
    for text in (words(home), words(winery)):
        for jargon in ("workspace", "follow-up", "winery id", "view=", "true", "no vista", "legacy", "non disponibile online"):
            assert jargon not in text.lower(), jargon
    assert "Può vedere" in home and "Può vedere" in winery
    assert "Apri cantina" in home


# ---------------------------------------------------------------- inviti


@pytest.fixture
def inviting(site, db, monkeypatch):  # noqa: F811
    client, sent, smtp = site
    db.execute("""
        ALTER TABLE wineries ADD logo_path text, ADD vat text, ADD sdi text, ADD pec text, ADD city text, ADD province text,
          ADD billing_address text, ADD billing_cap text, ADD billing_country text;
        ALTER TABLE studio_clients ADD recommended_pack text;
        ALTER TABLE studio_invites ADD recommended_pack text;
        ALTER TABLE wine_labels ADD public_enabled boolean;
        CREATE TABLE qr_wines(id bigint, winery_id bigint);
        CREATE TABLE studios(user_id bigint, company_name text);
    """)
    monkeypatch.setattr(ui_shell, "_credits_for_email", lambda *a: None)
    monkeypatch.setattr(studio_area, "require_any_role", lambda *a, **k: STUDIO)
    monkeypatch.setattr(winery_settings_ui, "require_any_role", lambda *a, **k: OWNER)
    client.app.include_router(studio_area.router)
    client.app.include_router(winery_settings_ui.router)
    return client, sent, smtp


@pytest.mark.parametrize("fail", [False, True])
def test_studio_invite_shows_the_link_once_with_the_email_outcome(inviting, db, fail):  # noqa: F811
    client, sent, smtp = inviting
    smtp.fail = fail
    answer = client.post("/studio/invite", data={"winery_email": OWNER["email"]})
    assert answer.status_code == 200 and answer.headers["cache-control"] == "no-store"
    shown = TOKEN.findall(answer.text)
    assert len(shown) == 1 and invitations.get_invitation(shown[0])["status"] == "pending"
    assert "Copia link" in answer.text
    assert ("Email non inviata" if fail else "email inviata alla cantina") in words(answer.text)
    assert "smtp" not in answer.text.lower()
    assert len(sent) == (0 if fail else 1)
    row = db.execute("SELECT last_sent_at FROM invites").fetchone()
    assert (row["last_sent_at"] is None) is fail
    listing = client.get("/studio").text
    assert shown[0] not in listing and OWNER["email"] in listing and "In attesa" in listing
    assert re.search(r'<span>Inviti in attesa</span><b>1</b>', listing)


def test_studio_sees_why_an_invite_was_refused(inviting, db):  # noqa: F811
    client, sent, _ = inviting
    db.execute("""INSERT INTO invites(token_hash,invite_type,inviter_user_id,inviter_role,invitee_email,
                  permissions_json,status,expires_at,created_at)
                  SELECT n::text,'winery',2,'studio','x@example.invalid','{}','expired',now(),now()
                  FROM generate_series(1,20) n""")
    answer = client.post("/studio/invite", data={"winery_email": OWNER["email"]})
    assert answer.status_code == 303 and answer.headers["location"].startswith("/studio?err=Troppi")
    assert sent == []


@pytest.mark.parametrize("fail", [False, True])
def test_invite_from_the_center_is_sent_by_email(inviting, fail):
    client, sent, smtp = inviting
    smtp.fail = fail
    answer = client.post("/app/invitations", data={"recipient_email": STUDIO["email"], "invite_type": "studio"})
    link = TOKEN.findall(answer.text)
    assert len(link) == 1 and "Copia link" in answer.text
    if fail:
        assert sent == [] and "Email non inviata" in words(answer.text)
    else:
        assert len(sent) == 1 and link[0] in sent[0].get_content() and "Email inviata" in words(answer.text)
        # E' il primo invito: nessun collegamento precedente da sostituire.
        assert "sostituisce" not in sent[0].get_content()


@pytest.mark.parametrize("kind", ["label", "wine"])
def test_invite_for_a_single_item_asks_which_one(inviting, db, kind):  # noqa: F811
    client, sent, _ = inviting
    answer = client.post("/app/invitations", data={"recipient_email": STUDIO["email"], "invite_type": kind})
    assert answer.status_code == 422 and "Invito non creato" in answer.text and "Indica" in answer.text
    assert sent == [] and db.execute("SELECT count(*) AS n FROM invites").fetchone()["n"] == 0


def test_center_uses_plain_words_and_dates(inviting, db):  # noqa: F811
    client, _, _ = inviting
    first = pending(db)
    db.execute("UPDATE invites SET expires_at='2027-01-31 12:00+00' WHERE id=%s", (first,))
    old = invitations.create_invitation(invite_type="collaborator", inviter=OWNER, recipient_email="c@example.invalid",
                                        winery_id=100)["id"]
    db.execute("UPDATE invites SET expires_at=now()-interval '1 day' WHERE id=%s", (old,))
    text = words(client.get("/app/invitations").text)
    assert "Studio grafico" in text and "In attesa" in text and "31/01/2027" in text
    assert "Collaboratore interno" in text and "Scaduto" in text
    for jargon in ("pending", "winery", "token", "+00", "collaborator ·"):
        assert jargon not in text, jargon


def test_received_invite_never_offers_a_dead_button(inviting, db):  # noqa: F811
    client, _, _ = inviting
    made = invitations.create_invitation(invite_type="winery", inviter=STUDIO, recipient_email=OWNER["email"], winery_id=None)
    before = client.get("/app/invitations").text
    assert "/app/invite/resume" not in before and "apri il link che hai ricevuto" in words(before)
    client.get(f"/app/invite/winery/accept/{made['raw_token']}")
    after = client.get("/app/invitations").text
    assert 'href=\'/app/invite/resume\'' in after


# ---------------------------------------------------------------- impostazioni cantina


FISCAL = {"name": "Cantina di prova", "vat": "12345678903", "sdi": "0000000", "pec": "", "billing_address": "Via Prova 1",
          "city": "Benevento", "billing_cap": "82100", "province": "BN", "billing_country": "IT"}


@pytest.mark.parametrize("field,value,message", [
    ("vat", "123", "La partita IVA non è valida"),
    ("name", "", "Scrivi la ragione sociale"),
    ("billing_address", " ", "Scrivi l'indirizzo"),
    ("city", "", "Scrivi la città"),
    ("billing_cap", "82", "5 cifre"),
    ("province", "Benevento", "2 lettere"),
    ("sdi", "12", "7 caratteri"),
])
def test_wrong_fiscal_data_keeps_the_form(inviting, db, field, value, message):  # noqa: F811
    client, _, _ = inviting
    answer = client.post("/app/winery/settings/fiscal", data={**FISCAL, "name": "Nome <Nuovo>", field: value})
    assert answer.status_code == 422 and "text/html" in answer.headers["content-type"]
    page = answer.text
    assert message in words(page).replace("&#x27;", "'")
    wrong = re.search(rf'<input[^>]*name="{field}"[^>]*>', page)[0]
    assert 'aria-invalid="true"' in wrong and f'aria-describedby="fiscal-{field}-err' in wrong and "autofocus" in wrong
    assert page.count('aria-invalid="true"') == 1
    if field != "name":
        assert 'value="Nome &lt;Nuovo&gt;"' in page
    if field != "billing_address":
        assert 'value="Via Prova 1"' in page
    assert db.execute("SELECT name,vat FROM wineries").fetchone() == {"name": "Cantina di prova", "vat": None}


def test_right_fiscal_data_is_saved(inviting, db):  # noqa: F811
    client, _, _ = inviting
    assert client.post("/app/winery/settings/fiscal", data=FISCAL).status_code == 303
    assert db.execute("SELECT vat,billing_cap FROM wineries").fetchone() == {"vat": "12345678903", "billing_cap": "82100"}


def test_settings_start_from_billing_data_and_warn_about_the_name(inviting):
    page = inviting[0].get("/app/winery/settings").text
    assert page.index('id="profilo-fiscale"') < page.index("wineryStudioHero") < page.index('id="invite-studio"')
    assert "Questo nome compare anche sulle etichette digitali." in words(page)
    assert "Workflow" not in words(page)


def test_settings_list_the_invites_that_are_really_pending(inviting, db):  # noqa: F811
    client, _, _ = inviting
    invite = pending(db)
    page = client.get("/app/winery/settings").text
    assert STUDIO["email"] in page and f'action="/app/invitations/{invite}/resend"' in page
    assert "Copia link ultimo invito" not in page
    db.execute("UPDATE invites SET expires_at=now()-interval '1 day'")
    assert STUDIO["email"] not in client.get("/app/winery/settings").text


# ---------------------------------------------------------------- acquisti


def request(path):
    return Request({"type": "http", "method": "GET", "scheme": "https", "path": path, "query_string": b"",
                    "headers": [(b"host", b"www.qrfacile.it")], "server": ("www.qrfacile.it", 443), "client": ("t", 1),
                    "app": SimpleNamespace(state=SimpleNamespace(app_base_url="https://www.qrfacile.it"))})


def test_purchases_page_uses_customer_words(monkeypatch):
    connection = SimpleNamespace(cursor=lambda **k: nullcontext(None), commit=lambda: None)
    monkeypatch.setattr(billing_ui, "pg", lambda: nullcontext(connection))
    monkeypatch.setattr(billing_ui, "require_any_role", lambda *a, **k: {**OWNER})
    entries = [("wine", -1, "wine_lot_create", "qr_wines", 12), ("generic", -1, "simple_qr_extra", "qr_items", 8),
               ("wine", 20, "purchase", "orders", 5), ("wine", 3, "seed", "users", 1)]
    orders = [{"pack": "start", "commercial_snapshot": None, "amount_cents": 2900, "currency": "EUR", "status": status,
               "created_at": 1} for status in ("pending", "paid", "cancelled", "sconosciuto")]
    for name, value in {
        "_cleanup_old_pending_orders": None, "_orders": orders, "_active_subscription": None, "_annual_allowances": "",
        "_recommended_pack_from_invite": "", "_balances": {"wine": 7, "generic": 4},
        "_ledger": [dict(zip(("credit_type", "delta", "reason", "ref_table", "ref_id"), e), created_at=1) for e in entries],
    }.items():
        monkeypatch.setattr(billing_ui, name, lambda *a, _v=value, **k: _v)
    text = words(billing_ui.billing(request("/app/billing")).body.decode())
    for expected in ("Crediti e acquisti", "Variazione", "Lotto n. 12", "QR n. 8", "Ordine n. 5", "Creazione QR Link",
                     "In attesa", "Pagato", "Annullato", "In verifica", "20 QR vino"):
        assert expected in text, expected
    for jargon in ("Billing", "Delta", "crediti generic", "crediti wine", "Wine credits", "qr_wines", "pending", "cancelled",
                   "users", "sconosciuto", "simple_qr_extra"):
        assert jargon.lower() not in text.lower(), jargon


def test_missing_link_credit_is_explained(privacy_site, monkeypatch):  # noqa: F811
    client, login, conn = privacy_site
    conn.execute("INSERT INTO qr_items(id,slug,qr_type,owner_user_id) SELECT 100+n,'x'||n,'external',3 FROM generate_series(1,3) n")
    monkeypatch.setattr(external_qr_ui, "pg", lambda: nullcontext(conn))
    monkeypatch.setattr(external_qr_ui, "is_enabled", lambda key: False)
    monkeypatch.setattr(ui_shell, "_credits_for_email", lambda *a: None)
    # rollback() su una connessione autocommit non fa nulla: serve solo che la risposta sia giusta.
    client.app.include_router(external_qr_ui.router)
    login(3, "studio")
    answer = client.post("/app/new-external/create", data={"target_url": "https://example.org/"},
                         headers={"origin": "http://testserver"})
    assert answer.status_code == 303 and answer.headers["location"].startswith("/app/billing?err=Hai%20usato")
    assert "generic" not in words(client.get("/app/new-external").text).lower()


# ---------------------------------------------------------------- aspetto comune


def test_keyboard_focus_is_always_visible():
    assert "outline:none" not in CSS.replace(" ", "")
    colour = re.search(r":focus-visible\{\s*outline:3px solid (#[0-9a-f]{6})", CSS)[1]
    for background in ("#ffffff", "#f5f7fb", "#ecfdf5", "#eff6ff"):
        assert _ratio(colour, background) >= 3, background


def test_links_inside_text_are_underlined():
    rule = re.search(r":is\(([^)]*)\) a[^{]*\{\s*text-decoration:underline !important", CSS)
    assert rule and {"p", "li", ".note", "label"} <= set(re.split(r",\s*", rule[1]))


def test_menu_reaches_settings_and_is_one_tap_away_on_phones():
    winery = ui_shell.page(title="T", subtitle="S", body_html="", user_email="a@b", role="winery", credits={"wine": 1})
    assert 'href="/app/winery/settings"' in winery and "Impostazioni cantina" in winery and "Dati e fatturazione" in winery
    assert 'href="#menu"' in winery and winery.count('id="menu"') == 1
    for role in ("studio", "business"):
        other = ui_shell.page(title="T", subtitle="S", body_html="", user_email="a@b", role=role, credits={"wine": 1})
        assert "/app/winery/settings" not in other


# ---------------------------------------------------------------- centro moduli


def start_page(monkeypatch, *, wine=0, generic=0, live=()):
    connection = SimpleNamespace(cursor=lambda **k: nullcontext(None))
    monkeypatch.setattr(start_ui, "pg", lambda: nullcontext(connection))
    monkeypatch.setattr(start_ui, "require_any_role", lambda *a, **k: {**OWNER})
    monkeypatch.setattr(start_ui, "_balances", lambda *a: {"wine": wine, "generic": generic})
    monkeypatch.setattr(start_ui, "modules_for", lambda user: {"wine": True, "link": False})
    monkeypatch.setattr(start_ui, "marketing_enabled", lambda: True)
    monkeypatch.setattr(switches, "is_enabled", lambda key: key in live)
    return start_ui.start(request("/app/start")).body.decode()


def test_module_page_explains_things_in_plain_words(monkeypatch):
    text = words(start_page(monkeypatch, wine=3, generic=1))
    for expected in ("Etichette del vino", "Apri i miei vini", "QR verso un tuo link", "In prova", "Gratis, in prova"):
        assert expected in text, expected
    for jargon in ("Wine Compliance", "Dashboard Wine", "Modulo tecnico", "Beta", "Crediti wine"):
        assert jargon not in text, jargon


@pytest.mark.parametrize("wine,shown", [(0, True), (2, False)])
def test_credit_hint_only_without_credits(monkeypatch, wine, shown):
    assert ("Non hai QR vino disponibili" in words(start_page(monkeypatch, wine=wine))) is shown


def test_unavailable_modules_are_grouped(monkeypatch):
    html = start_page(monkeypatch, wine=1, live=("menu",))
    coming = html.index('id="in-arrivo"')
    assert html.index("Apri Menù") < coming < html.index("Quiz e formazione")
    assert words(html).count("In arrivo") == 1
    everything = start_page(monkeypatch, wine=1, live=("menu", "quiz", "warehouse", "events"))
    assert 'id="in-arrivo"' not in everything
