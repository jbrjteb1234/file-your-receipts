"""Audit trail: every event goes through the /kit logger (stdout/stderr JSON
lines) AND is appended to a JSONL audit file, so a file's full journey
(received -> extracted -> row_written -> archived | failed) survives the
process and can be shown to a client.
"""

import json
from datetime import datetime, timezone

from kit_logger import create_logger

from . import settings

log = create_logger("p3.pipeline")


def _append(level: str, event: str, payload: dict) -> None:
    path = settings.audit_log()
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(
        {
            "ts": datetime.now(timezone.utc)
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z"),
            "level": level,
            "event": event,
            **payload,
        },
        default=str,
    )
    with path.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def audit(event: str, **payload) -> None:
    log.info(event, **payload)
    _append("info", event, payload)


def audit_warn(event: str, **payload) -> None:
    log.warn(event, **payload)
    _append("warn", event, payload)


def audit_error(event: str, **payload) -> None:
    log.error(event, **payload)
    _append("error", event, payload)
