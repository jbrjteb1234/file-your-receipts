# DEMO.md — Loom script (target 2m20s)

**Setup before recording:** empty `inbox/`, `output/`, `archive/`, `failed/`;
delete `output/email_ledger.json` so the email fetch runs live; terminal in
`app/` with the venv active; `records.csv` NOT open anywhere; Excel closed;
have one receipt (not a sample already processed) ready to email from your
personal account to the pipeline address. Font size up. One practice run —
total Claude cost per take is about 7p.

---

**[0:00 — the problem]**
Screen: a messy downloads folder with the five `samples/` files visible.
> "Receipts and invoices — some PDFs, a photo of a till receipt, a text
> email. Someone retypes these into a spreadsheet every month. Watch this
> instead."

**[0:15 — drop and run]**
Drag all five samples into `inbox/`, run `python run.py`.
> "I drop them in a folder and run the pipeline. Each document goes to
> Claude, gets read against a schema I control in one config file, and —"
Point at a JSON log line with `cost_usd` as they scroll.
> "— every call logs what it cost. About a penny a document."

**[0:45 — the clean CSV]**
Open `output/records.csv` in Excel.
> "One row per document: vendor, date, amount, VAT, category, reference —
> dates ISO, amounts plain numbers. It just opens; no cleaning up."

**[1:00 — the trust feature]**
Open `output/review.csv` next to it. Point at the flagged row.
> "This one was a scribbled note — 'paid Dave thirty pounds cash, sometime
> in June'. The pipeline got the amount, but look: it flagged the date at
> 0.3 confidence rather than guessing. Anything it isn't sure about lands
> here, in front of a human. It never quietly makes things up."

**[1:25 — email ingest, live]**
Send the prepared email (screen-record the send), then run
`python run.py --email`.
> "It also watches an email address. I just forwarded a receipt… and there
> it is — fetched, extracted, filed. Same row, same archive. And if the same
> receipt arrives twice, it's recognised and parked — one row, ever."

**[1:50 — the archive]**
Show `archive/2026/06/` with the renamed files.
> "The originals don't pile up either — renamed to date, vendor, amount and
> filed by month. This folder used to be two hundred files called
> 'scan_0034.jpg'."

**[2:05 — the weekly summary]**
Run `python run.py --summary`, open the draft.
> "And every week it drafts a totals-by-category summary — drafts, plural:
> it's held for approval. This system sends nothing on its own."

**[2:15 — close]**
> "Fixed price, delivered in a week, runs on your machine with your data.
> If your receipts live in a shoebox or an inbox — this is the fix."
