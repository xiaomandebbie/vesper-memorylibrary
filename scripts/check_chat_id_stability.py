#!/usr/bin/env python3
"""Verify that every old message is still present after a chat re-import.

Global message ids can shift when WeChat recovers older messages that were
previously missing.  That is allowed: the server remaps memory source ids using
the stable (source_db, source_local_id) key.  Missing messages are not allowed.
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parents[1]
DEFAULT_OLD = BASE_DIR / "data" / "chat.db"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--old", type=Path, default=DEFAULT_OLD)
    parser.add_argument("--new", type=Path, required=True)
    args = parser.parse_args(argv)
    if not args.old.exists():
        print("old chat.db missing; skipping stability check")
        return 0
    old = sqlite3.connect(f"file:{args.old.resolve()}?mode=ro", uri=True)
    new = sqlite3.connect(f"file:{args.new.resolve()}?mode=ro", uri=True)
    old.row_factory = sqlite3.Row
    new.row_factory = sqlite3.Row
    try:
        old_rows = old.execute(
            "SELECT id, source_db, source_local_id FROM chat_messages ORDER BY id"
        ).fetchall()
        new_keys = {
            (row["source_db"], row["source_local_id"]): row["id"]
            for row in new.execute(
                "SELECT id, source_db, source_local_id FROM chat_messages"
            )
        }
        missing = []
        shifted = 0
        for row in old_rows:
            key = (row["source_db"], row["source_local_id"])
            new_id = new_keys.get(key)
            if new_id is None:
                missing.append(row["id"])
            elif new_id != row["id"]:
                shifted += 1
        if missing:
            print(
                f"ID stability check failed: {len(missing)} old messages missing; "
                f"ids={missing[:5]}"
            )
            return 1
        print(
            f"ID stability check passed: {len(old_rows)} old messages present; "
            f"{shifted} ids shifted and will be remapped"
        )
        return 0
    finally:
        old.close()
        new.close()


if __name__ == "__main__":
    sys.exit(main())
