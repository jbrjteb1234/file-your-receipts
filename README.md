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
| `archive/YYYY/MM/` | Originals, renamed `date_vendor_amount.ext`; re-dropped duplicates park in `archive/duplicates/` |
| `failed/` | Anything unreadable or not a financial document, untouched, with the reason in the audit log |
| `logs/audit.jsonl` | Every step per file: received → extracted (with Claude cost) → row_written → archived, or failed |
