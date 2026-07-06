"""Env-backed settings with honest missing-config reporting.

All paths default to folders inside the app directory; relative overrides in
.env are resolved against the app directory too, so the worker behaves the
same no matter where it is launched from.
"""

import os
from pathlib import Path

from dotenv import load_dotenv

APP_DIR = Path(__file__).resolve().parents[1]

load_dotenv(APP_DIR / ".env")

# The shared kit wrapper falls back to opus if ANTHROPIC_MODEL is unset. P3's
# documented (and costed) default is sonnet-5, so make that true even when a
# user sets only ANTHROPIC_API_KEY. An explicit ANTHROPIC_MODEL still wins.
os.environ.setdefault("ANTHROPIC_MODEL", "claude-sonnet-5")


def _path(env_name: str, default: str) -> Path:
    raw = os.environ.get(env_name, default)
    p = Path(raw)
    return p if p.is_absolute() else APP_DIR / p


def inbox_dir() -> Path:
    return _path("INBOX_DIR", "inbox")


def archive_dir() -> Path:
    return _path("ARCHIVE_DIR", "archive")


def failed_dir() -> Path:
    return _path("FAILED_DIR", "failed")


def output_csv() -> Path:
    return _path("OUTPUT_CSV", "output/records.csv")


def audit_log() -> Path:
    return _path("AUDIT_LOG", "logs/audit.jsonl")


def config_path() -> Path:
    return _path("CONFIG_PATH", "extraction.config.yaml")


def samples_dir() -> Path:
    return APP_DIR / "samples"


def summaries_dir() -> Path:
    return _path("SUMMARIES_DIR", "output/summaries")


def review_csv() -> Path:
    return _path("REVIEW_CSV", "output/review.csv")


def email_ledger() -> Path:
    return _path("EMAIL_LEDGER", "output/email_ledger.json")


def lock_file() -> Path:
    return _path("LOCK_FILE", "output/.pipeline.lock")


def max_file_mb() -> float:
    return float(os.environ.get("MAX_FILE_MB", "15"))


def max_messages_per_poll() -> int:
    return int(os.environ.get("MAX_MESSAGES_PER_POLL", "50"))


def max_attachments_per_email() -> int:
    return int(os.environ.get("MAX_ATTACHMENTS_PER_EMAIL", "20"))


def imap_host() -> str:
    return os.environ.get("IMAP_HOST", "")


def imap_port() -> int:
    return int(os.environ.get("IMAP_PORT", "993"))


def imap_user() -> str:
    return os.environ.get("IMAP_USER", "")


def imap_password() -> str:
    return os.environ.get("IMAP_PASSWORD", "")


def imap_folder() -> str:
    return os.environ.get("IMAP_FOLDER", "INBOX")


def pipeline_email() -> str:
    return os.environ.get("PIPELINE_EMAIL", "")


def missing() -> list[str]:
    return [name for name in ["ANTHROPIC_API_KEY"] if not os.environ.get(name)]


def missing_email() -> list[str]:
    required = ["IMAP_HOST", "IMAP_USER", "IMAP_PASSWORD", "PIPELINE_EMAIL"]
    return [name for name in required if not os.environ.get(name)]
