"""Registro, inviti e statistiche con la vera pg(): righe a dizionario, schema migrato."""
from __future__ import annotations

import logging
import re
import threading
from pathlib import Path

import psycopg
import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient
from psycopg.rows import dict_row

from qrfacile_app import audit_core, collaboration_management_ui, invitation_center_ui, invitation_management_ui, invitations_ui
from qrfacile_app.csrf_core import csrf_token_for_request
from qrfacile_app.db import pg
from qrfacile_app.services import collaboration_management, invitations, transactional_email
from qrfacile_app.services.collaboration_management import revoke_studio_connection

pytestmark = pytest.mark.integration
SQL = Path(__file__).resolve().parents[1] / "sql"
OWNER = {"id": 1, "role": "winery", "email": "cantina@example.invalid"}
STUDIO = {"id": 2, "role": "studio", "email": "studio@example.invalid"}
BASE = """
CREATE TABLE users(id bigint PRIMARY KEY, email text, role text, email_verified int);
CREATE TABLE wineries(id bigint PRIMARY KEY, owner_user_id bigint, name text);
CREATE TABLE qr_wines(id bigint PRIMARY KEY, winery_id bigint);
CREATE TABLE wine_labels(id bigint PRIMARY KEY, winery_id bigint, wine_id bigint);
CREATE TABLE studio_clients(id bigserial PRIMARY KEY, studio_user_id bigint, winery_id bigint,
  can_view boolean, can_edit boolean, can_create boolean, created_at bigint);
CREATE TABLE label_collaborators(id bigserial PRIMARY KEY, wine_label_id bigint, collaborator_user_id bigint,
  role text, can_view boolean, can_edit boolean, can_media boolean, can_export boolean, can_publish boolean,
  commission_rate numeric, active boolean, created_at timestamptz, updated_at timestamptz);
CREATE TABLE invites(id bigserial PRIMARY KEY, token text NOT NULL, inviter_user_id bigint, inviter_role text,
  invitee_email text, target_role text, label_id bigint, permissions_json jsonb, status text,
  expires_at timestamptz, accepted_at timestamptz, accepted_by_user_id bigint, created_at timestamptz);
CREATE TABLE studio_invites(id bigserial PRIMARY KEY, token text, inviter_user_id bigint, studio_email text,
  winery_id bigint, can_view boolean, can_edit boolean, can_create boolean, created_at bigint,
  expires_at bigint, used_at bigint, used_by_user_id bigint, revoked_at timestamptz,
  source_label_id bigint, source_wine_id bigint);
CREATE TABLE audit_log(id bigserial PRIMARY KEY, user_id bigint, role text, action text NOT NULL,
  entity_type text, entity_id bigint, ip text, user_agent text, meta jsonb, created_at timestamptz DEFAULT now());
INSERT INTO users VALUES (1,'cantina@example.invalid','winery',1),(2,'studio@example.invalid','studio',1),
  (3,'altro@example.invalid','studio',1);
INSERT INTO wineries VALUES (100,1,'Cantina di prova');
INSERT INTO qr_wines VALUES (70,100),(71,100),(72,100);
INSERT INTO wine_labels VALUES (10,100,70),(11,100,71);
"""


@pytest.fixture()
def db(local_test_database_url, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", local_test_database_url)
    with psycopg.connect(local_test_database_url, autocommit=True, row_factory=dict_row) as conn:
        conn.execute("DROP SCHEMA public CASCADE")
        conn.execute("CREATE SCHEMA public")
        conn.execute(BASE)
        yield conn


def migrate(db):
    for name in ("2026_unified_invitations.sql", "2026_collaboration_access_hardening.sql"):
        db.execute((SQL / name).read_text(encoding="utf-8"))


def accepted(kind="studio", *, inviter=OWNER, user=STUDIO, edit=True, **scope):
    made = invitations.create_invitation(
        invite_type=kind, inviter=inviter, recipient_email=user["email"], winery_id=100,
        permissions={"can_view": True, "can_edit": edit}, **scope)
    invitations.decide_invitation(raw=made["raw_token"], user=user, decision="accept")
    return made["id"]


def assign(db, *labels):
    for label in labels:
        db.execute("""INSERT INTO label_collaborators(wine_label_id,collaborator_user_id,role,can_view,can_edit,
            can_media,can_export,can_publish,active,created_at) VALUES (%s,2,'studio',true,true,true,true,false,true,now())""",
                   (label,))


def links(db):
    return db.execute("SELECT studio_user_id,can_edit FROM studio_clients ORDER BY 1").fetchall()


def active_labels(db):
    return [r["wine_label_id"] for r in db.execute(
        "SELECT wine_label_id FROM label_collaborators WHERE active ORDER BY 1").fetchall()]


def revoke(invite_id, actor=OWNER):
    return invitations.revoke_invitation_access(invite_id=invite_id, actor=actor)


# --- registro -------------------------------------------------------------

@pytest.mark.parametrize("setting,ip,user_agent", [
    (None, None, None), ("", None, None), ("0", None, None), ("true", None, None),
    ("1", "192.0.2.1", "prova" * 40)])
def test_audit_event_is_really_written(db, monkeypatch, setting, ip, user_agent):
    monkeypatch.delenv("AUDIT_CLIENT_DETAILS", raising=False)
    if setting is not None:
        monkeypatch.setenv("AUDIT_CLIENT_DETAILS", setting)
    request = Request({"type": "http", "headers": [(b"user-agent", b"prova" * 100), (b"x-request-id", b"r1"),
                                                   (b"x-forwarded-for", b"203.0.113.9")],
                       "client": ("192.0.2.1", 1)})
    audit_core.write_audit_event(action="prova", resource_type="studio_invite", resource_id="abc",
                                 actor=OWNER, request=request, metadata={
                                     "winery_id": 100, "studio_email": STUDIO["email"], "email_sent": True,
                                     "old_studio": {"studio_user_id": 2, "studio_name": "Studio Rossi"},
                                     "reason": "scrivere a rossi@example.invalid"})
    row = db.execute("SELECT * FROM audit_log").fetchone()
    assert row is not None
    assert (row["user_id"], row["role"], row["action"], row["entity_type"], row["entity_id"]) == (
        1, "winery", "prova", "studio_invite", None)
    assert (row["ip"], row["user_agent"]) == (ip, user_agent)
    assert row["meta"] == {"winery_id": 100, "email_sent": True, "old_studio": {"studio_user_id": 2},
                           "reason": "scrivere a [email]", "outcome": "success", "resource_id_text": "abc", "request_id": "r1"}


@pytest.mark.parametrize("breakage", ["ALTER TABLE audit_log ADD CHECK (role <> 'winery')", "DROP TABLE audit_log"])
def test_audit_failure_is_logged_without_personal_data(db, caplog, breakage):
    db.execute(breakage)
    with caplog.at_level(logging.WARNING):
        audit_core.write_audit_event(action="prova", resource_type="studio_invite", actor=OWNER,
                                     metadata={"studio_email": "riservato@example.invalid"})
    text = caplog.text
    assert "prova" in text and "studio_invite" in text
    assert "example.invalid" not in text and "riservato" not in text


# --- revoca ---------------------------------------------------------------

def test_revoking_the_link_closes_label_assignments_even_after_relinking(db):
    # Senza i trigger: la revoca deve bastare a se stessa.
    migrate(db)
    db.execute("DROP TRIGGER trg_revoke_label_permissions_before_studio_delete ON studio_clients")
    invite = accepted()
    assign(db, 10, 11)
    assert revoke(invite) == {"id": invite, "grants_revoked": 1}
    assert links(db) == [] and active_labels(db) == []
    accepted(edit=False)
    assert active_labels(db) == []


def test_revocation_matches_winery_settings(db):
    migrate(db)
    results = []
    for from_settings in (False, True):
        invite = accepted()
        assign(db, 10, 11)
        if from_settings:
            link = db.execute("SELECT id FROM studio_clients").fetchone()["id"]
            revoke_studio_connection(actor=OWNER, studio_client_id=link)
        else:
            revoke(invite)
        results.append((links(db), active_labels(db)))
    assert results == [([], []), ([], [])]


def close_from(place, db, invite):
    if place == "invitations":
        return revoke(invite)
    link = db.execute("SELECT id FROM studio_clients WHERE studio_user_id=2").fetchone()["id"]
    return revoke_studio_connection(actor=OWNER, studio_client_id=link)


@pytest.mark.parametrize("place", ["invitations", "settings"])
def test_both_revocations_leave_the_same_final_state(db, place):
    migrate(db)
    other = {"id": 3, "role": "studio", "email": "altro@example.invalid"}
    invite, label, stranger = accepted(), accepted("label", label_id=10), accepted(user=other)
    close_from(place, db, invite)
    assert [r["studio_user_id"] for r in links(db)] == [3] and active_labels(db) == []
    grants = db.execute("""SELECT invitation_id,active,revoked_by_user_id,revoked_at IS NOT NULL AS closed
                           FROM invitation_grants ORDER BY 1""").fetchall()
    assert [tuple(r.values()) for r in grants] == [
        (invite, False, 1, True), (label, False, 1, True), (stranger, True, None, False)]


@pytest.mark.parametrize("place", ["invitations", "settings"])
def test_both_revocations_close_historic_invites_for_good(db, place):
    old = historic(db)
    close_from(place, db, old)
    accepted()
    with pytest.raises(HTTPException) as error:
        revoke(old)
    assert error.value.status_code == 409
    assert len(links(db)) == 1


def historic(db, *, inviter=1, used_by=2, label=None, link_age=0):
    db.execute("""INSERT INTO studio_invites(token,inviter_user_id,studio_email,winery_id,can_view,can_edit,can_create,
        created_at,expires_at,used_at,used_by_user_id,source_label_id)
        VALUES ('storico',%s,'studio@example.invalid',100,true,true,false,1700000000,1701000000,1700000100,%s,%s)""",
               (inviter, used_by, label))
    db.execute("INSERT INTO studio_clients(studio_user_id,winery_id,can_view,can_edit,can_create,created_at) "
               "VALUES (2,100,true,true,false,%s)", (1700000100 - link_age,))
    migrate(db)
    return db.execute("SELECT id FROM invites").fetchone()["id"]


@pytest.mark.parametrize("sent_by_studio", [False, True])
def test_historic_invite_without_grant_is_really_revoked_once(db, sent_by_studio):
    invite = historic(db, inviter=2 if sent_by_studio else 1, used_by=1 if sent_by_studio else 2)
    assign(db, 10)
    actor = STUDIO if sent_by_studio else OWNER
    assert revoke(invite, actor)["grants_revoked"] == 1
    assert links(db) == [] and active_labels(db) == []
    # Un secondo clic non deve togliere il collegamento dato da un invito successivo.
    accepted()
    with pytest.raises(HTTPException) as error:
        revoke(invite, actor)
    assert error.value.status_code == 409
    assert len(links(db)) == 1


@pytest.mark.parametrize("link_age,remaining", [(0, 0), (86400, 1)])
def test_historic_label_invite_removes_only_the_link_it_created(db, link_age, remaining):
    invite = historic(db, label=10, link_age=link_age)
    assign(db, 10, 11)
    revoke(invite)
    assert len(links(db)) == remaining
    assert active_labels(db) == ([11] if remaining else [])


def test_other_valid_invite_keeps_access_with_its_own_permissions(db):
    migrate(db)
    first, second = accepted(edit=False), accepted(edit=True)
    assign(db, 10)
    assert revoke(second) == {"id": second, "grants_revoked": 1, "access_retained": True}
    assert links(db) == [{"studio_user_id": 2, "can_edit": False}]
    assert db.execute("SELECT active,can_view,can_edit FROM label_collaborators").fetchone() == {
        "active": True, "can_view": True, "can_edit": False}
    assert revoke(first) == {"id": first, "grants_revoked": 1}
    assert links(db) == [] and active_labels(db) == []


def test_invite_already_closed_from_settings_does_not_keep_access(db):
    migrate(db)
    old = accepted()
    # Collegamento chiuso dalle impostazioni molto prima del nuovo invito.
    db.execute("UPDATE invites SET accepted_at=now()-interval '1 day' WHERE id=%s", (old,))
    revoke_studio_connection(actor=OWNER, studio_client_id=db.execute("SELECT id FROM studio_clients").fetchone()["id"])
    new = accepted()
    assert "access_retained" not in revoke(new)
    assert links(db) == []


def test_nothing_to_revoke_is_not_reported_as_revoked(db):
    migrate(db)
    invite = accepted()
    revoke_studio_connection(actor=OWNER, studio_client_id=db.execute("SELECT id FROM studio_clients").fetchone()["id"])
    with pytest.raises(HTTPException) as error:
        revoke(invite)
    assert error.value.status_code == 409
    assert db.execute("SELECT count(*) n FROM audit_log WHERE action='invitation_access_revoked'").fetchone()["n"] == 0


def test_revocation_also_cancels_pending_invites(site, db):
    client, _, _ = site
    first = accepted()
    for place in ("invitations", "settings"):
        waiting = [pending(db), invitations.create_invitation(
            invite_type="winery", inviter=STUDIO, recipient_email=OWNER["email"], winery_id=None)["id"]]
        other = invitations.create_invitation(invite_type="studio", inviter=OWNER, winery_id=100,
                                              recipient_email="altro@example.invalid")["id"]
        if place == "invitations":
            response = client.post(f"/app/invitations/{first}/access/revoke")
        else:
            link = db.execute("SELECT id FROM studio_clients").fetchone()["id"]
            response = client.post("/app/settings/studios/revoke", data={"sc_id": link})
        assert response.status_code == 303 and "attesa" in response.headers["location"]
        status = {r["id"]: r["status"] for r in db.execute("SELECT id,status FROM invites").fetchall()}
        assert [status[i] for i in waiting] == ["revoked", "revoked"] and status[other] == "pending"
        accepted()


def run_together(*jobs):
    errors = []

    def guarded(job):
        try:
            job()
        except HTTPException:
            pass
        except Exception as exc:
            errors.append(type(exc).__name__)

    threads = [threading.Thread(target=guarded, args=(job,)) for job in jobs]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    assert not any(thread.is_alive() for thread in threads)
    assert errors == []


def meet(monkeypatch, *targets):
    """Fa incontrare le transazioni nel punto indicato, se possono arrivarci insieme."""
    barrier = threading.Barrier(len(targets))
    for module, name in targets:
        original = getattr(module, name)

        def wrapper(*args, _original=original, **kwargs):
            try:
                barrier.wait(3)
            except threading.BrokenBarrierError:
                pass
            return _original(*args, **kwargs)

        monkeypatch.setattr(module, name, wrapper)


def test_concurrent_revocations_do_not_deadlock(db, monkeypatch):
    migrate(db)
    invite = accepted()
    assign(db, 10, 11)
    link = db.execute("SELECT id FROM studio_clients").fetchone()["id"]
    meet(monkeypatch, (invitations, "_close_winery_link"), (collaboration_management, "close_studio_invitations"))
    run_together(lambda: revoke(invite), lambda: revoke_studio_connection(actor=OWNER, studio_client_id=link))
    assert links(db) == [] and active_labels(db) == []


def test_acceptance_during_revocation_leaves_no_access(db, monkeypatch):
    migrate(db)
    accepted()
    made = invitations.create_invitation(invite_type="studio", inviter=OWNER, recipient_email=STUDIO["email"],
                                         winery_id=100, permissions={"can_view": True})
    link = db.execute("SELECT id FROM studio_clients").fetchone()["id"]
    meet(monkeypatch, (invitations, "_grant"), (collaboration_management, "close_studio_invitations"))
    run_together(
        lambda: invitations.decide_invitation(raw=made["raw_token"], user=STUDIO, decision="accept"),
        lambda: revoke_studio_connection(actor=OWNER, studio_client_id=link))
    assert links(db) == []
    assert db.execute("SELECT 1 FROM invitation_grants WHERE active").fetchone() is None


def test_winery_invite_revokes_the_studio_that_sent_it(db):
    migrate(db)
    made = invitations.create_invitation(invite_type="winery", inviter=STUDIO, recipient_email=OWNER["email"],
                                         winery_id=None, permissions={"can_view": True})
    invitations.decide_invitation(raw=made["raw_token"], user=OWNER, decision="accept")
    assert [r["studio_user_id"] for r in links(db)] == [2]
    revoke(made["id"], STUDIO)
    assert links(db) == []


def test_label_invites_close_only_their_label_and_respect_each_other(db):
    migrate(db)
    accepted()
    first, second = accepted("label", label_id=10, edit=False), accepted("label", label_id=10)
    assign(db, 11)
    assert revoke(second)["access_retained"] is True
    assert active_labels(db) == [10, 11]
    assert db.execute("SELECT can_edit FROM label_collaborators WHERE wine_label_id=10").fetchone()["can_edit"] is False
    revoke(first)
    assert active_labels(db) == [11] and len(links(db)) == 1


# --- studio non ancora collegato ------------------------------------------

def link_rows(db):
    return [tuple(r.values()) for r in db.execute(
        "SELECT studio_user_id,winery_id,can_view,can_edit,can_create FROM studio_clients").fetchall()]


def new_label(db, label, wine):
    """Come fa la pagina Nuova etichetta: prima i blocchi, poi l'etichetta, poi chi è invitato al vino."""
    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            invitations.lock_wine_for_new_label(cur, wine_id=wine, winery_id=100)
            cur.execute("INSERT INTO wine_labels VALUES (%s,100,%s)", (label, wine))
            invitations.assign_wine_invitees(cur, wine_id=wine, label_id=label)
        conn.commit()


@pytest.mark.parametrize("scope,labels", [({"kind": "label", "label_id": 10}, [10]),
                                          ({"kind": "wine", "wine_id": 70}, [10, 12])])
@pytest.mark.parametrize("edit", [True, False])
def test_unlinked_studio_gets_only_what_it_was_invited_to(db, scope, labels, edit):
    migrate(db)
    db.execute("INSERT INTO wine_labels VALUES (12,100,70)")
    invite = accepted(edit=edit, **scope)
    assert link_rows(db) == [(2, 100, True, edit, False)]
    assert active_labels(db) == labels
    rights = db.execute("SELECT DISTINCT can_view,can_edit,can_media,can_publish FROM label_collaborators").fetchall()
    assert [tuple(r.values()) for r in rights] == [(True, edit, edit, False)]
    revoke(invite)
    assert link_rows(db) == [] and active_labels(db) == []
    assert db.execute("SELECT count(*) n FROM invitation_grants WHERE active").fetchone()["n"] == 0


def test_invite_to_one_label_never_changes_an_existing_link(db):
    migrate(db)
    accepted(edit=False)
    label = accepted("label", label_id=10)
    assert link_rows(db) == [(2, 100, True, False, False)]
    assert db.execute("SELECT can_edit FROM label_collaborators").fetchone()["can_edit"] is False
    revoke(label)
    assert active_labels(db) == [] and len(link_rows(db)) == 1


@pytest.mark.parametrize("other", ["label", "manual", "wine", "studio", "create"])
def test_link_survives_while_something_else_needs_it(db, other):
    migrate(db)
    first = accepted("label", label_id=10)
    second = None
    if other == "label":
        second = accepted("label", label_id=11)
    elif other == "wine":
        second = accepted_without_labels(db)
    elif other == "manual":
        assign(db, 11)
    elif other == "studio":
        accepted()
    else:
        db.execute("UPDATE studio_clients SET can_create=true")
    revoke(first)
    assert len(link_rows(db)) == 1 and 10 not in active_labels(db)
    if second:
        revoke(second)
        assert link_rows(db) == []


def accepted_without_labels(db):
    db.execute("""INSERT INTO invites(token_hash,invite_type,inviter_user_id,inviter_role,invitee_email,target_role,
                  winery_id,wine_id,permissions_json,status,expires_at,created_at)
                  VALUES (%s,'wine',1,'winery',%s,'studio',100,72,'{"can_view":true,"can_edit":true}','pending',
                          now()+interval '1 day',now())""", (invitations.token_hash("w" * 43), STUDIO["email"]))
    return invitations.decide_invitation(raw="w" * 43, user=STUDIO, decision="accept")["id"]


def test_invite_for_a_new_wine_covers_the_labels_created_later(db):
    migrate(db)
    invite = accepted_without_labels(db)
    assert active_labels(db) == [] and len(link_rows(db)) == 1
    new_label(db, 20, 72)
    new_label(db, 21, 72)
    new_label(db, 22, 71)
    assert active_labels(db) == [20, 21]
    revoke(invite)
    assert active_labels(db) == [] and link_rows(db) == []
    new_label(db, 23, 72)
    assert active_labels(db) == []


def test_new_labels_stay_closed_once_the_winery_took_the_wine_back(db):
    migrate(db)
    accepted("wine", wine_id=70)
    db.execute("UPDATE label_collaborators SET active=false")
    new_label(db, 20, 70)
    assert active_labels(db) == []


def test_wine_and_label_invites_respect_each_other(db):
    migrate(db)
    wine, label = accepted("wine", wine_id=70), accepted("label", label_id=10, edit=False)
    assert revoke(wine)["access_retained"] is True
    assert active_labels(db) == [10]
    assert db.execute("SELECT can_edit FROM label_collaborators WHERE active").fetchone()["can_edit"] is False
    revoke(label)
    assert active_labels(db) == [] and link_rows(db) == []
    label, wine = accepted("label", label_id=10), accepted("wine", wine_id=70)
    assert revoke(label)["access_retained"] is True and active_labels(db) == [10]
    revoke(wine)
    assert active_labels(db) == [] and link_rows(db) == []


def rights(db, label=10):
    row = db.execute("""SELECT can_view,can_edit,can_media,can_export FROM label_collaborators
                        WHERE wine_label_id=%s AND active""", (label,)).fetchone()
    return tuple(row.values()) if row else None


@pytest.mark.parametrize("scope", [{"kind": "label", "label_id": 10}, {"kind": "wine", "wine_id": 70}])
@pytest.mark.parametrize("manual", [(True, True, True, False), (True, False, False, True), (True, False, False, False)])
@pytest.mark.parametrize("edit", [True, False])
def test_revoking_an_invite_gives_back_what_the_winery_had_assigned_by_hand(db, scope, manual, edit):
    migrate(db)
    db.execute("INSERT INTO studio_clients(studio_user_id,winery_id,can_view,can_edit,can_create) VALUES (2,100,true,true,true)")
    assign(db, 10)
    db.execute("UPDATE label_collaborators SET can_view=%s,can_edit=%s,can_media=%s,can_export=%s,created_at=now()-interval '1 day'",
               manual)
    first, second = accepted(edit=edit, **scope), accepted("wine", wine_id=70)
    assert rights(db) == (True, True, True, True)
    revoke(second)
    assert rights(db) == (True, edit or manual[1], edit or manual[2], True)
    revoke(first)
    assert rights(db) == manual and len(link_rows(db)) == 1


def take_back(db, label=10):
    db.execute("UPDATE label_collaborators SET active=false,created_at=now()-interval '1 day' WHERE wine_label_id=%s", (label,))
    db.execute("UPDATE invites SET accepted_at=now()-interval '1 hour' WHERE status='accepted'")
    db.execute("UPDATE invitation_grants SET created_at=now()-interval '1 hour'")


def test_an_assignment_made_after_an_old_invite_is_given_back(db):
    migrate(db)
    accepted("label", label_id=10)
    take_back(db)
    assign(db, 10)
    revoke(accepted("label", label_id=10, edit=False))
    assert rights(db) == (True, True, True, True)


def test_rights_already_taken_back_by_the_winery_do_not_return(db):
    migrate(db)
    db.execute("INSERT INTO studio_clients(studio_user_id,winery_id,can_view,can_edit,can_create) VALUES (2,100,true,true,true)")
    assign(db, 10)
    old = accepted("label", label_id=10)
    take_back(db)
    for invite in (accepted("label", label_id=10, edit=False), accepted("label", label_id=10)):
        revoke(invite)
    assert rights(db) is None
    with pytest.raises(HTTPException):
        revoke(old)
    assert rights(db) is None


def test_old_studio_invites_do_not_hide_a_manual_assignment(db):
    migrate(db)
    accepted()
    assign(db, 10)
    db.execute("""INSERT INTO invites(token_hash,invite_type,inviter_user_id,inviter_role,invitee_email,winery_id,label_id,
                  permissions_json,status,expires_at,created_at,accepted_at,accepted_by_user_id,audit_metadata)
                  VALUES ('vecchio','label',1,'winery',%s,100,10,'{}','accepted',now(),now(),now(),2,
                          '{"legacy_table":"studio_invites"}')""", (STUDIO["email"],))
    revoke(accepted("label", label_id=10))
    assert rights(db) == (True, True, True, True)


def test_edit_invite_works_after_the_link_was_lowered_automatically(db):
    migrate(db)
    db.execute("INSERT INTO wine_labels VALUES (12,100,71),(13,100,71)")
    accepted("label", label_id=10)
    view = accepted("label", label_id=11, edit=False)
    accepted("label", label_id=12, edit=False)
    db.execute("UPDATE label_collaborators SET active=false WHERE wine_label_id=10")
    revoke(view)
    assert link_rows(db) == [(2, 100, True, False, False)]
    accepted("label", label_id=13)
    assert rights(db, 13)[1] is True and rights(db, 12)[1] is False


def test_a_weaker_invite_does_not_lower_a_stronger_one(db):
    migrate(db)
    accepted("wine", wine_id=70)
    weaker = accepted("label", label_id=10, edit=False)
    assert rights(db) == (True, True, True, True)
    revoke(weaker)
    assert rights(db) == (True, True, True, True)


def test_link_goes_away_even_if_the_winery_had_already_taken_the_label_back(db):
    migrate(db)
    invite = accepted("label", label_id=10)
    db.execute("UPDATE label_collaborators SET active=false")
    revoke(invite)
    assert link_rows(db) == []


def test_later_edit_invite_is_not_limited_by_an_earlier_view_invite(db):
    migrate(db)
    accepted("label", label_id=10, edit=False)
    edit = accepted("label", label_id=11)
    assert rights(db, 10)[1] is False and rights(db, 11)[1] is True
    revoke(edit)
    assert link_rows(db) == [(2, 100, True, False, False)] and active_labels(db) == [10]


def test_later_edit_invite_respects_a_link_lowered_by_the_winery(db):
    migrate(db)
    accepted("label", label_id=10)
    db.execute("UPDATE studio_clients SET can_edit=false")
    accepted("label", label_id=11)
    assert link_rows(db) == [(2, 100, True, False, False)] and rights(db, 11)[1] is False


def test_label_created_during_a_revocation_is_not_assigned(db, monkeypatch):
    migrate(db)
    invite = accepted("wine", wine_id=70)
    reached, original = threading.Event(), invitations._close_wine

    def slow(*args, **kwargs):
        reached.set()
        for _ in range(100):
            if db.execute("SELECT 1 FROM pg_locks WHERE NOT granted").fetchone():
                break
            threading.Event().wait(0.05)
        else:
            raise AssertionError("la creazione non ha aspettato la revoca")
        return original(*args, **kwargs)

    monkeypatch.setattr(invitations, "_close_wine", slow)
    run_together(lambda: revoke(invite), lambda: reached.wait(10) and new_label(db, 20, 70))
    assert active_labels(db) == [] and link_rows(db) == []
    assert db.execute("SELECT count(*) n FROM invitation_grants WHERE active").fetchone()["n"] == 0


@pytest.mark.parametrize("breakage", ["DELETE FROM wine_labels WHERE id=10",
                                      "UPDATE wineries SET owner_user_id=3 WHERE id=100"])
def test_outdated_label_invite_is_refused_and_leaves_nothing(db, breakage):
    migrate(db)
    made = invitations.create_invitation(invite_type="label", inviter=OWNER, recipient_email=STUDIO["email"],
                                         winery_id=100, label_id=10, permissions={"can_view": True})
    db.execute(breakage)
    with pytest.raises(HTTPException) as refused:
        invitations.decide_invitation(raw=made["raw_token"], user=STUDIO, decision="accept")
    assert refused.value.status_code == 409
    assert link_rows(db) == [] and invitations.get_invitation(made["raw_token"])["status"] == "pending"


# --- pagine ---------------------------------------------------------------

@pytest.fixture()
def site(db, monkeypatch):
    migrate(db)
    for module in (invitations_ui, invitation_management_ui, invitation_center_ui,
                   collaboration_management_ui):
        monkeypatch.setattr(module, "require_any_role", lambda *a, **k: OWNER)
    app = FastAPI()
    app.state.app_base_url = "http://testserver"
    app.include_router(invitations_ui.router)
    app.include_router(invitation_management_ui.router)
    app.include_router(collaboration_management_ui.router)
    sent = []

    class FakeSMTP:
        fail = False

        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def login(self, *args):
            pass

        def send_message(self, message):
            if self.fail:
                raise transactional_email.smtplib.SMTPDataError(550, b"no")
            sent.append(message)
            return {}

    monkeypatch.setattr(transactional_email.smtplib, "SMTP_SSL", FakeSMTP)
    for key in ("HOST", "USER", "PASS"):
        monkeypatch.setenv(f"SMTP_{key}", "finto.example.invalid")
    monkeypatch.setenv("SMTP_PORT", "465")
    token = csrf_token_for_request(Request({"type": "http", "headers": []}))
    with TestClient(app, follow_redirects=False) as client:
        client.headers.update({"x-csrf-token": token, "origin": "http://testserver"})
        yield client, sent, FakeSMTP


def pending(db, **changes):
    made = invitations.create_invitation(invite_type="studio", inviter=OWNER, recipient_email=STUDIO["email"],
                                         winery_id=100, permissions={"can_view": True})
    return made["id"]


def test_winery_pages_create_resend_and_revoke_without_server_error(site, db):
    client, sent, _ = site
    created = client.post("/app/invitations", data={"recipient_email": STUDIO["email"], "invite_type": "studio"})
    assert created.status_code == 200 and "/app/invite/studio/accept/" in created.text
    assert len(sent) == 1  # anche il Centro inviti spedisce l'email
    assert client.post("/app/settings/studios/invite", data={"studio_email": STUDIO["email"]}).status_code == 303
    digest = db.execute("SELECT token_hash FROM invites WHERE status='pending'").fetchone()["token_hash"]
    early = client.post(f"/app/settings/studios/invites/{digest}/resend")
    assert early.status_code == 303 and "err=" in early.headers["location"] and len(sent) == 2
    db.execute("UPDATE invites SET last_sent_at=now()-interval '2 minutes'")
    assert client.post(f"/app/settings/studios/invites/{digest}/resend").status_code == 303
    assert len(sent) == 3
    digest = db.execute("SELECT token_hash FROM invites WHERE status='pending'").fetchone()["token_hash"]
    assert client.post(f"/app/settings/studios/invites/{digest}/revoke").status_code == 303
    actions = {r["action"] for r in db.execute("SELECT action FROM audit_log WHERE entity_type='studio_invite'").fetchall()}
    assert "example.invalid" not in str(db.execute("SELECT meta FROM audit_log").fetchall())
    assert actions == {"studio_invitation_created", "studio_invitation_resent", "studio_invitation_revoked"}
    assert invitation_center_ui._winery_id(OWNER) == 100


@pytest.mark.parametrize("fail", [False, True])
def test_resend_shows_new_link_once_with_email_outcome(site, db, fail):
    client, sent, smtp = site
    smtp.fail = fail
    response = client.post(f"/app/invitations/{pending(db)}/resend")
    assert response.status_code == 200
    shown = re.findall(r"/app/invite/studio/accept/([A-Za-z0-9_-]{43})", response.text)
    assert len(shown) == 1
    assert invitations.get_invitation(shown[0])["status"] == "pending"
    assert response.headers["cache-control"] == "no-store"
    if fail:
        assert sent == [] and "Email non inviata" in response.text
    else:
        assert len(sent) == 1 and sent[0]["To"] == STUDIO["email"] and shown[0] in sent[0].get_content()
        assert "Email inviata" in response.text
    assert shown[0] not in client.get("/app/invitations").text
    assert shown[0] not in str(db.execute("SELECT * FROM invites").fetchall() + db.execute("SELECT * FROM audit_log").fetchall())


def test_reloading_the_resend_page_keeps_the_shown_link(site, db):
    client, sent, _ = site
    invite = pending(db)
    first = client.post(f"/app/invitations/{invite}/resend")
    link = re.search(r"/accept/([A-Za-z0-9_-]{43})", first.text)[1]
    again = client.post(f"/app/invitations/{invite}/resend")
    assert again.status_code == 409 and "/accept/" not in again.text and "Invito non reinviato" in again.text
    newest = db.execute("SELECT id FROM invites WHERE status='pending'").fetchall()
    assert len(newest) == 1
    soon = client.post(f"/app/invitations/{newest[0]['id']}/resend")
    assert soon.status_code == 429 and "/accept/" not in soon.text
    assert len(sent) == 1 and invitations.get_invitation(link)["status"] == "pending"


def test_resend_can_be_retried_at_once_when_the_email_failed(site, db):
    client, sent, smtp = site
    smtp.fail = True
    client.post(f"/app/invitations/{pending(db)}/resend")
    smtp.fail = False
    newest = db.execute("SELECT id FROM invites WHERE status='pending'").fetchone()["id"]
    assert client.post(f"/app/invitations/{newest}/resend").status_code == 200 and len(sent) == 1


@pytest.mark.parametrize("status,code", [("expired", 200), ("rejected", 409), ("revoked", 409)])
def test_only_pending_or_expired_invites_are_resent(site, db, status, code):
    client, sent, _ = site
    invite = pending(db)
    db.execute("UPDATE invites SET status=%s,revoked_at=now(),rejected_at=now() WHERE id=%s", (status, invite))
    assert client.post(f"/app/invitations/{invite}/resend").status_code == code
    assert len(sent) == (1 if code == 200 else 0)


def test_hourly_limit_leaves_the_old_link_valid(site, db):
    client, sent, _ = site
    made = invitations.create_invitation(invite_type="studio", inviter=OWNER, recipient_email=STUDIO["email"],
                                         winery_id=100)
    db.execute("""INSERT INTO invites(token_hash,invite_type,inviter_user_id,inviter_role,invitee_email,winery_id,
                  permissions_json,status,expires_at,created_at)
                  SELECT n::text,'studio',1,'winery','x@example.invalid',100,'{}','expired',now(),now()
                  FROM generate_series(1,19) n""")
    response = client.post(f"/app/invitations/{made['id']}/resend")
    assert response.status_code == 429 and "Troppi inviti" in response.text and sent == []
    assert invitations.get_invitation(made["raw_token"])["status"] == "pending"


def test_invite_without_winery_keeps_a_single_valid_link(db):
    migrate(db)
    for _ in range(2):
        made = invitations.create_invitation(invite_type="winery", inviter=STUDIO, recipient_email=OWNER["email"],
                                             winery_id=None)
    assert db.execute("SELECT id FROM invites WHERE status='pending'").fetchall() == [{"id": made["id"]}]


def test_resend_never_mails_several_recipients(site, db):
    client, sent, _ = site
    invite = pending(db)
    db.execute("UPDATE invites SET invitee_email='a@example.invalid,b@example.invalid' WHERE id=%s", (invite,))
    response = client.post(f"/app/invitations/{invite}/resend")
    assert response.status_code == 200 and "Email non inviata" in response.text and sent == []


def test_revoke_page_tells_the_truth(site, db):
    client, _, _ = site
    first, second = accepted(edit=False), accepted()
    kept = client.post(f"/app/invitations/{second}/access/revoke")
    assert kept.status_code == 303 and "altro%20invito" in kept.headers["location"]
    done = client.post(f"/app/invitations/{first}/access/revoke")
    assert done.status_code == 303 and done.headers["location"].endswith("msg=Accesso%20revocato")
    again = client.post(f"/app/invitations/{first}/access/revoke")
    assert again.status_code == 409 and "Nessun accesso revocato" in again.text
    listing = client.get("/app/invitations").text
    assert "/access/revoke" not in listing and "accesso revocato" in listing


# --- conservazione ----------------------------------------------------------

def test_retention_removes_only_expired_rows(db):
    from scripts import compliance_retention

    db.execute("DROP TABLE audit_log")
    for name in ("2026_legal_ai_compliance.sql", "2026_email_verification.sql", "2026_login_rate_limit.sql"):
        db.execute((SQL / name).read_text(encoding="utf-8"))
    db.execute("INSERT INTO audit_log(action,created_at) VALUES ('vecchio',now()-interval '731 days'),"
               "('recente',now()-interval '729 days')")
    assert compliance_retention.execute(dry_run=True)["audit_log"] == 1
    assert db.execute("SELECT count(*) n FROM audit_log").fetchone()["n"] == 2
    result = compliance_retention.execute(dry_run=False)
    assert (result["audit_log"], result["ai_usage_log"], result["login_failures"]) == (1, 0, 0)
    assert db.execute("SELECT action FROM audit_log").fetchall() == [{"action": "recente"}]


# --- statistiche ----------------------------------------------------------

def test_link_page_statistics_after_a_scan(db):
    from datetime import datetime

    from qrfacile_app.modules import stats
    from qrfacile_app.modules.link.app_ui import _stats_html

    db.execute("""CREATE TABLE qr_scan_daily(qr_item_id bigint, day date, hour int, device text, lang text, scans int,
                  PRIMARY KEY(qr_item_id,day,hour,device,lang))""")
    with pg() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            stats.record_scan(cur, qr_item_id=1, level="detailed", user_agent="iPhone", accept_language="it",
                              now=datetime.now())
            html = _stats_html(cur, {"id": 1, "stats_level": "detailed"})
    assert "<b>1</b> scansioni" in html and "iPhone 1" in html and "it 1" in html
