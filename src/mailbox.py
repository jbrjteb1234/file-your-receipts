"""Email ingest: pull documents out of the forwarding mailbox into inbox/.

Strictly read-only against the mail server — the mailbox is SELECTed
read-only and messages are fetched with BODY.PEEK, so nothing is ever marked,
moved, or deleted (the account also carries personal mail the pipeline must
never disturb). Only messages genuinely addressed to PIPELINE_EMAIL are
ingested (the server-side TO search is a coarse prefilter; the exact address
is then re-checked against the parsed recipients so display-name spoofing
can't smuggle mail in). Idempotency lives in a local UID ledger keyed by the
folder's UIDVALIDITY: a message is fetched once, ever.

The address is semi-public, so every attacker lever is bounded: attachments
per message, messages per poll, and per-attachment size are all capped; a
message that fails deterministically is quarantined after a few tries rather
than refetched forever; and the ledger is written atomically so a torn write
can't silently reset it.

Supported attachments are saved into inbox/ and flow through the normal
pipeline. An email with no supported attachment has its plain-text body saved
(covering forwarded e-receipts that live in the body). An addressed message
that yields nothing usable is surfaced as a stub in failed/ — never silently
dropped.
"""

import email
import imaplib
import json
import os
from email.header import decode_header
from email.message import Message
from email.utils import getaddresses
from pathlib import Path

from . import filer, settings
from .audit import audit, audit_error, audit_warn
from .extractor import SUPPORTED_EXTENSIONS

MIN_BODY_CHARS = 40  # bodies shorter than this are pleasantries, not receipts
MAX_BODY_CHARS = 200_000  # cap what an untrusted sender can write to disk
MAX_FETCH_ATTEMPTS = 3  # quarantine a deterministically-failing message after this


def _decode(value: str) -> str:
    out = []
    for part, enc in decode_header(value or ""):
        if isinstance(part, bytes):
            try:
                out.append(part.decode(enc or "utf-8", "replace"))
            except LookupError:  # attacker-supplied bogus charset name
                out.append(part.decode("latin-1", "replace"))
        else:
            out.append(part)
    return " ".join(out)


def _load_ledger(path: Path, uidvalidity: int) -> tuple[set[int], dict[str, int]]:
    """Returns (processed uids, per-uid failure counts). A UIDVALIDITY change
    or an unreadable ledger resets both (content dedupe still stops duplicate
    rows for anything that already produced a records.csv row)."""
    if not path.exists():
        return set(), {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as err:
        audit_warn("email_ledger_unreadable", error=str(err))
        return set(), {}
    if data.get("uidvalidity") != uidvalidity:
        audit_warn("email_ledger_reset", reason="UIDVALIDITY changed")
        return set(), {}
    return set(data.get("processed_uids", [])), dict(data.get("failures", {}))


def _save_ledger(path: Path, uidvalidity: int, uids: set[int], failures: dict[str, int]) -> None:
    """Atomic: write a temp file then os.replace, so a crash mid-write can
    never leave truncated JSON that reads back as an empty ledger."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(
        json.dumps(
            {"uidvalidity": uidvalidity, "processed_uids": sorted(uids), "failures": failures}
        ),
        encoding="utf-8",
    )
    os.replace(tmp, path)


def _safe_filename(raw: str, fallback: str) -> str:
    name = Path(_decode(raw)).name  # strip any path components
    stem, ext = Path(name).stem, Path(name).suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        return ""
    return f"{filer.sanitise(stem, fallback)}{ext}"


def _addressed_to_pipeline(msg: Message, addr: str) -> bool:
    """True only if the exact pipeline address is a real recipient — not just a
    substring of a display name (the server TO search matches display names)."""
    addr = addr.lower()
    headers: list[str] = []
    for h in ("To", "Cc", "Delivered-To", "X-Original-To", "X-Forwarded-To"):
        headers += msg.get_all(h, [])
    return any(real.lower() == addr for _, real in getaddresses(headers))


def _plain_body(msg: Message) -> str:
    for part in msg.walk():
        if part.get_content_type() == "text/plain" and not part.get_filename():
            return (part.get_payload(decode=True) or b"").decode(
                part.get_content_charset() or "utf-8", "replace"
            )
    return ""


def _save_parts(msg: Message, uid: int, inbox: Path) -> list[str]:
    saved: list[str] = []
    max_bytes = settings.max_file_mb() * 1024 * 1024
    for part in msg.walk():
        if len(saved) >= settings.max_attachments_per_email():
            audit_warn("attachments_capped", uid=uid, limit=settings.max_attachments_per_email())
            break
        if not part.get_filename():
            continue
        name = _safe_filename(part.get_filename(), f"email-{uid}")
        if not name:
            audit_warn("attachment_skipped", uid=uid,
                       filename=_decode(part.get_filename()), reason="unsupported type")
            continue
        payload = part.get_payload(decode=True)
        if not payload:
            audit_warn("attachment_skipped", uid=uid, filename=name, reason="empty payload")
            continue
        if len(payload) > max_bytes:
            # Reject oversized attacker bytes BEFORE writing them to disk.
            audit_warn("attachment_skipped", uid=uid, filename=name,
                       reason=f"exceeds MAX_FILE_MB ({settings.max_file_mb()} MB)",
                       bytes=len(payload))
            continue
        dest = filer.reserve(inbox, name)
        dest.write_bytes(payload)
        saved.append(dest.name)
    if saved:
        return saved

    # No usable attachment — the receipt may BE the body (forwarded e-receipt).
    # Only the body content is saved (no From/Subject/Date header): those vary
    # between forwards of the same receipt and would defeat SHA-256 dedupe.
    body = _plain_body(msg).strip()
    if len(body) >= MIN_BODY_CHARS:
        dest = filer.reserve(inbox, f"email-{uid}-body.txt")
        dest.write_text(body[:MAX_BODY_CHARS], encoding="utf-8")
        saved.append(dest.name)
    return saved


def _mark_no_document(msg: Message, uid: int) -> None:
    """An addressed email that yielded no usable document is surfaced in
    failed/ so it is never silently lost (Gmail 'forward as attachment' .eml,
    HTML-only bodies, empty forwards)."""
    dest = filer.reserve(settings.failed_dir(), f"email-{uid}-no-document.txt")
    dest.write_text(
        "This email was addressed to the pipeline but carried no readable "
        "document (no supported attachment and no usable text body).\n"
        f"From: {_decode(msg.get('From', ''))}\n"
        f"Subject: {_decode(msg.get('Subject', ''))}\n"
        f"Date: {msg.get('Date', '')}\n",
        encoding="utf-8",
    )
    audit_warn("email_no_document", uid=uid, surfaced_at=str(dest))


def fetch_new_mail() -> int:
    """Polls the mailbox and saves new documents into inbox/. Returns how many
    files were saved. Raises on connection/auth errors (caller reports)."""
    inbox = settings.inbox_dir()
    inbox.mkdir(parents=True, exist_ok=True)
    addr = settings.pipeline_email()

    m = imaplib.IMAP4_SSL(settings.imap_host(), settings.imap_port())
    try:
        m.login(settings.imap_user(), settings.imap_password())
        typ, _ = m.select(f'"{settings.imap_folder()}"', readonly=True)
        if typ != "OK":
            raise RuntimeError(f"cannot open folder {settings.imap_folder()!r}")
        values = m.response("UIDVALIDITY")[1]
        uidvalidity = int(values[0]) if values and values[0] else 0

        typ, data = m.uid("search", None, "TO", f'"{addr}"')
        matched = [int(u) for u in (data[0] or b"").split()]
        ledger_path = settings.email_ledger()
        seen, failures = _load_ledger(ledger_path, uidvalidity)
        new = [u for u in matched if u not in seen]

        capped = new[settings.max_messages_per_poll():]
        new = new[: settings.max_messages_per_poll()]
        if capped:
            audit_warn("mailbox_poll_capped", deferred=len(capped),
                       limit=settings.max_messages_per_poll())
        audit("mailbox_polled", folder=settings.imap_folder(), to=addr,
              matched=len(matched), new=len(new))

        saved_total = 0
        for uid in new:
            try:
                typ, data = m.uid("fetch", str(uid), "(BODY.PEEK[])")
                if not data or not data[0] or not isinstance(data[0], tuple):
                    raise RuntimeError(f"empty FETCH response for uid {uid}")
                msg = email.message_from_bytes(data[0][1])

                if not _addressed_to_pipeline(msg, addr):
                    # Matched only via a display-name substring — not really
                    # addressed to us. Ledger it so we don't refetch forever.
                    audit_warn("email_recipient_mismatch", uid=uid,
                               from_=_decode(msg.get("From", "")))
                    seen.add(uid)
                    _save_ledger(ledger_path, uidvalidity, seen, failures)
                    continue

                saved = _save_parts(msg, uid, inbox)
                if not saved:
                    _mark_no_document(msg, uid)
                audit("email_fetched", uid=uid,
                      from_=_decode(msg.get("From", "")),
                      subject=_decode(msg.get("Subject", "")), saved=saved)
                seen.add(uid)
                failures.pop(str(uid), None)
                _save_ledger(ledger_path, uidvalidity, seen, failures)
                saved_total += len(saved)
            except Exception as err:  # one bad message must not block the rest
                count = failures.get(str(uid), 0) + 1
                failures[str(uid)] = count
                if count >= MAX_FETCH_ATTEMPTS:
                    # Stop refetching a message that fails every time (a crafted
                    # header, an oversized body): quarantine it as seen.
                    seen.add(uid)
                    failures.pop(str(uid), None)
                    audit_error("email_quarantined", uid=uid, attempts=count, error=str(err))
                else:
                    audit_error("email_fetch_failed", uid=uid, attempt=count, error=str(err))
                _save_ledger(ledger_path, uidvalidity, seen, failures)
        return saved_total
    finally:
        try:
            m.logout()
        except Exception:
            pass
