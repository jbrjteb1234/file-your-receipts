# File Your Receipts

**Invoices and receipts in — clean spreadsheet rows and a tidy archive out.
No retyping.**

Every month-end, someone loses a day retyping receipts: photos of invoices on
WhatsApp, PDFs buried in an inbox, a shoebox of till receipts. This pipeline
takes each document — PDF, photo (JPG/PNG), or plain text — reads it with
Claude, and files it:

- **one clean row** appended to `records.csv` (vendor, date, amount, VAT,
  category, reference) that opens perfectly in Excel or Google Sheets;
- **the original renamed and archived** to `archive/YYYY/MM/` as
  `2026-06-12_Kembleford-Consulting-Ltd_480.00.pdf` — findable forever;
- **anything doubtful flagged for a human**, never silently guessed.

**Before:** a folder of 200 unnamed scans and an afternoon of data entry.
**After:** drop them in (or email them in), and review the handful the
pipeline wasn't sure about over a coffee.

## Why it can be trusted

- **Confidence scores on every field, flagged below a threshold you set.** A
  scribbled note reading "paid Dave £30 cash, June?" gets the amount right and
  puts the date in front of you at 0.30 confidence in `review.csv` — flagged
  means *check me*, not *hope for the best*.
- **Nothing is ever deleted.** Unreadable files move to `failed/` with the
  reason logged; duplicates are recognised by content hash and parked — the
  same receipt can arrive twice by email and by drop-folder and you still get
  exactly one row.
- **The mailbox is read-only.** Email ingest never marks, moves, or deletes a
  message, and only reads mail addressed to the pipeline's own address.
- **Weekly summaries are drafts, held for your approval.** The code contains
  no ability to send email — a human forwards the summary when happy.
- **A full audit trail.** Every document's journey (received → extracted →
  written → archived, or failed) is one JSON line each in `logs/audit.jsonl`,
  including what each Claude call cost.

## Tech stack

| Layer | Choice |
|-------|--------|
| Language | Python 3.11+ (stdlib `imaplib`/`email`/`csv` — no web framework, no server) |
| Extraction | Anthropic Claude (`claude-sonnet-5` default via `ANTHROPIC_MODEL`), structured output against a schema generated from your config |
| Config | One YAML file (`extraction.config.yaml`) + `.env` via python-dotenv |
| Storage | The filesystem. The CSV **is** the database and the dedupe ledger |
| Shared kit | `kit-logger`, `kit-claude` (vendored under `vendor/`) |

Deliberately boring: no database service, no queue, no framework. A
bookkeeping pipeline you can read top to bottom in an afternoon, run on a
laptop, and debug with a text editor.

## Architecture

```
 email to receipts@…            files dropped in inbox/
        │ (read-only IMAP,               │
        │  fetch-once ledger)            │
        └──────────────┬─────────────────┘
                       ▼
        Claude structured extraction
   (fields, categories, formats — all from
        extraction.config.yaml)
                       │
        ┌──────────────┼───────────────────────┐
        ▼              ▼                       ▼
 records.csv     review.csv             archive/YYYY/MM/
 (every row)     (flagged fields    (originals, renamed
        │         only, named)       date_vendor_amount.ext)
        ▼
 output/summaries/2026-W27.md   ←  weekly totals-by-category DRAFT,
                                    held for approval — never sent
```

Code layout (`src/`):

| Module | Responsibility |
|--------|----------------|
| `pipeline.py` | One pass over the inbox: extract → row → flag → archive |
| `mailbox.py` | Read-only IMAP ingest, To:-scoped, fetch-once UID ledger |
| `extractor.py` | File → Claude content blocks → validated, normalised fields |
| `extraction_config.py` | The YAML → JSON schema, prompt, CSV columns |
| `csv_out.py` | Excel-safe CSV writing (BOM, quoting, formula defusing), SHA-256 ledger |
| `summary.py` | Weekly totals-by-category draft |
| `filer.py` | Archive renaming, failed/duplicate parking, collision safety |
| `audit.py` | JSONL audit trail through the shared logger |

`vendor/` holds a **copy** of the shared kit (`/kit/py` in the private
monorepo) so the app runs standalone — never edit `vendor/` directly.

## Prerequisites

- Python 3.11+
- An **Anthropic** account with billing enabled (no free tier — but see
  Costs: a document costs under a penny)
- Optional, for email ingest: any IMAP mailbox (a Gmail with an app password
  works well)

## Setup

```
python -m venv .venv
.venv\Scripts\activate              # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env              # then add your ANTHROPIC_API_KEY
python run.py --demo                # processes the five bundled sample docs
```

The demo run costs roughly 5p and shows the whole story: five varied
documents (two PDFs, a JPG, a PNG, a text receipt — one deliberately
ambiguous) become five CSV rows, one lands in `review.csv` with its doubtful
fields named, and the originals appear renamed under `archive/`.

Day to day:

```
python run.py                       # process whatever is in inbox/ now
python run.py --email               # poll the mailbox first, then process
python run.py --email --watch 60    # forward-an-email-and-it-just-happens mode
python run.py --summary             # this week's draft (or --summary 2026-W27)
```

## Email ingest

Point the pipeline at a mailbox in `.env` (`IMAP_*` + `PIPELINE_EMAIL`) and
forward receipts to that address. For Gmail: enable 2-step verification,
create an app password at myaccount.google.com/apppasswords, and use that as
`IMAP_PASSWORD`. Only messages addressed **to** `PIPELINE_EMAIL` are read;
each is fetched exactly once; attachments (or the message body, for
e-receipts with no attachment) flow through the normal pipeline.

One Gmail quirk worth knowing: mail sent *from* the destination account to
the pipeline address is suppressed by Gmail as a self-loop and never arrives
— test from a different account.

## Configuration

Everything about *what gets extracted* lives in one file,
[extraction.config.yaml](extraction.config.yaml): the fields and their
descriptions, the allowed categories, date/amount formats, and the review
confidence threshold. **Add or rename a category and the next run uses it —
zero code changes.** The Claude schema, the extraction prompt and the CSV
columns are all generated from this file, so they cannot drift apart.

Environment (`.env`):

| Variable | Required | Purpose |
|----------|----------|---------|
| `ANTHROPIC_API_KEY` | yes | Anthropic API key |
| `ANTHROPIC_MODEL` | no | Default `claude-sonnet-5` (~0.8p/doc); `claude-opus-4-8` for max quality, `claude-haiku-4-5` for min cost |
| `IMAP_HOST` / `IMAP_PORT` | email only | Mail server (defaults suit Gmail: `imap.gmail.com`, 993) |
| `IMAP_USER` / `IMAP_PASSWORD` | email only | Mailbox login (Gmail: app password) |
| `IMAP_FOLDER` | no | Folder to poll (default `INBOX`) |
| `PIPELINE_EMAIL` | email only | Only mail addressed **to** this is read |
| `INBOX_DIR` / `ARCHIVE_DIR` / `FAILED_DIR` / `OUTPUT_CSV` / `REVIEW_CSV` / `SUMMARIES_DIR` / `AUDIT_LOG` / `EMAIL_LEDGER` / `CONFIG_PATH` | no | Every path is overridable |
| `MAX_FILE_MB` | no | Per-file size cap (default 15) |

## Costs (measured, not estimated)

On the default `claude-sonnet-5`, a full document extraction costs
**$0.010–0.014 — about 0.8p–1.1p** (PDFs cost slightly more than photos).
There is no other running cost: no database, no hosting required, and
re-polling an empty mailbox or re-dropping known documents costs exactly
nothing (dedupe happens before any API call). A 200-document month is
roughly £2 of API spend.

## Safety posture

- Extracted values are **defused against spreadsheet formula injection**
  before they reach the CSV — a malicious "vendor" of `=HYPERLINK(...)`
  emailed to the pipeline lands as text, not as a formula that runs when you
  open the file in Excel.
- Attachment filenames are sanitised (no path traversal), oversized files go
  to `failed/` untouched, and attacker-controlled email bodies are size-capped.
- If the extraction fields in the config change shape, the pipeline **refuses
  to write** into an existing CSV with mismatched columns rather than
  corrupting it.

## Honest limitations

- HTML-only email bodies (no attachment, no plain-text part) are not read
  yet; PDF/image attachments and text bodies are.
- No direct Xero/QuickBooks push — the CSV imports cleanly into both; native
  integration is a roadmap add-on.
- Handwriting recognition is only as good as the photo; that's precisely why
  low-confidence fields are flagged instead of trusted.

## Fixed prices

- **Starter — £500:** one ingest channel (drop-folder *or* email), standard
  schema, CSV export, archive tidying. Delivered in a week.
- **Standard — £1,000:** both ingest channels, a custom-categories workshop,
  the confidence review sheet, weekly summary drafts.
- **Retainer — £100–£300/mo** (volume-based): monitoring, schema tweaks, a
  monthly accuracy check.
- Add-on (priced separately): direct Xero/QuickBooks push.
