"""Local mTLS sink for connector QA only. No outbound delivery."""

import json
import os
import secrets
import ssl
import subprocess
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

from qrfacile_app.shield.events import deliver

if os.getenv("APP_ENV") != "test":
    raise SystemExit(2)
received = []


class Sink(BaseHTTPRequestHandler):
    def log_message(self, *args):
        return

    def do_POST(self):
        message = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        assert self.connection.getpeercert()
        assert self.headers["Idempotency-Key"] == message["event_id"]
        received.append(message)
        self.send_response(202)
        self.end_headers()


with (
    tempfile.TemporaryDirectory() as folder,
    HTTPServer(("127.0.0.1", 0), Sink) as server,
):
    crt = str(Path(folder) / "qa.pem")
    key = str(Path(folder) / "qa.key")
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-days",
            "1",
            "-subj",
            "/CN=qa",
            "-addext",
            "subjectAltName=IP:127.0.0.1",
            "-keyout",
            key,
            "-out",
            crt,
        ],
        check=True,
        stderr=subprocess.DEVNULL,
    )
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(crt, key)
    ctx.load_verify_locations(crt)
    ctx.verify_mode = ssl.CERT_REQUIRED
    server.socket = ctx.wrap_socket(server.socket, server_side=True)
    thread = threading.Thread(target=server.handle_request, daemon=True)
    thread.start()
    event = {
        "environment": "test",
        "event_id": secrets.token_hex(16),
        "incident": "SHIELD_UPLOAD_REJECTED",
    }
    with patch.dict(
        os.environ,
        SHIELD_MARTA_TEST_URL=f"https://127.0.0.1:{server.server_port}/test",
        SHIELD_CA=crt,
        SHIELD_CERT=crt,
        SHIELD_KEY=key,
    ):
        deliver(event)
    thread.join(5)
    assert received == [event]
    print("PASS local mTLS sink, authenticated and acknowledged")
