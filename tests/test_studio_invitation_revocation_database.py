from pathlib import Path
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo

from qrfacile_app.services.invitations import revoke_invitation_access


def test_winery_revokes_accepted_studio_invitation(local_test_database_url, monkeypatch):
    schema = "studio_revocation_" + uuid4().hex
    with psycopg.connect(local_test_database_url, autocommit=True) as owner:
        owner.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            dsn = make_conninfo(local_test_database_url, options=f"-c search_path={schema}")
            monkeypatch.setenv("DATABASE_URL", dsn)
            with psycopg.connect(dsn, autocommit=True) as db:
                db.execute("""
                    CREATE TABLE users(id bigint PRIMARY KEY, role text, email_verified int, email text);
                    CREATE TABLE wineries(id bigint PRIMARY KEY, owner_user_id bigint);
                    CREATE TABLE wine_labels(id bigint PRIMARY KEY, winery_id bigint);
                    CREATE TABLE studio_clients(studio_user_id bigint, winery_id bigint,
                        can_view boolean, can_edit boolean, can_create boolean, PRIMARY KEY (studio_user_id, winery_id));
                    CREATE TABLE label_collaborators(wine_label_id bigint, collaborator_user_id bigint, role text,
                        active boolean, can_view boolean, can_edit boolean, can_media boolean,
                        can_export boolean, can_publish boolean, updated_at timestamptz);
                    CREATE TABLE invites(id bigint PRIMARY KEY, inviter_user_id bigint, status text, invite_type text,
                        inviter_role text, winery_id bigint, accepted_at timestamptz, accepted_by_user_id bigint,
                        permissions_json jsonb, audit_metadata jsonb, label_id bigint, wine_id bigint,
                        invitee_email text, expires_at timestamptz, revoked_at timestamptz, revoked_by_user_id bigint);
                    CREATE TABLE invitation_grants(invitation_id bigint, user_id bigint, scope_type text, scope_id bigint,
                        active boolean, revoked_at timestamptz, revoked_by_user_id bigint, permissions jsonb);
                    CREATE TABLE audit_log(user_id bigint, role text, action text, entity_type text, entity_id bigint, meta jsonb);
                """)
                migration = Path(__file__).resolve().parents[1] / "sql/2026_collaboration_access_hardening.sql"
                db.execute(migration.read_text(encoding="utf8"))
                db.execute("""
                    INSERT INTO users VALUES (1,'winery',1);
                    INSERT INTO wine_labels VALUES (10,100),(11,100),(20,200);
                    INSERT INTO studio_clients VALUES (2,100,true,true,true),(2,200,true,true,true);
                    INSERT INTO label_collaborators(wine_label_id,collaborator_user_id,role,active,can_view,can_edit,
                        can_media,can_export,can_publish)
                        SELECT id,2,'studio',true,true,true,true,true,false FROM wine_labels;
                    INSERT INTO invites VALUES (1,1,'accepted','studio');
                    INSERT INTO invitation_grants VALUES (1,2,'winery',100,true,NULL,NULL);
                """)
                assert revoke_invitation_access(invite_id=1, actor={"id": 1, "role": "winery"}) == {
                    "id": 1, "grants_revoked": 1,
                }
                assert db.execute("SELECT winery_id FROM studio_clients").fetchall() == [(200,)]
                assert db.execute("""
                    SELECT wine_label_id,active,can_view,can_edit,can_media,can_export,can_publish
                    FROM label_collaborators ORDER BY wine_label_id
                """).fetchall() == [
                    (10, False, False, False, False, False, False),
                    (11, False, False, False, False, False, False),
                    (20, True, True, True, True, True, False),
                ]
                assert db.execute("SELECT active,revoked_by_user_id,revoked_at IS NOT NULL FROM invitation_grants").fetchone() == (False, 1, True)
                assert db.execute("SELECT action,entity_id FROM audit_log").fetchall() == [("invitation_access_revoked", 1)]
        finally:
            owner.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
