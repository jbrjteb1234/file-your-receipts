"""Email ingest: pull documents out of the forwarding mailbox into inbox/.

Strictly read-only against the mail server — the mailbox is SELECTed
read-only and messages are fetched with BODY.PEEK, so nothing is ever marked,
moved, or deleted (the account also carries personal mail the pipeline must
never disturb). Only messages addressed to PIPELINE_EMAIL are even looked at.
Idempotency lives in a local UID ledger (output/email_ledger.json), keyed by
the folder's UIDVALIDITY: a message is fetched once, ever; re-polls are free.

Supported attachments are saved into inbox/ and flow through the normal
pipeline. A matching email with no supported attachment has its plain-text
body saved as a .txt (with From/Subject/Date context lines, which help
extraction), covering forwarded e-receipts that live in the body itself.
"""

import email
import imaplib
import json
from email.header import decode_header
from email.message import Message
from pathlib import Path

from . import filer, settings
from .audit import audit, audit_error, audit_warn
from .extractor import SUPPORTED_EXTENSIONS

MIN_BODY_CHARS = 40  # bodies shorter than this are pleasantries, not receipts
MAX_BODY_CHARS = 200_000  # cap what an untrusted sender can write to disk


def _decode(value: str) -> str:
    return " ".join(
        part.decode(enc or "utf-8", "replace") if isinstance(part, bytes) else part
        for part, enc in decode_header(value or "")
    )


def _load_ledger(path: Path, uidvalidity: int) -> set[int]:
    if not path.exists():
        return set()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as err:
        audit_warn("email_ledger_unreadable", error=str(err))
        return set()
    if data.get("uidvalidity") != uidvalidity:
        # The server reissued UIDs (rare); old UIDs are meaningless. Content
        # dedupe (SHA-256 in records.csv) still stops duplicate rows.
        audit_warn("email_ledger_reset", reason="UIDVALIDITY changed")
        return set()
    return set(data.get("processed_uids", []))


def _save_ledger(path: Path, uidvalidity: int, uids: set[int]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"uidvalidity": uidvalidity, "processed_uids": sorted(uids)}),
        encoding="utf-8",
    )


def _safe_filename(raw: str, fallback: str) -> str:
    name = Path(_decode(raw)).name  # strip any path components
    stem, ext = Path(name).stem, Path(name).suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        return ""
    return f"{filer.sanitise(stem, fallback)}{ext}"


def _save_parts(msg: Message, uid: int, inbox: Path) -> list[str]:
    saved = []
    for part in msg.walk():
        if not part.get_filename():
            continue
        name = _safe_filename(part.get_filename(), f"email-{uid}")
        if not name:
            audit_warn(
                "attachment_skipped", uid=uid,
                filename=_decode(part.get_filename()), reason="unsupported type",
            )
            continue
        payload = part.get_payload(decode=True)
        if not payload:
            audit_warn("attachment_skipped", uid=uid, filename=name, reason="empty payload")
            continue
        dest = filer.reserve(inbox, name)
        dest.write_bytes(payload)
        saved.append(dest.name)
    if saved:
        return saved

    # No usable attachment — the receipt may BE the body (forwarded e-receipt).
    body = _plain_body(msg)
    if len(body.strip()) >= MIN_BODY_CHARS:
        context = (
            f"Forwarded email received by the document pipeline.\n"
            f"From: {_decode(msg.get('From', ''))}\n"
            f"Subject: {_decode(msg.get('Subject', ''))}\n"
            f"Date: {msg.get('Date', '')}\n---\n"
        )
        dest = filer.reserve(inbox, f"email-{uid}-body.txt")
        dest.write_text(context + body[:MAX_BODY_CHARS], encoding="utf-8")
        saved.append(dest.name)
    return saved


def _plain_body(msg: Message) -> str:
    for part in msg.walk():
        if part.get_content_type() == "text/plain" and not part.get_filename():
            return (part.get_payload(decode=True) or b"").decode(
                part.get_content_charset() or "utf-8", "replace"
            )
    return ""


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
        seen = _load_ledger(ledger_path, uidvalidity)
        new = [u for u in matched if u not in seen]
        audit("mailbox_polled", folder=settings.imap_folder(), to=addr,
              matched=len(matched), new=len(new))

        saved_total = 0
        for uid in new:
            try:
                typ, data = m.uid("fetch", str(uid), "(BODY.PEEK[])")
                msg = email.message_from_bytes(data[0][1])
                saved = _save_parts(msg, uid, inbox)
                audit(
                    "email_fetched", uid=uid,
                    from_=_decode(msg.get("From", "")),
                    subject=_decode(msg.get("Subject", "")),
                    saved=saved,
                )
                seen.add(uid)  # fetched once, ever — even if it carried nothing usable
                _save_ledger(ledger_path, uidvalidity, seen)
                saved_total += len(saved)
            except Exception as err:  # one bad message must not block the rest
                audit_error("email_fetch_failed", uid=uid, error=str(err))
                # not added to the ledger — retried on the next poll
        return saved_total
    finally:
        try:
            m.logout()
        except Exception:
            pass
