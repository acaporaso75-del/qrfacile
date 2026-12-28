import datetime as dt
import hashlib
import os
import shutil
import socket
import subprocess
import time
import uuid
import zipfile
from pathlib import Path

from PIL import Image

from ..db import pg
from ..services.storage import get_uploads_dir
from ..upload_guard import MIB, SOCKET, Refused, inspect_file
from . import flag
from .events import emit

TYPES = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG", ".webp": "WEBP"}


def health():
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(3)
        s.connect(SOCKET)
        s.sendall(b"zVERSION\0")
        version = s.recv(256).rstrip(b"\0").decode("ascii")
    try:
        engine, number, date = version.split("/")
        stamp = dt.datetime.strptime(date, "%a %b %d %H:%M:%S %Y").astimezone()
        if not engine.startswith("ClamAV ") or not number.isdigit():
            raise ValueError
    except ValueError as exc:
        raise OSError("INVALID_VERSION") from exc
    if (
        not -3600
        <= (dt.datetime.now(dt.timezone.utc) - stamp).total_seconds()
        <= 3600 * int(os.getenv("SHIELD_SIGNATURE_HOURS", "48"))
    ):
        raise OSError("SIGNATURES_OUTDATED")
    return version


def purpose(path, name):
    if path == "/app/wine-formats/import" and name == "file":
        return "xlsx"
    if name == "pdf_file" or (name == "file" and path.endswith("/stampa/controlla")):
        return "pdf"
    return "image"


def validate(stream, ext, kind):
    stream.seek(0, 2)
    if not 0 < stream.tell() <= (10 if kind == "pdf" else 20) * MIB:
        raise Refused(413, "Dimensione non ammessa.")
    stream.seek(0)
    try:
        if kind == "image" and ext in TYPES:
            with Image.open(stream, formats=[TYPES[ext]]) as im:
                if (
                    max(im.size) > 10000
                    or im.width * im.height > 24000000
                    or getattr(im, "is_animated", False)
                ):
                    raise ValueError
                im.verify()
        elif kind == "pdf" and ext == ".pdf" and stream.read(5) == b"%PDF-":
            pass
        elif kind == "xlsx" and ext == ".xlsx":
            with zipfile.ZipFile(stream) as book:
                entries = book.infolist()
                if (
                    len(entries) > 900
                    or sum(i.file_size for i in entries) > 64 * MIB
                    or "xl/workbook.xml" not in book.namelist()
                    or any(
                        i.flag_bits & 1
                        or i.filename.lower().endswith(".bin")
                        or ".." in i.filename
                        for i in entries
                    )
                ):
                    raise ValueError
        else:
            raise ValueError
    except (
        ValueError,
        SyntaxError,
        OSError,
        Image.DecompressionBombError,
        zipfile.BadZipFile,
    ) as exc:
        raise Refused(422, "Formato o struttura non ammessi.") from exc
    finally:
        stream.seek(0)


def private_path(tenant, ref):
    root = Path(os.environ.get("SHIELD_PRIVATE_DIR", ""))
    if (
        not flag("QUARANTINE_ENABLED")
        or not root.is_absolute()
        or root.is_symlink()
        or root.resolve() != root
    ):
        raise OSError("PRIVATE_STORAGE")
    from ..runtime_config import get_runtime_config

    for public in (
        get_runtime_config(validate=False).static_dir.resolve(),
        get_uploads_dir().resolve(),
        Path("static").resolve(),
        Path(__file__).resolve().parents[2],
    ):
        if root.is_relative_to(public) or public.is_relative_to(root):
            raise OSError("PRIVATE_STORAGE")
    if (
        not root.is_dir()
        or root.stat().st_mode & 0o077
        or shutil.disk_usage(root).free < 512 * MIB
    ):
        raise OSError("PRIVATE_STORAGE")
    folder = root / str(int(tenant))
    folder.mkdir(mode=0o700, exist_ok=True)
    if folder.is_symlink() or folder.stat().st_mode & 0o077:
        raise OSError("PRIVATE_STORAGE")
    return folder / str(uuid.UUID(str(ref)))


def screen(upload, kind, tenant):
    ref = uuid.uuid4()
    path = private_path(tenant, ref)
    ext = Path(upload.filename or "").suffix.lower()
    if ext not in (*TYPES, ".xlsx", ".pdf") or any(
        c in (upload.filename or "") for c in "/\\:\0"
    ):
        ext = ""
    with path.open("xb") as out:
        shutil.copyfileobj(upload.file, out)
    with path.open("rb") as f:
        checksum = hashlib.file_digest(f, "sha256").hexdigest()
    with pg() as conn:
        conn.execute(
            "INSERT INTO shield_scans(id,tenant,digest,state,purpose,ext) VALUES(%s,%s,%s,'PENDING',%s,%s)",
            (ref, tenant, checksum, kind, ext),
        )
    return rescan(ref, tenant)


def rescan(ref, tenant):
    path = private_path(tenant, ref)
    with pg() as conn:
        row = conn.execute(
            """UPDATE shield_scans SET state='SCANNING' WHERE id=%s AND tenant=%s
            AND state IN ('PENDING','ERROR','REVIEW_REQUIRED','QUARANTINED') RETURNING *""",
            (ref, tenant),
        ).fetchone()
        if not row:
            raise Refused(409, "Controllo non disponibile.")
    start = time.monotonic()
    event = None
    state = "ERROR"
    try:
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != row["digest"]:
                raise Refused(422, "Integrità non verificata.")
            validate(stream, row["ext"], row["purpose"])
            if not flag("CLAMAV_ENABLED"):
                raise OSError("DISABLED")
            health()
            inspect_file(row["purpose"], stream)
            if row["purpose"] == "image":
                stream.seek(0)
                with Image.open(stream, formats=[TYPES[row["ext"]]]) as im:
                    im.load()
        state = "CLEAN"
    except Refused as exc:
        state = "QUARANTINED" if exc.status == 451 else "REJECTED"
        event = "MALWARE_DETECTED" if state == "QUARANTINED" else "UPLOAD_REJECTED"
        raise
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        event = (
            "SIGNATURES_OUTDATED"
            if str(exc) == "SIGNATURES_OUTDATED"
            else "CLAMAV_OFFLINE"
        )
        raise Refused(503, "Verifica incompleta. File sospeso.") from exc
    finally:
        with pg() as conn:
            conn.execute(
                "UPDATE shield_scans SET state=%s,duration_ms=%s WHERE id=%s AND tenant=%s",
                (state, int((time.monotonic() - start) * 1000), ref, tenant),
            )
            if event:
                emit(conn.cursor(), event, state, "HELD", tenant, file=ref)
            if state in ("QUARANTINED", "ERROR"):
                emit(
                    conn.cursor(), "UPLOAD_QUARANTINED", state, "HELD", tenant, file=ref
                )
        if state in ("CLEAN", "REJECTED"):
            path.unlink()
    return state
