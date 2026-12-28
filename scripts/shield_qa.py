"""Isolated QA only. Run from repository root with PYTHONPATH=. and APP_ENV=test."""

import io
import json
import os
import secrets
import sys
import time
from pathlib import Path
from unittest.mock import patch

import psycopg
from fastapi import HTTPException, Request
from PIL import Image
from reportlab.pdfgen.canvas import Canvas
from starlette.datastructures import UploadFile

from qrfacile_app.db import pg
from qrfacile_app.modules.public import link_public
from qrfacile_app.shield import admin, digest, events, files, urls, worker
from qrfacile_app.upload_guard import scan, Refused

DSN = "postgresql://qa@127.0.0.1:55439/shield_synthetic"
A = "https://a.example/"
B = "https://b.example/"
REQ = Request(
    {
        "type": "http",
        "headers": [],
        "path": "/d/synthetic",
        "method": "GET",
        "query_string": b"",
    }
)


def setup(*, migrate=True):
    if (
        os.getenv("APP_ENV") != "test"
        or not sys.flags.optimize == 0
        or os.getenv("SHIELD_ISOLATED_QA") != "1"
    ):
        raise SystemExit("Isolated test only")
    schema = "synthetic_" + secrets.token_hex(6)
    os.environ.update(
        DATABASE_URL=DSN,
        PGOPTIONS="-c search_path=" + schema,
        SHIELD_ENABLED="1",
        SHIELD_ENFORCEMENT_MODE="ENFORCE",
        SHIELD_CLAMAV_ENABLED="1",
        SHIELD_URL_CHECK_ENABLED="1",
        SHIELD_QUARANTINE_ENABLED="1",
        SHIELD_MARTA_ENABLED="1",
        SHIELD_PSEUDONYM_KEY=secrets.token_hex(32),
        SHIELD_REPUTATION_PROVIDER="local",
        SHIELD_NOTIFICATIONS_ENABLED="0",
    )
    with psycopg.connect(DSN, autocommit=True) as db:
        db.execute(
            psycopg.sql.SQL("CREATE SCHEMA {}").format(psycopg.sql.Identifier(schema))
        )
        for _ in range(2 if migrate else 0):
            db.execute(Path("sql/2026_shield_v1.sql").read_text())
        db.execute("""CREATE TABLE users(id bigint,email_verified bool,created_at bigint);
            INSERT INTO users VALUES(1,true,1),(2,false,1);
            CREATE TABLE qr_items(id bigint PRIMARY KEY,owner_user_id bigint,qr_type text,slug text,status text,
                payload jsonb,updated_at bigint,module text,stats_level text);
            INSERT INTO qr_items VALUES(1,1,'external','synthetic','attiva','{"url":"https://a.example/"}',0,'link','none'),
                (2,2,'external','other','attiva','{"url":"https://a.example/"}',0,'link','none');""")
    print("SCHEMA", schema, flush=True)


def uploads():
    print("ENGINE", files.health(), flush=True)
    for fmt in ("JPEG", "PNG", "PDF"):
        stream = io.BytesIO()
        if fmt == "PDF":
            pdf = Canvas(stream)
            pdf.drawString(40, 40, "Synthetic")
            pdf.save()
        else:
            Image.new("RGB", (640, 480), "blue").save(stream, fmt)
        stream.seek(0)
        start = time.perf_counter()
        assert (
            files.screen(
                UploadFile(stream, filename="sample." + fmt.lower()),
                "pdf" if fmt == "PDF" else "image",
                1,
            )
            == "CLEAN"
        )
        print("PASS", fmt, round(1000 * (time.perf_counter() - start), 2), flush=True)
    for failure in (OSError("OFFLINE"), OSError("SIGNATURES_OUTDATED"), TimeoutError()):
        stream = io.BytesIO()
        Image.new("RGB", (36, 36)).save(stream, "PNG")
        stream.seek(0)
        with patch.object(files, "health", side_effect=failure):
            try:
                files.screen(UploadFile(stream, filename="sample.png"), "image", 1)
                raise AssertionError
            except Refused as exc:
                assert exc.status == 503
    with pg() as db:
        rows = db.execute(
            "SELECT id FROM shield_scans WHERE state='ERROR' AND tenant=1"
        ).fetchall()
        assert len(rows) == 3 and all(
            files.private_path(1, r["id"]).is_file() for r in rows
        )
    print("PASS offline stale timeout held", flush=True)
    assert files.rescan(rows[0]["id"], 1) == "CLEAN"
    # EICAR standard test string exists in memory only, never on disk.
    sample = (
        b"X5O!P%@AP[4"
        + bytes([92])
        + b"PZX54(P^)7CC)7}$"
        + "EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*".encode()
    )
    assert len(sample) == 68
    try:
        scan(io.BytesIO(sample))
        raise AssertionError
    except Refused as exc:
        assert exc.status == 451
    print("PASS EICAR INSTREAM", flush=True)


def decisions():
    with pg() as db:
        cur = db.cursor()
        for value in (A, B):
            cur.execute(
                "INSERT INTO shield_rules VALUES(1,%s,'VERIFIED',now()+interval '24 hours',7)",
                (digest(value),),
            )
        assert urls.rate(cur, {"id": 1}, 8, "CREATE")
        assert not urls.rate(cur, {"id": 2}, 8, "CREATE")
        for value in (A, B):
            assert urls.check(cur, 1, 1, 1, value, "EDIT")
            cur.execute(
                "UPDATE qr_items SET payload=jsonb_build_object('url',%s::text) WHERE id=1",
                (value,),
            )
            assert urls.allowed(cur, 1, value)
        assert not urls.allowed(cur, 1, A)
        assert not urls.restore(cur, 1, 2, 1, 7)
        assert urls.restore(cur, 1, 1, 1, 7)
        assert urls.allowed(cur, 1, A)
        cur.execute("DELETE FROM shield_rules WHERE digest=%s", (digest(A),))
        with patch.dict(os.environ, SHIELD_REPUTATION_PROVIDER="unavailable"):
            assert not urls.recheck(cur, 1)
            assert urls.allowed(cur, 1, A)
            assert not urls.check(cur, 1, 1, 1, "https://unknown.example/", "EDIT")
        cur.execute(
            "INSERT INTO shield_rules VALUES(1,%s,'BLOCKED','infinity',7)", (digest(A),)
        )
        assert not urls.allowed(cur, 1, A)
        assert not urls.recheck(cur, 1)
        assert not urls.restore(cur, 1, 1, 1, 7)
        assert urls.allowed(cur, 2, A)
        assert (
            db.execute("SELECT status FROM qr_items WHERE id=1").fetchone()["status"]
            == "sospesa"
        )
        assert (
            db.execute(
                "SELECT count(*) n FROM shield_versions WHERE actor=7 AND reason='RESTORE'"
            ).fetchone()["n"]
            == 1
        )
        cur.execute(
            "INSERT INTO shield_rules VALUES(2,%s,'VERIFIED',now()+interval '24 hours',7)",
            (digest(A),),
        )
        assert urls.check(cur, 2, 2, 2, A, "PUBLISH")
    print(
        "PASS permissions email versions rollback outage block audit tenant", flush=True
    )


def outbox():
    with pg() as db:
        cur = db.cursor()
        a = events.emit(cur, "UPLOAD_REJECTED", "SYNTHETIC", "HELD", 1)
        assert a == events.emit(cur, "UPLOAD_REJECTED", "SYNTHETIC", "HELD", 1)
        assert not events.dispatch(cur, lambda data: (_ for _ in ()).throw(OSError()))
    received = []
    with pg() as db:
        assert (
            db.execute("UPDATE shield_outbox SET due=now() WHERE attempts=1").rowcount
            == 1
        )
    start = time.perf_counter()
    for _ in range(100):
        with pg() as db:
            if not events.dispatch(db.cursor(), received.append):
                break
    assert len(received) > 1 and len({x["event_id"] for x in received}) == len(received)
    assert not any(
        v in json.dumps(received)
        for v in ("https://", "@", "sample.png", os.environ["SHIELD_PSEUDONYM_KEY"])
    )
    print(
        "PASS outbox simulated",
        len(received),
        "in_ms",
        round(1000 * (time.perf_counter() - start)),
        flush=True,
    )


def interface():
    with patch.dict(os.environ, SHIELD_MARTA_ENABLED="0"):
        worker.tick()
    with patch.object(admin, "require_any_role", side_effect=HTTPException(403)):
        try:
            admin.dashboard(REQ)
            raise AssertionError
        except HTTPException as exc:
            assert exc.status_code == 403
    with patch.object(admin, "require_any_role", return_value={"id": 7}):
        for days in (1, 7, 30):
            page = admin.dashboard(REQ, days)
            assert b"QRFACILE Shield" in page.body
        Path("../dashboard.html").write_bytes(page.body)
        assert b"counts" in admin.dashboard(REQ, export=True).body
    print("PASS dashboard", flush=True)


def multipart():
    import asyncio
    from qrfacile_app.upload_guard import UploadGuard
    from qrfacile_app.uploads_routes import _serve_upload
    from qrfacile_app.services.storage import get_uploads_dir

    async def exercise(body):
        sent = []

        async def send(message):
            sent.append(message)

        async def receive():
            return {"type": "http.request", "body": body, "more_body": False}

        async def downstream(scope, receive, send):
            assert await Request(scope, receive).body() == body
            await send({"status": 201})

        scope = {
            "type": "http",
            "method": "POST",
            "path": "/app/fixture",
            "headers": [(b"content-type", b"multipart/form-data; boundary=fixture")],
        }
        with patch("qrfacile_app.auth_core._session_user_id", return_value=1):
            await UploadGuard(downstream)(scope, receive, send)
        return sent[0]["status"]

    def body(blob):
        return (
            b'--fixture\r\nContent-Disposition: form-data; name="image"; filename="sample.png"\r\n'
            b"Content-Type: image/png\r\n\r\n" + blob + b"\r\n--fixture--\r\n"
        )

    f = io.BytesIO()
    Image.new("RGB", (16, 16)).save(f, "PNG")
    assert asyncio.run(exercise(body(f.getvalue()))) == 201
    assert asyncio.run(exercise(body(b"invalid"))) == 422
    with patch.object(files, "health", side_effect=TimeoutError()):
        assert asyncio.run(exercise(body(f.getvalue()))) == 503
    with pg() as db:
        ref = db.execute(
            "SELECT id FROM shield_scans WHERE state='ERROR' LIMIT 1"
        ).fetchone()["id"]
    held = files.private_path(1, ref)
    assert held.exists() and not held.is_relative_to(get_uploads_dir().resolve())
    try:
        _serve_upload("1/" + str(ref))
        raise AssertionError
    except HTTPException as exc:
        assert exc.status_code == 404
    print("PASS multipart accepted rejected suspended private", flush=True)


def reputation():
    from qrfacile_app.shield.providers import phishtank

    start = time.perf_counter()
    with pg() as db:
        cur = db.cursor()
        assert (
            phishtank(
                cur,
                io.BytesIO(
                    b'[{"url":"https://b.example/","online":"yes","verified":"yes"}]'
                ),
            )
            == 1
        )
        assert urls.local(cur, 2, B) == "BLOCKED"
        assert urls.local(cur, 2, A) == "VERIFIED"
    assert link_public(REQ, "synthetic").status_code == 404
    assert link_public(REQ, "other").status_code == 302
    print(
        "PASS feed two decisions and two public reads ms",
        round(1000 * (time.perf_counter() - start), 2),
        flush=True,
    )


def bench():
    for setting in ("DISABLED", "ENFORCE"):
        times = []
        with patch.dict(os.environ, SHIELD_ENFORCEMENT_MODE=setting):
            for _ in range(105):
                start = time.perf_counter()
                response = link_public(REQ, "other")
                assert response.status_code == 302 and response.headers["location"] == A
                times.append(1000 * (time.perf_counter() - start))
        print(
            "P50 P95 P99 ms",
            setting,
            [round(sorted(times[5:])[n], 3) for n in (49, 94, 98)],
            flush=True,
        )


if __name__ == "__main__":
    setup()
    for phase in (decisions, outbox, uploads, multipart, interface, reputation, bench):
        phase()
