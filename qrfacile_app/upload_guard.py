"""Screen multipart uploads in private temporary storage before routing."""

import asyncio
import hashlib
import logging
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.requests import Request
from starlette.responses import PlainTextResponse

from .upload_budget import account_budget

log = logging.getLogger("qrfacile.upload")
MIB = 1024 * 1024
MAX_BODY = 64 * MIB
MAX_FILE = 20 * MIB
CHUNK = 65536
SOCKET = os.getenv("SHIELD_SOCKET","/run/clamav/clamd.ctl")


class Refused(Exception):
    def __init__(self, status, message):
        self.status = status
        self.message = message


def scan(stream):
    """Use only the local daemon. Errors and unrecognised answers never pass."""
    stream.seek(0)
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
        conn.settimeout(12)
        conn.connect(SOCKET)
        conn.sendall(b"zINSTREAM\0")
        while data := stream.read(CHUNK):
            conn.sendall(struct.pack("!I", len(data)) + data)
        conn.sendall(bytes(4))
        result = bytearray()
        while len(result) <= 1024 and not result.endswith(b"\0"):
            part = conn.recv(1024)
            if not part:
                break
            result.extend(part)
        if result.endswith(b" FOUND\0"):
            if b"Exceeded" in result:
                raise OSError("SCAN_LIMIT")
            raise Refused(451, "File bloccato dal controllo di sicurezza.")
        if result != b"stream: OK\0":
            raise OSError("scanner unavailable")
    stream.seek(0)


def inspect_file(name, stream):
    scan(stream)
    if name == "pdf":
        stream.seek(0)
        check = subprocess.run(
            [sys.executable, "-I", "-B", str(Path(__file__).with_name("pdf_check.py"))],
            stdin=stream,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=10,
            check=False,
            env={k: os.environ[k] for k in ("PATH", "SYSTEMROOT") if k in os.environ},
        )
        if check.returncode:
            raise Refused(
                422,
                "PDF non accettato. Esporta un PDF statico senza allegati o protezioni.",
            )


class UploadGuard:
    def __init__(self, app):
        self.app = app
        self.busy = asyncio.Semaphore(2)
        self.windows = {}

    def limit(self, req):
        now = int(time.monotonic() // 60)
        key = hashlib.sha256(req.cookies.get("session_token", "").encode()).digest()
        if len(self.windows) >= 4096:
            self.windows = {k: v for k, v in self.windows.items() if v[0] == now}
        window, count = self.windows.get(key, (now, 0))
        count = count + 1 if window == now else 1
        if count > 40 or (key not in self.windows and len(self.windows) >= 4096):
            raise Refused(429, "Troppi caricamenti. Riprova tra un minuto.")
        self.windows[key] = (now, count)

    async def __call__(self, scope, receive, send):
        # /logout non accetta file e non legge mai un multipart: un modulo rotto non deve impedire di uscire.
        if scope["type"] != "http" or scope["path"] == "/logout":
            return await self.app(scope, receive, send)
        req = Request(scope, receive)
        types = req.headers.getlist("content-type")
        if not any("multipart" in value.lower() for value in types):
            return await self.app(scope, receive, send)
        async with self.busy:
            with tempfile.SpooledTemporaryFile(max_size=MIB) as spool:

                async def replay():
                    data = await run_in_threadpool(spool.read, CHUNK)
                    return {
                        "type": "http.request",
                        "body": data,
                        "more_body": bool(data),
                    }

                try:
                    if (
                        len(types) != 1
                        or types[0].split(";")[0].strip().lower()
                        != "multipart/form-data"
                    ):
                        raise Refused(400, "Formato di caricamento non valido.")
                    self.limit(req)
                    if shutil.disk_usage(tempfile.gettempdir()).free < 512 * MIB:
                        raise Refused(503, "Caricamenti temporaneamente sospesi.")
                    async with asyncio.timeout(60):
                        total = 0
                        async for data in req.stream():
                            total += len(data)
                            if total > MAX_BODY:
                                raise Refused(413, "Caricamento troppo grande.")
                            await run_in_threadpool(spool.write, data)
                    spool.seek(0)
                    parsed = Request(scope, replay)
                    try:
                        form = await parsed.form(max_files=16, max_fields=512)
                    except Exception as exc:
                        raise Refused(
                            400, "Modulo non valido o troppo grande."
                        ) from exc
                    try:
                        size = sum(
                            x.size or 0
                            for _, x in form.multi_items()
                            if isinstance(x, UploadFile)
                        )
                        if size:
                            status = await run_in_threadpool(
                                account_budget,
                                req.cookies.get("session_token", ""),
                                size,
                            )
                            if status == 401:
                                raise Refused(
                                    401, "Sessione scaduta. Accedi e riprova."
                                )
                            if status == 429:
                                raise Refused(
                                    429,
                                    "Limite di caricamento raggiunto. Riprova più tardi.",
                                )
                        from .shield.files import screen, purpose
                        from .auth_core import _session_user_id

                        uid = (
                            await run_in_threadpool(
                                _session_user_id, req.cookies.get("session_token", "")
                            )
                            if size
                            else None
                        )
                        if size and not uid:
                            raise Refused(401, "Sessione richiesta.")
                        for name, upload in form.multi_items():
                            if isinstance(upload, UploadFile) and upload.size:
                                if upload.size > MAX_FILE:
                                    raise Refused(413, "File troppo grande.")
                                await run_in_threadpool(
                                    screen,
                                    upload,
                                    purpose(req.url.path, name),
                                    uid or 0,
                                )
                    finally:
                        await form.close()
                except (
                    Refused,
                    OSError,
                    subprocess.TimeoutExpired,
                    AttributeError,
                ) as exc:
                    error = (
                        exc
                        if isinstance(exc, Refused)
                        else Refused(
                            503, "Verifica file non disponibile. Riprova più tardi."
                        )
                    )
                    log.warning("upload_blocked status=%d", error.status)
                    from .shield import mode

                    if mode() == "ENFORCE" or error.status in (400, 413, 429, 451):
                        return await PlainTextResponse(error.message, error.status)(
                            scope, receive, send
                        )
                spool.seek(0)
                done = False

                async def forward():
                    nonlocal done
                    if done:
                        return await receive()
                    msg = await replay()
                    done = not msg["more_body"]
                    return msg

                await self.app(scope, forward, send)
