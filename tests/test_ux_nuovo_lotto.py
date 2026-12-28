"""Nuovo lotto: un invio ripetuto non crea due lotti e non consuma due QR (PostgreSQL)."""
import re
import time
from concurrent.futures import ThreadPoolExecutor
from html import unescape
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.rows import dict_row

from qrfacile_app import auth_core, premium_ui
from qrfacile_app.services import collaboration_access

WINERY = {"id": 1, "role": "winery", "email": "cantina@example.invalid"}
STUDIO = {"id": 3, "role": "studio", "email": "studio@example.invalid"}
DDL = """
CREATE TABLE users(id bigint PRIMARY KEY,email text,role text);
INSERT INTO users VALUES (1,'cantina@example.invalid','winery'),(2,'altra@example.invalid','winery'),
                         (3,'studio@example.invalid','studio');
CREATE TABLE studios(user_id bigint,company_name text);
CREATE TABLE wineries(id bigint PRIMARY KEY,name text,owner_user_id bigint);
INSERT INTO wineries VALUES (9,'Cantina test',1),(10,'Altra cantina',2);
CREATE TABLE studio_clients(studio_user_id bigint,winery_id bigint,can_view bool,can_edit bool,can_create bool,
                            created_at timestamptz DEFAULT now());
INSERT INTO studio_clients VALUES (3,9,true,true,true),(3,10,true,true,false);
CREATE TABLE wines_master(id bigint PRIMARY KEY,name text,winery_id bigint);
INSERT INTO wines_master VALUES (7,'Vino test',9),(8,'Secondo vino',9);
CREATE TABLE subscriptions(user_id bigint,winery_id bigint,status text,plan text,expires_at bigint);
CREATE TABLE orders(id bigserial PRIMARY KEY);
CREATE TABLE credit_ledger(id bigserial PRIMARY KEY,user_id bigint NOT NULL,credit_type text NOT NULL,
       delta integer NOT NULL,reason text,ref_table text,ref_id bigint,created_at bigint NOT NULL);
CREATE VIEW available_credit_ledger AS SELECT * FROM credit_ledger;
CREATE VIEW credit_balance AS SELECT user_id,credit_type,COALESCE(SUM(delta),0) AS balance
       FROM available_credit_ledger GROUP BY user_id,credit_type;
CREATE TABLE qr_items(id bigserial PRIMARY KEY,owner_user_id bigint,winery_id bigint,qr_type text,
       status text,slug text UNIQUE,title text,has_back int,public_path text,payload jsonb,
       created_at bigint,updated_at bigint);
CREATE TABLE qr_wines(id bigserial PRIMARY KEY,qr_item_id bigint REFERENCES qr_items(id),winery_id bigint,
       wine_name text,vintage text,expires_at bigint,created_at bigint,updated_at bigint,
       wine_master_id bigint,lot text,volume_ml int,alcohol text,qr_duration_years int);
CREATE TABLE wine_labels(id bigserial PRIMARY KEY,wine_id bigint REFERENCES qr_wines(id),winery_id bigint,
       qr_item_id bigint,label_type text,language text,title_override text,active bool,public_enabled bool,
       created_at bigint,updated_at bigint,created_by_user_id bigint);
CREATE TABLE label_collaborators(id bigserial PRIMARY KEY,wine_label_id bigint,collaborator_user_id bigint,role text,
       can_view bool,can_edit bool,can_media bool,can_export bool,can_publish bool,commission_rate numeric,
       active bool,created_at timestamptz,updated_at timestamptz);
CREATE UNIQUE INDEX ON label_collaborators(wine_label_id,collaborator_user_id) WHERE active;
CREATE TABLE invites(id bigint PRIMARY KEY,status text,invite_type text,label_id bigint,accepted_by_user_id bigint,
       accepted_at timestamptz,audit_metadata jsonb);
INSERT INTO invites VALUES (50,'accepted','wine',NULL,4);
CREATE TABLE invitation_grants(id bigserial PRIMARY KEY,invitation_id bigint,user_id bigint,scope_type text,
       scope_id bigint,permissions jsonb,active bool DEFAULT true,created_at timestamptz DEFAULT now(),
       UNIQUE(invitation_id,scope_type,scope_id));
"""


class Shop:
    def __init__(self, conn, app):
        self.conn, self.app, self.user = conn, app, dict(WINERY)

    def client(self):
        return TestClient(self.app, follow_redirects=False, raise_server_exceptions=False)

    def page(self, winery_id=9):
        with self.client() as http:
            response = http.get("/app/new-wine", params={"winery_id": winery_id, "wine_master_id": 7})
        assert response.status_code == 200
        return response.text

    def form(self, **changes):
        """The fields a browser would send from a freshly opened page."""
        fields = {"winery_id": "9", "wine_master_id": "7", "vintage": "2023", "lot": "L1", "volume_ml": "750",
                  "alcohol": "13", "qr_duration_years": "10"}
        for tag in re.findall(r"<input\b[^>]*type=\"hidden\"[^>]*>", self.page()):
            name = re.search(r'name="([^"]+)"', tag)
            value = re.search(r'value="([^"]*)"', tag)
            if name:
                fields[name[1]] = unescape(value[1]) if value else ""
        return {**fields, **changes}

    def send(self, fields):
        with self.client() as http:
            return http.post("/app/new-wine", data=fields)

    def credits(self, amount, user_id=1):
        self.conn.execute(
            "INSERT INTO credit_ledger(user_id,credit_type,delta,created_at) VALUES (%s,'wine',%s,1)",
            (user_id, amount),
        )

    def totals(self):
        """QR, lots, debits, balance."""
        return self.conn.execute("""
            SELECT (SELECT count(*) FROM qr_items),(SELECT count(*) FROM qr_wines),
                   (SELECT count(*) FROM credit_ledger WHERE delta<0),
                   (SELECT COALESCE(sum(delta),0) FROM credit_ledger WHERE user_id=1)
        """).fetchone()


@pytest.fixture
def shop(local_test_database_url, monkeypatch):
    url = local_test_database_url
    schema = "nuovo_lotto_" + uuid4().hex
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        conn.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema)))
        try:
            conn.execute(DDL)
            migration = Path(__file__).resolve().parents[1] / "sql/2026_annual_wine_packages.sql"
            conn.execute(migration.read_text(encoding="utf-8"))
            columns = {r[0] for r in conn.execute(
                "SELECT column_name FROM information_schema.columns WHERE table_schema=%s AND table_name='qr_wines'",
                (schema,),
            )}

            def connect():
                return psycopg.connect(url, row_factory=dict_row, options=f"-csearch_path={schema}")

            app = FastAPI()
            app.include_router(premium_ui.router)
            state = Shop(conn, app)
            for module in (auth_core, premium_ui, collaboration_access):
                monkeypatch.setattr(module, "pg", connect)
            monkeypatch.setattr(auth_core, "get_current_user", lambda request: dict(state.user))
            monkeypatch.setattr(premium_ui, "require_csrf_or_same_origin", lambda request: None)
            monkeypatch.setattr(premium_ui, "_columns", lambda cur, table: columns)
            yield state
        finally:
            conn.execute("ROLLBACK")
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


def path(response):
    return response.headers["location"].split("?")[0].split("#")[0]


# ---------------------------------------------------------------- voce 10


@pytest.mark.parametrize("credits,left", [(1, 0), (5, 4)])
def test_two_simultaneous_clicks_create_and_charge_one_lot(shop, monkeypatch, credits, left):
    shop.credits(credits)
    fields = shop.form()
    start, waited = Barrier(2), []

    def slug():
        # The first request stays inside its transaction until the second one is
        # really waiting on another connection (or 3 seconds, without protection).
        deadline = time.monotonic() + 3
        with psycopg.connect(shop.conn.info.dsn, password=shop.conn.info.password, autocommit=True) as watcher:
            while time.monotonic() < deadline:
                if watcher.execute(
                    "SELECT 1 FROM pg_locks WHERE locktype='advisory' AND NOT granted"
                ).fetchone():
                    waited.append(True)
                    break
                time.sleep(0.02)
        return uuid4().hex

    monkeypatch.setattr(premium_ui, "new_slug", slug)

    def click(_):
        start.wait(timeout=10)
        return shop.send(fields)

    with ThreadPoolExecutor(max_workers=2) as pool:
        answers = list(pool.map(click, range(2)))
    assert shop.totals() == (1, 1, 1, left)
    assert waited == [True]
    assert [a.status_code for a in answers] == [303, 303]
    (wine_id,), = shop.conn.execute("SELECT id FROM qr_wines").fetchall()
    assert {path(a) for a in answers} == {f"/app/wine/{wine_id}/compliance"}
    assert sum("msg=" in a.headers["location"] for a in answers) == 1  # only the repeated one explains


def test_repeated_submission_of_a_25_year_lot_is_charged_once(shop):
    shop.credits(4)
    fields = shop.form(qr_duration_years="25")
    first, second = shop.send(fields), shop.send(fields)
    assert shop.totals() == (1, 1, 1, 2)
    assert path(first) == path(second)


def test_two_identical_lots_made_on_purpose_stay_possible(shop):
    shop.credits(5)
    first, second = shop.send(shop.form()), shop.send(shop.form())
    assert shop.totals() == (2, 2, 2, 3)
    assert path(first) != path(second)


def test_going_back_and_changing_the_lot_creates_another_lot(shop):
    shop.credits(5)
    fields = shop.form()
    shop.send(fields)
    shop.send({**fields, "lot": "L2"})
    shop.send({**fields, "lot": "L2"})
    assert shop.totals() == (2, 2, 2, 3)
    assert shop.conn.execute("SELECT lot FROM qr_wines ORDER BY id").fetchall() == [("L1",), ("L2",)]


def test_failed_creation_can_be_retried_from_the_same_page(shop, monkeypatch):
    shop.credits(5)
    fields = shop.form()

    def broken():
        raise RuntimeError("synthetic")

    with monkeypatch.context() as patch:
        patch.setattr(premium_ui, "new_slug", broken)
        assert shop.send(fields).status_code == 500
    assert shop.totals() == (0, 0, 0, 5)
    assert shop.send(fields).status_code == 303
    assert shop.totals() == (1, 1, 1, 4)


def test_invalid_form_key_never_creates_a_lot(shop):
    shop.credits(5)
    answer = shop.send(shop.form(creation_key="x"))
    assert answer.status_code == 422 and "Controlla i dati e riprova" in answer.text
    assert shop.totals() == (0, 0, 0, 5)
    assert 'name="creation_key" value="x"' not in answer.text


def test_button_says_the_cost_and_is_locked_while_sending(shop):
    shop.credits(5)
    html = shop.page()
    assert "Crea il lotto (usa 1 QR)" in html
    assert "Creazione in corso…" in html
    assert '<option value="10" data-cost="1" selected>' in html
    assert '<option value="25" data-cost="2">' in html
    assert "spesso dopo la lettera L" in html


@pytest.mark.parametrize("volume", ["", "abc", "0", "-5", "5001", "0,75"])
def test_wrong_volume_is_explained_and_keeps_what_was_written(shop, volume):
    shop.credits(5)
    answer = shop.send(shop.form(
        volume_ml=volume, wine_master_id="8", vintage='20"><b>', lot="L77", alcohol="12,5", qr_duration_years="25"))
    assert answer.status_code == 422
    html = answer.text
    assert shop.totals() == (0, 0, 0, 5)
    assert "Scrivi il volume in ml, da 1 a 5000." in html and 'role="alert"' in html.replace("'", '"')
    assert "<option value='8' selected>" in html
    assert 'value="20&quot;&gt;&lt;b&gt;"' in html and 'value="L77"' in html and 'value="12,5"' in html
    assert '<option value="25" data-cost="2" selected>' in html
    assert "Crea il lotto (usa 2 QR)" in html
    assert re.search(r'id="wine-volume-ml"[^>]*aria-invalid="true"', html)


# ---------------------------------------------------------------- voci 11, 14, 16, 19, 23


def test_new_lot_page_does_not_offer_a_studio_choice_without_effect(shop):
    html = shop.page()
    assert "studio_work_mode" not in html and "assigned_studio_user_id" not in html
    assert "invite_studio_email" not in html
    assert "Lavori con uno studio grafico?" in html and 'href="/app/winery/settings"' in html


def test_after_creation_the_next_step_opens(shop):
    shop.credits(1)
    location = shop.send(shop.form()).headers["location"]
    (wine_id,), = shop.conn.execute("SELECT id FROM qr_wines").fetchall()
    assert location == f"/app/wine/{wine_id}/compliance#ingredienti"


def test_studio_sees_the_qr_balance_of_the_winery_that_pays(shop):
    shop.credits(4)
    shop.credits(37, user_id=3)
    shop.user = dict(STUDIO)
    html = shop.page()
    assert '<div class="newWineCreditValue">4</div>' in html
    assert "QR vino della cantina" in html
    # Without permission to create, the balance of the winery is not shown.
    html = shop.page(winery_id=10)
    assert "newWineCreditValue\">" not in html


@pytest.mark.parametrize("balance,years,text", [
    (0, "10", "La cantina non ha QR vino disponibili: chiedile di acquistarne."),
    (1, "25", "La cantina non ha abbastanza QR vino: chiedile di acquistarne."),
])
def test_studio_without_winery_qr_is_told_to_ask_the_winery(shop, balance, years, text):
    if balance:
        shop.credits(balance)
    shop.credits(37, user_id=3)
    shop.user = dict(STUDIO)
    answer = shop.send(shop.form(qr_duration_years=years, lot="L55"))
    assert answer.status_code == 409
    assert text in answer.text and 'value="L55"' in answer.text
    assert "/app/billing?err" not in answer.text
    assert shop.totals() == (0, 0, 0, balance)


def test_winery_without_qr_still_goes_to_its_purchases(shop):
    answer = shop.send(shop.form())
    assert answer.status_code == 303 and path(answer) == "/app/billing"
    assert "wine" not in answer.headers["location"]


def test_plain_words_and_accessible_headings(shop):
    shop.user = dict(STUDIO)
    lot_page = shop.page()
    with shop.client() as http:
        lot_msg = http.get("/app/new-wine", params={"winery_id": 9, "msg": "Fatto"}).text
        label_page = http.get("/app/new-label", params={"msg": "Fatto"}).text
    for html in (lot_page, label_page):
        assert "permesso di creare" in html and "<b>create</b>" not in html
        assert len(re.findall(r"<h1\b", html)) == 1
    assert "Governance" not in label_page and "Chi pubblica" in label_page
    for html in (lot_msg, label_page):
        assert re.search(r'class="note note-ok"[^>]*role="status"', html)


# ---------------------------------------------------------------- nuova etichetta: assegnazione dello studio


OTHER_STUDIO = {"id": 4, "role": "studio", "email": "altro-studio@example.invalid"}


@pytest.fixture
def labels(shop):
    """Wine 1 belongs to winery 9 and has label 1; wine 2 has no labels yet."""
    shop.conn.execute("""
        INSERT INTO users VALUES (4,'altro-studio@example.invalid','studio');
        INSERT INTO studio_clients VALUES (4,9,true,true,true);
        INSERT INTO qr_items(owner_user_id,winery_id,slug) VALUES (1,9,'uno'),(1,9,'due');
        INSERT INTO qr_wines(qr_item_id,winery_id,wine_name) VALUES (1,9,'Vino riservato'),(2,9,'Vino senza etichette');
        INSERT INTO wine_labels(wine_id,winery_id,qr_item_id,label_type,created_by_user_id) VALUES (1,9,1,'front',1);
        ALTER TABLE users ADD email_verified int;
    """)
    # The real triggers: an assignment never grants more than the winery did.
    hardening = Path(__file__).resolve().parents[1] / "sql/2026_collaboration_access_hardening.sql"
    shop.conn.execute(hardening.read_text(encoding="utf-8"))
    shop.user = dict(STUDIO)
    return shop


def assign(shop, *, edit=True, active=True, studio=3):
    shop.conn.execute("""
        INSERT INTO label_collaborators(wine_label_id,collaborator_user_id,role,can_view,can_edit,can_media,active)
        VALUES (1,%s,'studio',true,%s,%s,%s)
    """, (studio, edit, edit, active))


def label_state(shop):
    return (
        shop.conn.execute("SELECT count(*) FROM wine_labels").fetchone()[0],
        shop.conn.execute("""SELECT wine_label_id,collaborator_user_id FROM label_collaborators
                             WHERE active ORDER BY 1,2""").fetchall(),
    )


def new_label(shop, wine_id=1):
    with shop.client() as http:
        return http.post("/app/new-label/create", data={"wine_id": wine_id, "label_type": "back"})


def open_label_page(shop, wine_id=0):
    with shop.client() as http:
        return http.get("/app/new-label", params={"wine_id": wine_id})


def wait_for_blocked_request(shop, seconds=3):
    """True when another connection is really waiting for a lock."""
    deadline = time.monotonic() + seconds
    with psycopg.connect(shop.conn.info.dsn, password=shop.conn.info.password, autocommit=True) as watcher:
        while time.monotonic() < deadline:
            if watcher.execute("SELECT 1 FROM pg_locks WHERE NOT granted").fetchone():
                return True
            time.sleep(0.02)
    return False


@pytest.mark.parametrize("case", ["mai assegnato", "revocato che prova a rientrare", "sola lettura"])
def test_studio_cannot_add_a_label_to_get_into_a_wine(labels, case):
    if case == "revocato che prova a rientrare":
        assign(labels)
        labels.conn.execute("UPDATE label_collaborators SET active=FALSE")
    elif case == "sola lettura":
        assign(labels, edit=False)
    before = label_state(labels)
    assert new_label(labels).status_code == 403
    assert open_label_page(labels, 1).status_code == 403
    assert "Vino riservato" not in open_label_page(labels).text
    assert label_state(labels) == before


def test_assigned_studio_can_add_another_label(labels):
    assign(labels)
    page = open_label_page(labels, 1)
    assert page.status_code == 200 and "Vino riservato" in page.text
    assert "Vino riservato" in open_label_page(labels).text
    assert new_label(labels).status_code == 303
    assert label_state(labels) == (2, [(1, 3), (2, 3)])


@pytest.mark.parametrize("can_edit", [True, False])
def test_wine_without_labels_works_as_before(labels, can_edit):
    labels.conn.execute("UPDATE studio_clients SET can_edit=%s WHERE studio_user_id=3", (can_edit,))
    assert open_label_page(labels, 2).status_code == 200
    assert "Vino senza etichette" in open_label_page(labels).text
    assert new_label(labels, 2).status_code == 303
    assert label_state(labels) == (2, [(2, 3)])


def test_winery_can_always_add_a_label_to_its_wine(labels):
    labels.user = dict(WINERY)
    assert open_label_page(labels, 1).status_code == 200
    assert new_label(labels).status_code == 303
    assert label_state(labels)[0] == 2


def test_revocation_in_progress_wins_over_a_new_label(labels, monkeypatch):
    assign(labels)
    schema = labels.conn.execute("SELECT current_schema()").fetchone()[0]
    with psycopg.connect(labels.conn.info.dsn, password=labels.conn.info.password,
                         options=f"-csearch_path={schema}") as revoker, ThreadPoolExecutor(1) as pool:
        revoker.execute("UPDATE label_collaborators SET active=FALSE")
        request = pool.submit(new_label, labels)
        waited = wait_for_blocked_request(labels)
        revoker.commit()
        answer = request.result(timeout=20)
    assert answer.status_code == 403
    assert waited
    assert label_state(labels) == (1, [])


def test_two_studios_racing_for_the_first_label(labels, monkeypatch):
    people = {STUDIO["id"]: dict(STUDIO), OTHER_STUDIO["id"]: dict(OTHER_STUDIO)}
    monkeypatch.setattr(auth_core, "get_current_user", lambda request: people[int(request.headers["x-test-user"])])
    original = premium_ui._assign_connected_studio_to_label
    start = Barrier(2)

    def slow(*args, **kwargs):
        # Keep the first transaction open until the other request waits for it.
        wait_for_blocked_request(labels)
        return original(*args, **kwargs)

    monkeypatch.setattr(premium_ui, "_assign_connected_studio_to_label", slow)

    def create(uid):
        with labels.client() as http:
            start.wait(timeout=10)
            return http.post("/app/new-label/create", data={"wine_id": 2}, headers={"x-test-user": str(uid)}).status_code

    with ThreadPoolExecutor(2) as pool:
        codes = list(pool.map(create, people))
    assert sorted(codes) == [303, 403]
    count, active = label_state(labels)
    assert count == 2 and len(active) == 1


@pytest.mark.parametrize("viewer,others", [
    ({"id": 5, "role": "collaborator", "email": "interno@example.invalid"}, [3]),
    (dict(STUDIO), [4]),
    (dict(STUDIO), [4, 6]),
])
def test_a_studio_never_sees_the_other_studios(labels, viewer, others):
    labels.conn.execute("""
        INSERT INTO users VALUES (5,'interno@example.invalid','collaborator'),(6,'terzo-studio@example.invalid','studio');
        DELETE FROM studio_clients;
        INSERT INTO studios VALUES (3,'Grafica Uno'),(4,'Grafica Due');
    """)
    for uid in {viewer["id"], *others}:
        labels.conn.execute("INSERT INTO studio_clients VALUES (%s,9,true,true,true)", (uid,))
    labels.user = viewer
    pages = [labels.page(), open_label_page(labels, 2)]
    assert pages[1].status_code == 200
    names = {3: ("Grafica Uno", "studio@example.invalid"), 4: ("Grafica Due", "altro-studio@example.invalid"),
             6: ("terzo-studio@example.invalid",)}
    for html in (pages[0], pages[1].text):
        for uid in others:
            for name in names[uid]:
                assert name not in html
        assert "studi collegati" not in html and "studio collegato" not in html


def test_the_winery_still_chooses_among_its_studios(labels):
    labels.conn.execute("INSERT INTO studios VALUES (3,'Grafica Uno'),(4,'Grafica Due')")
    labels.user = dict(WINERY)
    html = open_label_page(labels, 1).text
    assert "Grafica Uno" in html and "Grafica Due" in html


COLLABORATOR = {"id": 5, "role": "collaborator", "email": "interno@example.invalid"}


@pytest.mark.parametrize("person", [COLLABORATOR, STUDIO], ids=["collaboratore", "studio"])
@pytest.mark.parametrize("can_edit", [True, False], ids=["modifica", "solo creazione"])
def test_who_starts_a_wine_can_finish_it_until_revoked(labels, person, can_edit):
    uid = person["id"]
    labels.conn.execute("INSERT INTO users VALUES (5,'interno@example.invalid','collaborator')")
    labels.conn.execute("INSERT INTO studio_clients VALUES (5,9,true,true,true)")
    labels.conn.execute("UPDATE studio_clients SET can_edit=%s WHERE studio_user_id=%s", (can_edit, uid))
    labels.user = dict(person)

    assert new_label(labels, 2).status_code == 303
    assert label_state(labels) == (2, [(2, uid)])
    rights = "SELECT can_view,can_edit,can_publish FROM label_collaborators WHERE collaborator_user_id=%s"
    assert labels.conn.execute(rights, (uid,)).fetchall() == [(True, can_edit, False)]
    assert open_label_page(labels, 2).status_code == 200
    assert "Vino senza etichette" in open_label_page(labels).text
    assert new_label(labels, 2).status_code == 303
    assert label_state(labels) == (3, [(2, uid), (3, uid)])

    # Nothing on the other wines of the same winery.
    assert new_label(labels, 1).status_code == 403
    assert open_label_page(labels, 1).status_code == 403

    labels.conn.execute("UPDATE label_collaborators SET active=FALSE")
    assert new_label(labels, 2).status_code == 403
    assert open_label_page(labels, 2).status_code == 403
    assert "Vino senza etichette" not in open_label_page(labels).text
    assert label_state(labels) == (3, [])


def test_starting_a_wine_does_not_override_a_read_only_assignment(labels):
    assert new_label(labels, 2).status_code == 303
    labels.conn.execute("UPDATE label_collaborators SET can_edit=FALSE")
    assert new_label(labels, 2).status_code == 403


def test_create_only_studio_cannot_extend_a_wine_started_by_the_winery(labels):
    labels.conn.execute("UPDATE studio_clients SET can_edit=FALSE WHERE studio_user_id=3")
    assign(labels)
    assert new_label(labels, 1).status_code == 403
    assert label_state(labels) == (1, [(1, 3)])


@pytest.mark.parametrize("role", ["studio", "collaborator"])
def test_only_the_winery_invites_a_studio_from_a_new_lot(shop, role):
    shop.credits(5)
    shop.user = {**STUDIO, "role": role}
    answer = shop.send(shop.form(studio_work_mode=" Invite ", invite_studio_email="nuovo@example.invalid"))
    assert answer.status_code == 403
    assert shop.totals() == (0, 0, 0, 5)


@pytest.mark.parametrize("active", [True, False])
def test_studio_invited_to_the_wine_receives_the_first_label(labels, active):
    labels.conn.execute("""INSERT INTO invitation_grants(invitation_id,user_id,scope_type,scope_id,permissions,active)
                           VALUES (50,4,'wine',2,'{"can_view":true,"can_edit":true}',%s)""", (active,))
    labels.user = dict(WINERY)
    assert new_label(labels, 2).status_code == 303
    assert label_state(labels) == (2, [(2, 4)] if active else [])


def test_studio_without_creation_does_not_read_the_other_wines(labels):
    """An invitation to one label links the studio: the rest of the winery stays private."""
    labels.conn.execute("UPDATE studio_clients SET can_create=false WHERE winery_id=9")
    assign(labels)
    with labels.client() as http:
        lot = http.get("/app/new-wine", params={"winery_id": 9})
        label = http.get("/app/new-label")
        hidden = http.get("/app/new-label", params={"wine_id": 2})
    assert lot.status_code == label.status_code == 200
    assert "Vino test" not in lot.text and "Secondo vino" not in lot.text
    assert "chiedi alla cantina il permesso di creare" in lot.text
    assert "Vino riservato" in label.text and "Vino senza etichette" not in label.text
    assert hidden.status_code == 403 and "Vino senza etichette" not in hidden.text
