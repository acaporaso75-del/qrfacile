#!/usr/bin/env python3
"""Controlla lo spazio disponibile sul disco dei backup, senza aprire alcun file di backup."""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="Cartella esistente sul disco dei backup")
    parser.add_argument("floor_bytes", type=int, help="Avvisa se i byte disponibili sono pari o inferiori")
    args = parser.parse_args(argv)
    try:
        valid = args.directory.is_absolute() and args.floor_bytes >= 0 and args.directory.is_dir()
        free = shutil.disk_usage(args.directory).free if valid else None
    except OSError:
        free = None
    if free is None:
        print("BACKUP_FREE_SPACE_ERROR percorso, soglia o lettura non validi", file=sys.stderr)
        return 2
    if free <= args.floor_bytes:
        print(f"BACKUP_FREE_SPACE_ALERT free_bytes={free} floor_bytes={args.floor_bytes}", file=sys.stderr)
        return 1
    print(f"BACKUP_FREE_SPACE_OK free_bytes={free} floor_bytes={args.floor_bytes}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
