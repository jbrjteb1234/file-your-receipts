"""One pass over the inbox: every file ends the pass processed (CSV row +
archived), parked as a duplicate, or in failed/ — never deleted, never left
behind. A failure on one file is logged and the run continues.
"""

import shutil
import time
from datetime import datetime, timezone
from pathlib import Path

from . import csv_out, extraction_config, extractor, filer, settings
from .audit import audit, audit_error
from .extraction_config import ExtractionConfig


def run_once(cfg: ExtractionConfig, settle_seconds: float = 0.0) -> dict:
    inbox = settings.inbox_dir()
    inbox.mkdir(parents=True, exist_ok=True)
    columns = extraction_config.csv_columns(cfg)
    ledger = csv_out.load_ledger(settings.output_csv(), columns)
    csv_out.check_header(
        settings.review_csv(), extraction_config.review_columns(cfg), "review sheet"
    )

    summary = {"processed": 0, "failed": 0, "duplicates": 0, "flagged": 0,
               "errors": 0, "cost_usd": 0.0}
    for path in sorted(inbox.iterdir()):
        if path.is_dir() or path.name.startswith(".") or path.name == ".gitkeep":
            continue
        if settle_seconds and time.time() - path.stat().st_mtime < settle_seconds:
            continue  # possibly still being copied in; next poll gets it
        try:
            outcome_key, cost, flagged = _process_file(path, cfg, columns, ledger)
        except Exception as err:
            # Environmental failure (locked output CSV, disk, unexpected) — as
            # promised in the docstring, log it and carry on. The file is left
            # untouched in inbox/ for the next pass (NOT billed as a bad doc).
            audit_error("file_pass_error", file=path.name, error=str(err))
            summary["errors"] += 1
            continue
        summary[outcome_key] += 1
        summary["flagged"] += 1 if flagged else 0
        summary["cost_usd"] += cost or 0.0

    audit("run_complete", **{k: round(v, 4) if k == "cost_usd" else v for k, v in summary.items()})
    return summary


def _process_file(
    path: Path, cfg: ExtractionConfig, columns: list[str], ledger: set[str]
) -> tuple[str, float | None, bool]:
    size = path.stat().st_size
    audit("received", file=path.name, bytes=size)

    if size > settings.max_file_mb() * 1024 * 1024:
        return _fail(path, f"file exceeds MAX_FILE_MB ({settings.max_file_mb()} MB)")
    if path.suffix.lower() not in extractor.SUPPORTED_EXTENSIONS:
        return _fail(
            path,
            f"unsupported file type '{path.suffix or '(none)'}' "
            f"(supported: {', '.join(extractor.SUPPORTED_EXTENSIONS)})",
        )

    sha256 = csv_out.sha256_of(path)
    if sha256 in ledger:
        dest = filer.move(path, settings.archive_dir() / "duplicates")
        audit("duplicate_skipped", file=path.name, sha256=sha256, parked_at=str(dest))
        return "duplicates", None, False

    # Pre-flight the outputs BEFORE spending on extraction: if records.csv or
    # review.csv is locked (open in Excel) this raises OutputLockedError, the
    # loop leaves the file in inbox/, and no Claude call is made. Without this
    # the watcher would pay for extraction then fail to write, every cycle.
    csv_out.assert_writable(settings.output_csv(), "records.csv")
    csv_out.assert_writable(settings.review_csv(), "review.csv")

    try:
        extraction = extractor.extract(path, cfg)
    except Exception as err:  # any Claude/parse/IO failure: file survives in failed/
        return _fail(path, f"extraction failed: {err}")

    audit(
        "extracted",
        file=path.name,
        model=extraction.model,
        cost_usd=extraction.cost_usd,
        is_financial_document=extraction.is_financial_document,
        values={k: str(v) if v is not None else None for k, v in extraction.values.items()},
        confidences=extraction.confidences,
    )

    if not extraction.is_financial_document:
        return _fail(path, "not recognised as an invoice/receipt/bill", extraction.cost_usd)

    dest = filer.reserve(
        settings.archive_dir() / filer.archive_subdir(extraction.values),
        filer.archive_name(extraction.values, path.suffix),
    )
    row = {name: value for name, value in extraction.values.items()}
    row.update({f"{n}_confidence": f"{c:.2f}" for n, c in extraction.confidences.items()})
    row.update(
        source_file=path.name,
        archived_as=dest.relative_to(settings.archive_dir()).as_posix(),
        sha256=sha256,
        processed_at=datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
    )
    flagged = [
        n for n, c in extraction.confidences.items() if c < cfg.confidence_threshold
    ]

    # Order matters for crash-safety (no transactions on a filesystem):
    #   1. archive the original FIRST, so a crash can never leave a records.csv
    #      row pointing at a file still in inbox/ that the next pass misfiles
    #      as a duplicate;
    #   2. write the review flag BEFORE the records row, so a low-confidence
    #      row is never in the books WITHOUT also being in the review sheet
    #      ("flags never silently guess"); the reverse gap (review entry with
    #      no records row) is caught on the next pass and is fail-safe.
    shutil.move(str(path), str(dest))
    audit("archived", file=path.name, archived_as=row["archived_as"])

    if flagged:
        review_row = dict(row, flagged_fields=";".join(flagged))
        csv_out.append_row(
            settings.review_csv(), extraction_config.review_columns(cfg), review_row
        )
        audit(
            "row_flagged", file=path.name, sha256=sha256,
            flagged_fields=flagged, threshold=cfg.confidence_threshold,
        )

    csv_out.append_row(settings.output_csv(), columns, row)
    ledger.add(sha256)
    audit("row_written", file=path.name, sha256=sha256)
    return "processed", extraction.cost_usd, bool(flagged)


def _fail(
    path: Path, reason: str, cost: float | None = None
) -> tuple[str, float | None, bool]:
    dest = filer.move(path, settings.failed_dir())
    audit_error("failed", file=path.name, reason=reason, moved_to=str(dest))
    return "failed", cost, False
