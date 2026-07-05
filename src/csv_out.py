"""records.csv writer + the idempotency ledger.

The CSV itself is the ledger: each row carries the source file's SHA-256, and
on startup the existing hashes are loaded so a re-dropped file is recognised
and never produces a second row. Written as UTF-8 with BOM so Excel opens it
cleanly; the csv module handles quoting.
"""

import csv
import hashlib
from pathlib import Path
from typing import Any


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_ledger(csv_path: Path, columns: list[str]) -> set[str]:
    """Returns the set of already-processed SHA-256 hashes. Refuses to run
    against a CSV whose header does not match the current config — that means
    fields changed; the old file must be renamed away first, not corrupted."""
    if not csv_path.exists():
        return set()
    with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames is None:  # empty file
            return set()
        if list(reader.fieldnames) != columns:
            raise SystemExit(
                f"{csv_path} has columns {reader.fieldnames} but the current "
                f"config expects {columns}. The extraction fields have changed "
                "- move or rename the old CSV, then re-run."
            )
        return {row["sha256"] for row in reader if row.get("sha256")}


def append_row(csv_path: Path, columns: list[str], row: dict[str, Any]) -> None:
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    new_file = not csv_path.exists() or csv_path.stat().st_size == 0
    with csv_path.open("a", encoding="utf-8-sig" if new_file else "utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=columns, quoting=csv.QUOTE_MINIMAL)
        if new_file:
            writer.writeheader()
        writer.writerow({k: ("" if v is None else v) for k, v in row.items()})
