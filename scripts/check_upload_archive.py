"""Read-only local scan of stored uploads. No names or contents in the report."""

import os
import subprocess
import sys
from pathlib import Path


def scan_tree(root):
    if not root.is_absolute() or not root.is_dir() or root.is_symlink():
        raise OSError("invalid upload root")
    clean = rejected = errors = 0
    config = os.getenv("SHIELD_CLAMD_CONFIG")
    options = ["--config-file=" + config] if config else []

    def stop(exc):
        raise exc

    for directory, dirs, names in os.walk(root, onerror=stop, followlinks=False):
        errors += sum((Path(directory) / d).is_symlink() for d in dirs)
        for name in names:
            path = Path(directory) / name
            try:
                if (
                    path.is_symlink()
                    or not path.is_file()
                    or path.stat().st_size > (20 << 20)
                ):
                    errors += 1
                    continue
                with path.open("rb") as file:
                    result = subprocess.run(
                        [
                            "/usr/bin/clamdscan",
                            *options,
                            "--stream",
                            "--no-summary",
                            "-",
                        ],
                        stdin=file,
                        capture_output=True,
                        timeout=30,
                        check=False,
                    )
                if result.returncode == 0 and b"stream: OK" in result.stdout:
                    clean += 1
                elif result.returncode == 1:
                    rejected += 1
                else:
                    errors += 1
            except (OSError, subprocess.TimeoutExpired):
                errors += 1
    print(f"UPLOAD_ARCHIVE clean={clean} rejected={rejected} errors={errors}")
    return 2 if errors else int(rejected > 0)


if __name__ == "__main__":
    if (
        os.getenv("APP_ENV") not in {"staging", "test"}
        or os.getenv("SHIELD_HISTORICAL_SCAN_ENABLED") != "1"
    ):
        sys.exit(2)
    try:
        sys.exit(scan_tree(Path(os.environ["UPLOADS_DIR"])))
    except (KeyError, OSError):
        sys.exit(2)
