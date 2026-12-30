import re
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql


ROOT = Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "sql" / "2026_production_qr_wines_qr_item_unique.sql"


def test_production_duplicate_repair_is_transactional_and_fail_closed():
    text = MIGRATION.read_text(encoding="utf-8")

    assert text.startswith("BEGIN;")
    assert text.rstrip().endswith("COMMIT;")
    assert "current_database() <> 'qrfacile_db'" in text
    assert "current_setting('qrfacile.target_database', true)" in text
    assert "LOCK TABLE qr_wines IN ACCESS EXCLUSIVE MODE" in text
    assert "ARRAY[7::BIGINT, 8::BIGINT]" in text
    assert "unexpected duplicate qr_item_id groups outside qr_item_id=22" in text
    assert "ef8c02025aa14cba54dbdc733fe3040d" in text  # pragma: allowlist secret


def test_production_repair_deletes_only_the_empty_duplicate():
    text = MIGRATION.read_text(encoding="utf-8")

    for relation in (
        "wine_nutrition",
        "wine_ingredients",
        "wine_allergens",
        "wine_recycle_items",
        "wine_assets",
        "wine_meta",
        "wine_labels",
        "wine_compliance_replays",
    ):
        assert f"FROM {relation} WHERE wine_id = 7" in text

    assert "DELETE FROM qr_wines\n     WHERE id = 7\n       AND qr_item_id = 22" in text
    assert "DELETE FROM qr_items" not in text
    assert "DELETE FROM wine_assets" not in text
    assert "DELETE FROM wine_labels" not in text
    assert "kept_asset_count <> 2 OR kept_label_count <> 1" in text


def test_production_repair_is_idempotent_and_audited_once():
    text = MIGRATION.read_text(encoding="utf-8")

    assert "IF uniqueness_exists THEN" in text
    assert "ADD CONSTRAINT uq_qr_wines_qr_item_id UNIQUE (qr_item_id)" in text
    assert "qr_wines_production_duplicate_repaired" in text
    assert "WHERE NOT EXISTS" in text
    assert "'deleted_empty_wine_id', 7" in text
    assert "'kept_wine_id', 8" in text


@pytest.mark.integration
def test_named_constraint_matches_only_qr_item_id_on_postgresql(local_test_database_url):
    # This migration resolves public.qr_wines by name and commits its transaction.
    database = "qrfacile_test_wines_" + uuid4().hex
    identifier = sql.Identifier(database)
    migration = MIGRATION.read_text(encoding="utf-8")
    with psycopg.connect(local_test_database_url, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(identifier))
        try:
            with psycopg.connect(local_test_database_url, dbname=database, autocommit=True) as conn:
                conn.execute("SELECT set_config('qrfacile.target_database', current_database(), false)")
                conn.execute("""
                    CREATE TABLE qr_wines (id bigint, qr_item_id bigint);
                    INSERT INTO qr_wines VALUES (8, 22);
                    CREATE TABLE wine_assets (wine_id bigint);
                    INSERT INTO wine_assets VALUES (8), (8);
                    CREATE TABLE wine_labels (wine_id bigint);
                    INSERT INTO wine_labels VALUES (8);
                    CREATE TABLE audit_log (user_id bigint, role text, action text, entity_type text,
                        entity_id bigint, ip inet, user_agent text, meta jsonb, created_at timestamptz);
                """)
                for columns in (("id",), ("qr_item_id", "id")):
                    conn.execute(sql.SQL(
                        "ALTER TABLE qr_wines ADD CONSTRAINT uq_qr_wines_qr_item_id UNIQUE ({})"
                    ).format(sql.SQL(", ").join(map(sql.Identifier, columns))))
                    with pytest.raises(psycopg.errors.RaiseException, match="must be UNIQUE"):
                        conn.execute(migration)
                    conn.execute("ROLLBACK")
                    assert conn.execute("SELECT * FROM qr_wines").fetchall() == [(8, 22)]
                    assert conn.execute("SELECT count(*) FROM audit_log").fetchone() == (0,)
                    conn.execute("ALTER TABLE qr_wines DROP CONSTRAINT uq_qr_wines_qr_item_id")
                conn.execute("ALTER TABLE qr_wines ADD CONSTRAINT uq_qr_wines_qr_item_id UNIQUE (qr_item_id)")
                conn.execute(migration)
                conn.execute(migration)
                assert conn.execute("SELECT count(*) FROM audit_log").fetchone() == (1,)
                with pytest.raises(psycopg.errors.UniqueViolation):
                    conn.execute("INSERT INTO qr_wines VALUES (9, 22)")
        finally:
            admin.execute(sql.SQL("DROP DATABASE {}").format(identifier))


@pytest.mark.integration
def test_duplicate_repair_rolls_back_if_audit_fails(local_test_database_url):
    """Exercise the repair branch in a disposable database with a synthetic identity."""
    database = "qrfacile_test_repair_" + uuid4().hex
    identifier = sql.Identifier(database)
    migration = MIGRATION.read_text(encoding="utf-8")
    # Keep both identity checks. Replace only the expected value in this local copy.
    synthetic, replacements = re.subn(
        r"(?<=discarded_fingerprint IS DISTINCT FROM )'[0-9a-f]{32}'",
        "md5('LAB|2026|SIM')",
        migration,
    )
    assert replacements == 1
    with psycopg.connect(local_test_database_url, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(identifier))
        try:
            with psycopg.connect(local_test_database_url, dbname=database, autocommit=True) as conn:
                assert conn.execute("SELECT current_database()").fetchone() == (database,)
                conn.execute("SELECT set_config('qrfacile.target_database', current_database(), false)")
                conn.execute("""
                    CREATE TABLE qr_wines (
                        id bigint PRIMARY KEY, qr_item_id bigint NOT NULL, winery_id bigint,
                        wine_master_id bigint, qr_duration_years int, wine_name text,
                        vintage text, lot text, ingredients_json jsonb, nutrition_json jsonb,
                        allergens_json jsonb, recycling_json jsonb, label_image_path text
                    );
                    INSERT INTO qr_wines (id, qr_item_id, winery_id, wine_master_id,
                        qr_duration_years, wine_name, vintage, lot)
                    VALUES (7,22,4,5,25,'LAB','2026','SIM'), (8,22,4,5,25,'LAB','2026','SIM');
                    CREATE TABLE wine_nutrition (wine_id bigint REFERENCES qr_wines);
                    CREATE TABLE wine_ingredients (wine_id bigint REFERENCES qr_wines);
                    CREATE TABLE wine_allergens (wine_id bigint REFERENCES qr_wines);
                    CREATE TABLE wine_recycle_items (wine_id bigint REFERENCES qr_wines);
                    CREATE TABLE wine_meta (wine_id bigint REFERENCES qr_wines);
                    CREATE TABLE wine_compliance_replays (wine_id bigint REFERENCES qr_wines);
                    CREATE TABLE wine_assets (wine_id bigint REFERENCES qr_wines, file_name text);
                    CREATE TABLE wine_labels (wine_id bigint REFERENCES qr_wines, label text);
                    CREATE TABLE publish_override_requests (
                        wine_id bigint, status text, created_at bigint, updated_at bigint
                    );
                    INSERT INTO wine_assets VALUES (8,'front'),(8,'back');
                    INSERT INTO wine_labels VALUES (8,'LAB');
                    INSERT INTO wine_compliance_replays VALUES (8);
                    -- The application supplies epoch seconds. Its clock can be ahead
                    -- of PostgreSQL, which timestamps the migration audit itself.
                    INSERT INTO publish_override_requests
                    SELECT 8, status, db_epoch - 60, db_epoch + skew
                    FROM (VALUES ('pending', 24), ('approved', -12)) AS requests(status, skew)
                    CROSS JOIN (SELECT floor(extract(epoch FROM now()))::bigint AS db_epoch) AS clock;
                    CREATE TABLE audit_log (
                        user_id bigint, role text, action text, entity_type text, entity_id bigint,
                        ip inet, user_agent text, meta jsonb, created_at timestamptz,
                        CONSTRAINT lab_audit_rejected CHECK (action IS NULL)
                    );
                """)

                def snapshot():
                    return conn.execute("""
                        SELECT (SELECT jsonb_agg(q ORDER BY id) FROM qr_wines q),
                               (SELECT jsonb_agg(a ORDER BY file_name) FROM wine_assets a),
                               (SELECT jsonb_agg(l) FROM wine_labels l),
                               (SELECT jsonb_agg(c) FROM wine_compliance_replays c),
                               (SELECT jsonb_agg(p ORDER BY status) FROM publish_override_requests p),
                               (SELECT count(*) FROM pg_constraint WHERE conrelid='qr_wines'::regclass
                                AND conname='uq_qr_wines_qr_item_id'),
                               (SELECT count(*) FROM audit_log)
                    """).fetchone()

                before = snapshot()
                assert before[-2:] == (0, 0)
                with pytest.raises(psycopg.errors.RaiseException, match="duplicate identity validation failed"):
                    conn.execute(migration)
                conn.execute("ROLLBACK")
                assert snapshot() == before

                with pytest.raises(psycopg.errors.CheckViolation) as failure:
                    conn.execute(synthetic)
                assert failure.value.diag.constraint_name == "lab_audit_rejected"
                conn.execute("ROLLBACK")
                assert snapshot() == before

                conn.execute("ALTER TABLE audit_log DROP CONSTRAINT lab_audit_rejected")
                original_audit = None
                for _ in range(2):
                    conn.execute(synthetic)
                    after = snapshot()
                    assert after[0] == [before[0][1]]
                    assert after[0][0]["id"] == 8
                    assert after[1:5] == before[1:5]
                    assert after[-2:] == (1, 1)
                    audit = conn.execute("""
                        SELECT meta->>'deleted_empty_wine_id', meta->>'kept_wine_id', created_at, meta
                        FROM audit_log WHERE entity_id=22
                    """).fetchone()
                    assert audit[:2] == ("7", "8")
                    assert audit[2] is not None
                    if original_audit is None:
                        original_audit = audit
                    else:
                        assert audit == original_audit
        finally:
            admin.execute(sql.SQL("DROP DATABASE {}").format(identifier))
