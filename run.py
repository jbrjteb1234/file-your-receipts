"""Doc-pipeline worker CLI.

  python run.py             process everything currently in inbox/, then exit
  python run.py --watch 5   keep polling the inbox every 5 seconds (Ctrl+C to stop)
  python run.py --demo      copy samples/ into inbox/ first, then run once
"""

import argparse
import shutil
import sys

from src import extraction_config, settings
from src.pipeline import run_once


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--watch", type=float, metavar="SECONDS", default=None,
                        help="poll the inbox on a loop instead of running once")
    parser.add_argument("--demo", action="store_true",
                        help="copy samples/ into the inbox before running")
    args = parser.parse_args()

    missing = settings.missing()
    if missing:
        print(f"Missing configuration: {', '.join(missing)}. "
              f"Copy .env.example to .env and fill it in.", file=sys.stderr)
        return 1

    try:
        cfg = extraction_config.load(settings.config_path())
    except (OSError, ValueError) as err:
        print(f"Cannot load extraction config: {err}", file=sys.stderr)
        return 1

    if args.demo:
        inbox = settings.inbox_dir()
        inbox.mkdir(parents=True, exist_ok=True)
        for sample in sorted(settings.samples_dir().iterdir()):
            if sample.is_file() and not sample.name.startswith("."):
                shutil.copy2(sample, inbox / sample.name)
        print(f"Copied samples into {inbox}")

    if args.watch is None:
        summary = run_once(cfg)
        print(f"Done: {summary['processed']} processed, {summary['duplicates']} duplicate(s) "
              f"parked, {summary['failed']} failed. Claude cost ${summary['cost_usd']:.4f}.")
        return 0

    interval = max(args.watch, 1.0)
    print(f"Watching {settings.inbox_dir()} every {interval:g}s — Ctrl+C to stop.")
    try:
        import time
        while True:
            run_once(cfg, settle_seconds=2.0)
            time.sleep(interval)
    except KeyboardInterrupt:
        print("Stopped.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
