"""Collaboratore o studio: il tipo di collegamento viene solo da inviti ancora validi; email d'invito alla cantina."""
import pytest
from test_audit_invitations_database import OWNER, STUDIO, accepted, db, migrate, revoke, site  # noqa: F401 - fixture condivise
from test_ux_studio_acquisti import inviting  # noqa: F401 - fixture condivisa

from qrfacile_app import auth_core, winery_settings_ui

pytestmark = pytest.mark.integration

# ---------------------------------------------------------------- il tipo di collegamento conta solo se è ancora valido


def by_hand(db):  # noqa: F811
    db.execute("""INSERT INTO studio_clients(studio_user_id,winery_id,can_view,can_edit,can_create,created_at)
                  VALUES (2,100,true,true,false,extract(epoch FROM now())::bigint)""")


def revoked_then(next_step):
    def run(db):  # noqa: F811
        revoke(accepted("collaborator"))
        next_step(db)
    return run


def both(db):  # noqa: F811
    accepted("collaborator")
    accepted("studio")


def hand_then_collaborator(db):  # noqa: F811
    by_hand(db)
    accepted("collaborator")


def relinked_with_an_open_grant(db):  # noqa: F811
    accepted("collaborator")
    db.execute("DELETE FROM studio_clients")
    by_hand(db)


@pytest.mark.parametrize("story,kind", [
    (lambda db: accepted("collaborator"), "collaborator"), (lambda db: accepted("studio"), "studio"), (by_hand, "studio"),
    (revoked_then(by_hand), ""), (revoked_then(lambda db: accepted("studio")), "studio"),
    (both, ""), (hand_then_collaborator, ""), (relinked_with_an_open_grant, ""),
], ids=["collaboratore", "studio", "a-mano", "revocato-poi-a-mano", "revocato-poi-studio", "entrambi", "a-mano-poi-collaboratore",
        "ricollegato"])
def test_the_kind_comes_only_from_valid_invitations(db, story, kind):  # noqa: F811
    migrate(db)
    db.execute("CREATE TABLE studios(user_id bigint, company_name text)")
    story(db)
    for winery, role in ((100, "winery"), (None, "admin")):
        with db.cursor() as cur:
            row, = winery_settings_ui._load_rows(cur, winery, role)
        assert (row["kind"] or "") == kind


def test_a_real_collaborator_account_is_always_one(db):  # noqa: F811
    migrate(db)
    db.execute("CREATE TABLE studios(user_id bigint, company_name text)")
    db.execute("UPDATE users SET role='collaborator' WHERE id=2")
    by_hand(db)
    with db.cursor() as cur:
        assert winery_settings_ui._load_rows(cur, 100, "winery")[0]["kind"] == "collaborator"


# ---------------------------------------------------------------- email d'invito alla cantina


@pytest.mark.parametrize("role,sender", [("collaborator", "il collaboratore"), ("studio", "lo studio grafico")])
def test_the_email_to_the_winery_says_who_invites(inviting, monkeypatch, role, sender):  # noqa: F811
    client, sent, _ = inviting
    monkeypatch.setattr(auth_core, "get_current_user", lambda request: {**STUDIO, "role": role})
    assert client.post("/studio/invite", data={"winery_email": OWNER["email"]}).status_code == 200
    message, = sent
    text = message.get_content()
    assert message["To"] == OWNER["email"]
    assert f"{sender} {STUDIO['email']} ti ha invitato su QRFACILE" in text
    assert "/app/invite/winery/accept/" in text
    assert ("lo studio grafico" in text) is (role == "studio")
