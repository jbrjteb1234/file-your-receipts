"""Doc-pipeline worker CLI.

  python run.py                    process everything currently in inbox/, then exit
  python run.py --email            poll the forwarding mailbox into inbox/ first, then process
  python run.py --watch 60         keep polling on a loop (Ctrl+C to stop); combine with --email
  python run.py --demo             copy samples/ into inbox/ first, then run once
  python run.py --summary          write this week's summary DRAFT (or --summary 2026-W27)
"""

import argparse
import shutil
import sys

from src import csv_out, extraction_config, locking, settings, summary
from src.pipeline import run_once


def _load_config():
    try:
        return extraction_config.load(settings.config_path())
    except (OSError, ValueError) as err:
        print(f"Cannot load extraction config: {err}", file=sys.stderr)
        return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--email", action="store_true",
                        help="poll the forwarding mailbox for new documents first")
    parser.add_argument("--watch", type=float, metavar="SECONDS", default=None,
                        help="poll the inbox (and mailbox, with --email) on a loop")
    parser.add_argument("--demo", action="store_true",
                        help="copy samples/ into the inbox before running")
    parser.add_argument("--summary", nargs="?", const="current", default=None,
                        metavar="YYYY-Www",
                        help="write the weekly summary draft and exit (default: current week)")
    args = parser.parse_args()

    cfg = _load_config()
    if cfg is None:
        return 1

    if args.summary is not None:
        # Summaries are derived from the CSVs — no API key or mailbox needed.
        try:
            dest = summary.write_draft(cfg, args.summary)
        except ValueError as err:
            print(str(err), file=sys.stderr)
            return 1
        print(f"Draft written to {dest} — review it before sending anything.")
        return 0

    missing = settings.missing()
    if missing:
        print(f"Missing configuration: {', '.join(missing)}. "
              f"Copy .env.example to .env and fill it in.", file=sys.stderr)
        return 1
    if args.email:
        missing = settings.missing_email()
        if missing:
            print(f"--email needs: {', '.join(missing)}. See .env.example.",
                  file=sys.stderr)
            return 1

    if args.demo:
        inbox = settings.inbox_dir()
        inbox.mkdir(parents=True, exist_ok=True)
        for sample in sorted(settings.samples_dir().iterdir()):
            if sample.is_file() and not sample.name.startswith("."):
                shutil.copy2(sample, inbox / sample.name)
        print(f"Copied samples into {inbox}")

    def one_pass(pass_cfg, settle: float = 0.0) -> dict:
        # One lock covers the whole pass (mailbox fetch + processing) so a
        # second run can't double-spend or race the archive moves.
        with locking.single_instance(settings.lock_file()):
            if args.email:
                from src.mailbox import fetch_new_mail
                fetched = fetch_new_mail()
                if fetched:
                    print(f"Fetched {fetched} document(s) from the mailbox.")
            return run_once(pass_cfg, settle_seconds=settle)

    if args.watch is None:
        try:
            s = one_pass(cfg)
        except (locking.AlreadyRunning, csv_out.ColumnsChangedError) as err:
            print(str(err), file=sys.stderr)
            return 1
        except Exception as err:
            stage = "Mailbox poll or processing" if args.email else "Processing"
            print(f"{stage} failed: {err}", file=sys.stderr)
            return 1
        errors = f", {s['errors']} left for next pass" if s["errors"] else ""
        print(f"Done: {s['processed']} processed ({s['flagged']} flagged for review), "
              f"{s['duplicates']} duplicate(s) parked, {s['failed']} failed{errors}. "
              f"Claude cost ${s['cost_usd']:.4f}.")
        return 0

    interval = max(args.watch, 1.0)
    print(f"Watching every {interval:g}s — Ctrl+C to stop.")
    try:
        import time
        while True:
            try:
                fresh = _load_config()  # config edits take effect without a restart
                if fresh is not None:
                    cfg = fresh
                one_pass(cfg, settle=2.0)
            except Exception as err:
                # Any pass failure (flaky mailbox, locked CSV, a config change
                # that no longer matches the CSV) is logged and retried next
                # cycle — it must never kill an unattended watcher.
                print(f"Pass failed ({err}); retrying next cycle.", file=sys.stderr)
            time.sleep(interval)
    except KeyboardInterrupt:
        print("Stopped.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
