"""Weekly totals-by-category summary, written as a DRAFT for human approval.

Reads records.csv (plus review.csv and the audit log when present) for one
ISO week and writes output/summaries/<week>.md. Nothing is ever sent — the
pipeline has no email-sending capability at all; James forwards the draft
himself once he is happy with it. Re-running a week regenerates the draft
(it is derived data, records.csv stays the source of truth).
"""

import csv
import json
import re
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

from . import settings
from .audit import audit
from .extraction_config import ExtractionConfig

_WEEK_RE = re.compile(r"^(\d{4})-W(\d{2})$")


def parse_week(spec: str | None) -> tuple[int, int]:
    """'2026-W27' -> (2026, 27); None/'current' -> the current ISO week."""
    if not spec or spec == "current":
        today = datetime.now(timezone.utc).date().isocalendar()
        return today.year, today.week
    match = _WEEK_RE.match(spec)
    if not match:
        raise ValueError(f"week must look like 2026-W27, got {spec!r}")
    year, week = int(match.group(1)), int(match.group(2))
    date.fromisocalendar(year, week, 1)  # validates week number
    return year, week


def _week_bounds(year: int, week: int) -> tuple[date, date]:
    return date.fromisocalendar(year, week, 1), date.fromisocalendar(year, week, 7)


def _rows_in_week(csv_path: Path, start: date, end: date) -> list[dict]:
    if not csv_path.exists():
        return []
    with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
        rows = []
        for row in csv.DictReader(f):
            processed = (row.get("processed_at") or "")[:10]
            try:
                when = date.fromisoformat(processed)
            except ValueError:
                continue
            if start <= when <= end:
                rows.append(row)
        return rows


def _failures_in_week(start: date, end: date) -> list[dict]:
    path = settings.audit_log()
    if not path.exists():
        return []
    failures = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get("event") != "failed":
            continue
        try:
            when = date.fromisoformat(str(event.get("ts", ""))[:10])
        except ValueError:
            continue
        if start <= when <= end:
            failures.append(event)
    return failures


def _money(value: Decimal) -> str:
    return f"£{value:,.2f}"


def _parse_amount(raw: str) -> Decimal | None:
    try:
        value = Decimal(raw)
    except (InvalidOperation, ValueError):
        return None
    return value if value.is_finite() else None  # never let NaN/Inf into totals


def _clean_reason(reason: str) -> str:
    """Turn an internal failure reason into a plain-English line safe to paste
    into a client email — the raw detail (API JSON etc.) stays in the audit log."""
    reason = " ".join(str(reason).split())  # collapse newlines/whitespace
    low = reason.lower()
    if "unsupported file type" in low:
        return "unsupported file type"
    if "not recognised" in low:
        return "not recognised as an invoice or receipt"
    if "exceeds" in low or "too large" in low:
        return "file too large"
    if "extraction failed" in low:
        return "could not be read (extraction error)"
    return reason[:80]


def _low_confidence_fields(cfg: ExtractionConfig, row: dict) -> list[str]:
    """Which fields in a records.csv row fall below the review threshold —
    computed from the row's own *_confidence columns, so the summary is
    authoritative and does not depend on the mutable review.csv."""
    low = []
    for f in cfg.fields:
        raw = row.get(f"{f.name}_confidence")
        if raw in (None, ""):
            continue
        try:
            if float(raw) < cfg.confidence_threshold:
                low.append(f.name)
        except ValueError:
            continue
    return low


def write_draft(cfg: ExtractionConfig, week_spec: str | None) -> Path:
    year, week = parse_week(week_spec)
    start, end = _week_bounds(year, week)
    week_label = f"{year}-W{week:02}"

    rows = _rows_in_week(settings.output_csv(), start, end)
    failures = _failures_in_week(start, end)
    # Flags come from records.csv's own confidences (the source of truth), not
    # from review.csv which a user might clear as part of their workflow.
    flagged = [(r, _low_confidence_fields(cfg, r)) for r in rows]
    flagged = [(r, low) for r, low in flagged if low]

    by_category: dict[str, dict] = {}
    grand_total = Decimal("0")
    vat_total = Decimal("0")
    uncounted = 0
    for row in rows:
        amount = _parse_amount(row.get("amount", ""))
        category = row.get("category") or "Uncategorised"
        bucket = by_category.setdefault(category, {"count": 0, "total": Decimal("0")})
        bucket["count"] += 1
        if amount is None:
            uncounted += 1
        else:
            bucket["total"] += amount
            grand_total += amount
        vat = _parse_amount(row.get("vat", ""))
        if vat is not None:
            vat_total += vat

    period = (
        f"{start.day} {start.strftime('%B')} to {end.day} {end.strftime('%B %Y')}"
    )
    lines = [
        f"# Weekly paperwork summary — week {week} ({period})",
        "",
        "**DRAFT — held for your approval. Nothing has been sent.**",
        "",
        f"The pipeline processed {len(rows)} document(s) this week, "
        f"totalling {_money(grand_total)}"
        + (f" (VAT itemised on the documents: {_money(vat_total)})" if vat_total else "")
        + ".",
    ]
    if uncounted:
        lines.append(
            f"{uncounted} document(s) showed no amount and are excluded from "
            "the totals (any whose amount was uncertain are listed under "
            "\"Needs your review\" below)."
        )
    lines += ["", "## Totals by category", "", "| Category | Documents | Total |", "|---|---|---|"]
    for category in sorted(by_category, key=lambda c: by_category[c]["total"], reverse=True):
        bucket = by_category[category]
        lines.append(f"| {category} | {bucket['count']} | {_money(bucket['total'])} |")
    if not by_category:
        lines.append("| — | 0 | £0.00 |")

    lines += ["", f"## Needs your review ({len(flagged)})", ""]
    if flagged:
        for row, low in flagged:
            fields = ", ".join(low)
            lines.append(
                f"- `{row.get('source_file')}` — low confidence on: {fields} "
                f"(archived as `{row.get('archived_as')}`)"
            )
        lines.append("")
        lines.append(
            f"Values below confidence {cfg.confidence_threshold:.2f} are flagged, "
            "never silently guessed — check these against the originals in the archive."
        )
    else:
        lines.append("Nothing flagged — every field cleared the confidence threshold.")

    lines += ["", f"## Failed documents ({len(failures)})", ""]
    if failures:
        for event in failures:
            lines.append(f"- `{event.get('file')}` — {_clean_reason(event.get('reason', ''))} (in failed/)")
    else:
        lines.append("None.")

    generated = datetime.now(timezone.utc).date().isoformat()
    lines += [
        "",
        "---",
        f"*Generated {generated} from records.csv; documents are grouped by the "
        "date each was processed. Check the review items before sending this on.*",
        "",
    ]

    dest = settings.summaries_dir() / f"{week_label}.md"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text("\n".join(lines), encoding="utf-8")
    audit(
        "summary_drafted", week=week_label, documents=len(rows),
        total=str(grand_total), flagged=len(flagged), failed=len(failures),
        path=str(dest),
    )
    return dest
