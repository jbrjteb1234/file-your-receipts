"""File-away: archive renames, failed moves, duplicate parking.

Nothing is ever deleted and nothing stays in the inbox: a processed original
becomes archive/YYYY/MM/<date>_<vendor>_<amount>.<ext>, a failed one moves
untouched to failed/, a re-dropped duplicate parks in archive/duplicates/.
All destinations are collision-safe (_2, _3, ...).
"""

import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_SANITISE = re.compile(r"[^A-Za-z0-9]+")
# Windows resolves these basenames to devices regardless of extension, so a
# file called NUL.pdf would silently write to the null device. Prefix them.
_RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


def sanitise(text: str, fallback: str, max_len: int = 40) -> str:
    cleaned = _SANITISE.sub("-", text).strip("-")[:max_len].strip("-")
    if not cleaned:
        return fallback
    if cleaned.upper() in _RESERVED:
        return f"_{cleaned}"
    return cleaned


def archive_name(values: dict[str, Any], ext: str) -> str:
    date_part = str(values.get("date") or "undated")
    vendor_part = sanitise(str(values.get("vendor") or ""), "unknown-vendor")
    amount = values.get("amount")
    amount_part = str(amount) if amount is not None else "unknown-amount"
    return f"{date_part}_{vendor_part}_{amount_part}{ext.lower()}"


def archive_subdir(values: dict[str, Any]) -> str:
    """archive/YYYY/MM from the document date; undated docs file under the
    month they were processed (organisational only — the CSV stays honest)."""
    doc_date = values.get("date")
    if doc_date:
        year, month, _ = str(doc_date).split("-")
    else:
        now = datetime.now(timezone.utc)
        year, month = f"{now.year:04}", f"{now.month:02}"
    return f"{year}/{month}"


def reserve(dest_dir: Path, name: str) -> Path:
    """Creates dest_dir and returns a collision-free destination path, so the
    final location is known BEFORE the CSV row referencing it is written."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / name
    if not dest.exists():
        return dest
    n = 2
    while True:
        candidate = dest.with_name(f"{dest.stem}_{n}{dest.suffix}")
        if not candidate.exists():
            return candidate
        n += 1


def move(src: Path, dest_dir: Path, name: str | None = None) -> Path:
    dest = reserve(dest_dir, name or src.name)
    shutil.move(str(src), str(dest))
    return dest
