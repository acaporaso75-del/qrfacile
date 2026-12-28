"""Destructive steps confined to newly created synthetic DBs and temporary files."""

import hashlib
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

import psycopg
import requests
from PIL import Image

from qrfacile_app.db import pg
from qrfacile_app.shield import digest, urls
from scripts.shield_qa import A, setup

BASE = "postgresql://qa@127.0.0.1:55439/"


def database():
    name = "shield_restore_test_" + secrets.token_hex(8)
    with psycopg.connect(BASE + "postgres", autocommit=True) as db:
        db.execute("CREATE DATABASE " + name)
    return BASE + name


def probe(root, media, dsn, expected, enforce):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = str(sock.getsockname()[1])
    origin = "http://127.0.0.1:" + port
    env = {
        "APP_ENV": "test",
        "DATABASE_URL": dsn,
        "APP_ROOT": str(root),
        "UPLOADS_DIR": str(media),
        "STATIC_DIR": str(root / "static"),
        "TEMPLATES_DIR": str(root / "templates"),
        "APP_BASE_URL": origin,
        "PATH": os.environ["PATH"],
        "SHIELD_ENABLED": str(int(enforce)),
        "SHIELD_URL_CHECK_ENABLED": "1",
        "SHIELD_ENFORCEMENT_MODE": "ENFORCE" if enforce else "DISABLED",
    }
    with requests.Session() as client:
        client.trust_env = False
        proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "qrfacile_app.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                port,
                "--no-access-log",
                "--log-level",
                "warning",
            ],
            env=env,
            cwd=root,
        )
        try:

            def get(path):
                return client.get(origin + path, timeout=10, allow_redirects=False)

            for _ in range(240):
                if proc.poll() is not None:
                    raise RuntimeError("Application startup failed")
                try:
                    safe = get("/d/other")
                    break
                except requests.ConnectionError:
                    time.sleep(0.5)
            else:
                raise TimeoutError
            blocked = get("/d/synthetic")
            image = get("/uploads/qa.png")
            private = get("/uploads/held.bin")
            print(
                "HTTP",
                enforce,
                safe.status_code,
                blocked.status_code,
                image.status_code,
                private.status_code,
                flush=True,
            )
            assert safe.status_code == 302 and safe.headers["Location"] == A
            assert blocked.status_code == 404 and "Location" not in blocked.headers
            assert image.status_code == 200 and image.content == expected
            assert private.status_code == 404
        finally:
            proc.terminate()
            proc.wait(timeout=30)


def run(folder, archive, sha):
    assert hashlib.sha256(archive.read_bytes()).hexdigest() == sha.lower()
    setup(migrate=False)
    schema = os.environ.pop("PGOPTIONS").split("=")[-1]
    dsn = os.environ["DATABASE_URL"]
    # Reuse only the synthetic baseline table. No Shield migration in this backup.
    backup = folder / "baseline.dump"
    subprocess.run(["pg_dump", "-Fc", "-n", schema, "-f", backup, dsn], check=True)
    media = folder / "uploads"
    media.mkdir()
    Image.new("RGB", (32, 32), "blue").save(media / "qa.png")
    expected = (media / "qa.png").read_bytes()
    shutil.make_archive(str(folder / "media"), "zip", media)
    (folder / "held.bin").write_bytes(b"synthetic")
    os.environ["PGOPTIONS"] = "-c search_path=" + schema
    with pg() as db:
        db.execute(Path("sql/2026_shield_v1.sql").read_text())
        cur = db.cursor()
        cur.execute(
            "INSERT INTO shield_rules VALUES(2,%s,'VERIFIED',now()+interval '10 minutes',7)",
            (digest(A),),
        )
        assert urls.check(cur, 2, 2, 2, A, "PUBLISH")
        assert urls.recheck(cur, 2)
        assert db.execute(
            "SELECT v.valid_until=r.expires AS bounded FROM shield_versions v JOIN shield_rules r USING (tenant,digest)"
        ).fetchone()["bounded"]
        print("PASS expiry on publication and recheck", flush=True)
        cur.execute(
            "INSERT INTO shield_rules VALUES(1,%s,'BLOCKED','infinity',7)", (digest(A),)
        )
        assert not urls.recheck(cur, 1)
        blocked = db.execute(
            "SELECT id,owner_user_id,slug,payload FROM qr_items WHERE status='sospesa'"
        ).fetchall()
        assert len(blocked) == 1
    os.environ.pop("PGOPTIONS")
    probe(Path.cwd(), media, dsn + "?options=-csearch_path%3D" + schema, expected, True)
    restored = database()
    subprocess.run(["pg_restore", "-e", "-d", restored, backup], check=True)
    with psycopg.connect(restored) as db:
        db.execute("ALTER TABLE " + schema + ".qr_items SET SCHEMA public")
        db.execute("ALTER TABLE " + schema + ".users SET SCHEMA public")
        assert db.execute(
            "SELECT count(*) FROM qr_items WHERE status='attiva'"
        ).fetchone() == (2,)
        for item in blocked:
            assert (
                db.execute(
                    """UPDATE qr_items SET status='sospesa' WHERE id=%s AND owner_user_id=%s AND slug=%s AND payload->>'url'=%s""",
                    (
                        item["id"],
                        item["owner_user_id"],
                        item["slug"],
                        item["payload"]["url"],
                    ),
                ).rowcount
                == 1
            )
    root = folder / "restored"
    with tarfile.open(archive) as source:
        source.extractall(root, filter="data")
    assert not (root / "qrfacile_app/shield").exists()
    shutil.unpack_archive(folder / "media.zip", root / "uploads")
    probe(root, root / "uploads", restored, expected, False)
    print("PASS 32 isolated app, PostgreSQL, media, suspension and quarantine")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        run(Path(tmp), Path(sys.argv[1]), sys.argv[2])
