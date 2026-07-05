# Doc pipeline — drop-folder to clean CSV

Drop a messy invoice or receipt (PDF, JPG, PNG, or plain text) into `inbox/`
and get back: one clean row appended to `output/records.csv` (vendor, date,
amount, VAT, category, reference — each with a stored confidence score), the
original renamed to `date_vendor_amount.ext` and archived under
`archive/YYYY/MM/`, and a full JSONL audit trail of every file's journey.
Files it cannot read move to `failed/` — nothing is ever deleted, and
re-dropping the same file never duplicates a row.

*(README stub — sales-page rewrite lands at M3.)*

## How to run

```
cd projects/p3-doc-pipeline/app
python -m venv .venv && .venv\Scripts\activate    # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env                            # then add your ANTHROPIC_API_KEY
python run.py --demo                              # processes the bundled samples end-to-end
```

Day-to-day: drop files into `inbox/` and run `python run.py` (or leave
`python run.py --watch 5` running).

## Email ingest (M2)

Fill in the `IMAP_*` and `PIPELINE_EMAIL` lines in `.env`, then:

```
python run.py --email               # one poll: fetch new documents, process them
python run.py --email --watch 60    # forward-an-email-and-it-just-happens mode
```

Only messages addressed **to** `PIPELINE_EMAIL` are read; the mailbox is
opened read-only (nothing marked, moved, or deleted) and each message is
fetched exactly once. Supported attachments are saved into `inbox/` and flow
through the normal pipeline; an email whose receipt is the message body
itself (e.g. a forwarded e-receipt) is saved as a `.txt`.

## Review sheet and weekly summary (M2)

Any field extracted below `review.confidence_threshold` (set in
`extraction.config.yaml`) flags the row: it still lands in `records.csv`,
and a copy with the doubtful fields named lands in `output/review.csv` —
flagged means *check me*, never silently guessed.

```
python run.py --summary             # this week's totals-by-category draft
python run.py --summary 2026-W27    # a specific ISO week
```

Drafts land in `output/summaries/<week>.md`, marked **DRAFT — held for your
approval**. The pipeline has no ability to send email; you forward the
summary yourself once you're happy with it.

## Changing what gets extracted

Everything is defined in [extraction.config.yaml](extraction.config.yaml) —
fields, allowed categories, output formats. Add or rename a category and the
next run uses it; no code changes. (Adding a whole field changes the CSV
columns: move the old `records.csv` aside first — the worker refuses to mix
column layouts and tells you so.)

## Outputs

| Where | What |
|---|---|
| `output/records.csv` | One row per document; opens cleanly in Excel/Sheets (UTF-8 BOM, quoted, ISO dates, plain decimal amounts). The `*_confidence` columns store per-field certainty (0–1) — flagging behaviour lands in M2. |
| `output/review.csv` | Flagged rows only, with a `flagged_fields` column naming what to double-check |
| `output/summaries/` | Weekly totals-by-category drafts, held for approval |
| `archive/YYYY/MM/` | Originals, renamed `date_vendor_amount.ext`; re-dropped duplicates park in `archive/duplicates/` |
| `failed/` | Anything unreadable or not a financial document, untouched, with the reason in the audit log |
| `logs/audit.jsonl` | Every step per file: received → extracted (with Claude cost) → row_written → archived, or failed |
