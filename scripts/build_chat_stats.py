#!/usr/bin/env python3
"""Rebuild data/chat_stats.json from chat.db."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from chat_stats import build_chat_stats


DEFAULT_DB = BASE_DIR / "data" / "chat.db"
DEFAULT_OUTPUT = BASE_DIR / "data" / "chat_stats.json"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chat-db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args(argv)
    stats = build_chat_stats(args.chat_db)
    if not stats:
        raise SystemExit(f"Chat database not found or empty: {args.chat_db}")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        f"wrote {args.output}: total={stats['total']} days={stats['days']} "
        f"sessions={stats['sessions']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
