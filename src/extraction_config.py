"""Loads extraction.config.yaml and turns it into everything the pipeline
needs: the JSON schema Claude must fill, the prompt text describing the
fields, and the CSV column order. The YAML is the single source of truth for
categories, field descriptions and formats — adding or renaming a CATEGORY
requires zero code changes. The five field NAMES the rest of the pipeline
reads by name (see CODE_REQUIRED_FIELDS) are load-bearing and validated on
load; their descriptions are freely editable but the names must stay.
"""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

FIELD_TYPES = ("string", "number", "date", "category")
# Field names the archive-namer and the weekly summary look up directly. If
# one of these is renamed/removed, extraction and the CSV still work but
# archive names and summary totals silently go wrong — so we refuse to load.
CODE_REQUIRED_FIELDS = ("date", "vendor", "amount", "category", "vat")


@dataclass
class FieldSpec:
    name: str
    type: str
    description: str


@dataclass
class ExtractionConfig:
    business_context: str
    fields: list[FieldSpec] = field(default_factory=list)
    categories: list[str] = field(default_factory=list)
    date_format: str = "YYYY-MM-DD"
    amount_decimal_places: int = 2
    confidence_threshold: float = 0.7  # fields below this flag the row for review


def load(path: Path) -> ExtractionConfig:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or "fields" not in raw:
        raise ValueError(f"{path}: expected a mapping with a 'fields' section")

    fields = []
    for name, spec in raw["fields"].items():
        ftype = (spec or {}).get("type", "string")
        if ftype not in FIELD_TYPES:
            raise ValueError(
                f"{path}: field '{name}' has unknown type '{ftype}' "
                f"(allowed: {', '.join(FIELD_TYPES)})"
            )
        fields.append(
            FieldSpec(name=name, type=ftype, description=(spec or {}).get("description", ""))
        )

    names = {f.name for f in fields}
    missing_core = [n for n in CODE_REQUIRED_FIELDS if n not in names]
    if missing_core:
        raise ValueError(
            f"{path}: the pipeline reads these field names directly and they "
            f"cannot be renamed or removed: {', '.join(missing_core)}. "
            "Edit their descriptions or the category list freely, but keep the names."
        )

    categories = [str(c) for c in raw.get("categories", [])]
    if any(f.type == "category" for f in fields) and not categories:
        raise ValueError(f"{path}: a category field exists but 'categories' is empty")

    formats = raw.get("formats") or {}
    review = raw.get("review") or {}
    threshold = float(review.get("confidence_threshold", 0.7))
    if not 0.0 <= threshold <= 1.0:
        raise ValueError(f"{path}: review.confidence_threshold must be between 0 and 1")
    return ExtractionConfig(
        business_context=str(raw.get("business_context", "")).strip(),
        fields=fields,
        categories=categories,
        date_format=str(formats.get("date", "YYYY-MM-DD")),
        amount_decimal_places=int(formats.get("amount_decimal_places", 2)),
        confidence_threshold=threshold,
    )


def json_schema(cfg: ExtractionConfig) -> dict[str, Any]:
    """The structured-output schema Claude must satisfy: per field, a value
    (nullable — absent is absent, never guessed) plus a 0-1 confidence."""
    props: dict[str, Any] = {}
    for f in cfg.fields:
        if f.type == "category":
            value: dict[str, Any] = {
                "anyOf": [{"type": "string", "enum": cfg.categories}, {"type": "null"}]
            }
        elif f.type == "number":
            value = {"type": ["number", "null"]}
        else:  # string, date — dates arrive as ISO strings
            value = {"type": ["string", "null"]}
        props[f.name] = {
            "type": "object",
            "properties": {
                "value": value,
                "confidence": {
                    "type": "number",
                    "description": "0 to 1; how certain the value (or its absence) is",
                },
            },
            "required": ["value", "confidence"],
            "additionalProperties": False,
        }
    return {
        "type": "object",
        "properties": {
            "is_financial_document": {
                "type": "boolean",
                "description": "false when the file is not an invoice, receipt, bill or similar record of a payment",
            },
            "fields": {
                "type": "object",
                "properties": props,
                "required": [f.name for f in cfg.fields],
                "additionalProperties": False,
            },
        },
        "required": ["is_financial_document", "fields"],
        "additionalProperties": False,
    }


def field_instructions(cfg: ExtractionConfig) -> str:
    lines = []
    for f in cfg.fields:
        extra = ""
        if f.type == "date":
            extra = f" Output format: {cfg.date_format} (ISO 8601)."
        elif f.type == "number":
            extra = " Output a plain decimal number - no currency symbols or thousands separators."
        elif f.type == "category":
            extra = " Choose the best fit from: " + " | ".join(cfg.categories) + "."
        lines.append(f"- {f.name} ({f.type}): {f.description.strip()}{extra}")
    return "\n".join(lines)


def csv_columns(cfg: ExtractionConfig) -> list[str]:
    names = [f.name for f in cfg.fields]
    return (
        names
        + [f"{n}_confidence" for n in names]
        + ["source_file", "archived_as", "sha256", "processed_at"]
    )


def review_columns(cfg: ExtractionConfig) -> list[str]:
    # records.csv layout stays untouched (M1's no-breaking-migration promise);
    # the review sheet is the same row plus what needs a human's eyes.
    return csv_columns(cfg) + ["flagged_fields"]
