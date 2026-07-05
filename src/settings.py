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


def max_file_mb() -> float:
    return float(os.environ.get("MAX_FILE_MB", "15"))


def missing() -> list[str]:
    return [name for name in ["ANTHROPIC_API_KEY"] if not os.environ.get(name)]
