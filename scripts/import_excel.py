#!/usr/bin/env python3
"""CLI: bulk-import job profiles from an Excel workbook into the database.

The application ships empty. Use this (or Import / Export in the UI) to load your
own workbook. Column headers are matched by name, so the layout is flexible.

Usage (from repo root):
    python scripts/import_excel.py path/to/workbook.xlsx [--limit N] [--actor NAME]
"""
import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from app.database import SessionLocal, migrate  # noqa: E402
from app.services import importer  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workbook")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--actor", default="cli-import")
    args = parser.parse_args()

    migrate()
    db = SessionLocal()
    started = time.time()
    try:
        records = importer.records_from_xlsx(Path(args.workbook).read_bytes())
        if args.limit:
            records = records[: args.limit]
        stats = importer.import_records(db, records, actor=args.actor)
    finally:
        db.close()
    print(f"Imported in {time.time() - started:.1f}s: {stats}")
    if stats.get("errors"):
        print(f"{len(stats['errors'])} rows failed, first: {stats['errors'][:3]}")


if __name__ == "__main__":
    main()
