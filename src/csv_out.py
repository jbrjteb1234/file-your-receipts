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


class ColumnsChangedError(RuntimeError):
    """A CSV's header no longer matches the config's columns."""


class OutputLockedError(RuntimeError):
    """An output CSV cannot be written (most often: open in Excel)."""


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
            raise ColumnsChangedError(
                f"{csv_path} has columns {reader.fieldnames} but the current "
                f"config expects {columns}. The extraction fields have changed "
                "- move or rename the old CSV, then re-run."
            )
        return {row["sha256"] for row in reader if row.get("sha256")}


def check_header(csv_path: Path, columns: list[str], what: str) -> None:
    """Same refusal as load_ledger, for CSVs that don't feed the ledger."""
    if not csv_path.exists():
        return
    with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
        fieldnames = csv.DictReader(f).fieldnames
    if fieldnames is not None and list(fieldnames) != columns:
        raise ColumnsChangedError(
            f"{csv_path} ({what}) has columns {fieldnames} but the current "
            f"config expects {columns}. The extraction fields have changed "
            "- move or rename the old CSV, then re-run."
        )


def assert_writable(csv_path: Path, what: str) -> None:
    """Pre-flight: fail loudly BEFORE any paid extraction if the output CSV
    can't be written — most often because it is open in Excel, which holds a
    write lock. Without this the pipeline would pay Claude, then be unable to
    record the result, and (under --watch) re-bill the same file every cycle.
    Opening in append mode never truncates, so an existing CSV is untouched."""
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with csv_path.open("a", encoding="utf-8"):
            pass
    except OSError as err:
        raise OutputLockedError(
            f"cannot write {csv_path} ({what}) — is it open in Excel? "
            f"Close it and the file will be processed on the next pass. [{err}]"
        )


def _defuse(value: Any) -> Any:
    """Excel evaluates cells starting with = + - @ (or tab/CR) as formulas.
    Extracted text now arrives from a semi-public email address, so any such
    string gets a leading apostrophe (Excel's own escape). Decimals/None pass
    through untouched, which keeps negative amounts clean."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


def append_row(csv_path: Path, columns: list[str], row: dict[str, Any]) -> None:
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    new_file = not csv_path.exists() or csv_path.stat().st_size == 0
    with csv_path.open("a", encoding="utf-8-sig" if new_file else "utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=columns, quoting=csv.QUOTE_MINIMAL)
        if new_file:
            writer.writeheader()
        writer.writerow({k: ("" if v is None else _defuse(v)) for k, v in row.items()})
