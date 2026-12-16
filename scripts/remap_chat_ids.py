#!/usr/bin/env python3
"""Remap memory source ids after a chat re-import that shifted global ids."""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parents[1]
DEFAULT_MEMORY_DB = BASE_DIR / "data" / "memory.db"
DEFAULT_CANDIDATES = BASE_DIR / "data" / "memory_candidates"


def read_ref(value: object) -> dict:
    try:
        parsed = json.loads(str(value or "{}"))
    except (TypeError, ValueError, json.JSONDecodeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def mapping(old_chat: Path, new_chat: Path) -> tuple[dict[int, int], list[int]]:
    old = sqlite3.connect(f"file:{old_chat.resolve()}?mode=ro", uri=True)
    new = sqlite3.connect(f"file:{new_chat.resolve()}?mode=ro", uri=True)
    old.row_factory = sqlite3.Row
    new.row_factory = sqlite3.Row
    try:
        new_by_key = {
            (row["source_db"], row["source_local_id"]): int(row["id"])
            for row in new.execute("SELECT id, source_db, source_local_id FROM chat_messages")
        }
        result: dict[int, int] = {}
        missing: list[int] = []
        for row in old.execute("SELECT id, source_db, source_local_id FROM chat_messages"):
            new_id = new_by_key.get((row["source_db"], row["source_local_id"]))
            if new_id is None:
                missing.append(int(row["id"]))
            else:
                result[int(row["id"])] = new_id
        return result, missing
    finally:
        old.close()
        new.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--old-chat", type=Path, required=True)
    parser.add_argument("--new-chat", type=Path, required=True)
    parser.add_argument("--memory-db", type=Path, default=DEFAULT_MEMORY_DB)
    parser.add_argument("--candidates-dir", type=Path, default=DEFAULT_CANDIDATES)
    args = parser.parse_args(argv)

    id_map, missing = mapping(args.old_chat, args.new_chat)
    if missing:
        print(f"old chat has {len(missing)} messages missing from new chat: {missing[:5]}")
        return 1
    changed = sum(1 for old, new in id_map.items() if old != new)
    print(f"message id mapping: {len(id_map)} old ids, {changed} shifted")

    con = sqlite3.connect(args.memory_db)
    con.row_factory = sqlite3.Row
    updated_memories = 0
    missing_memory_ids = 0
    try:
        rows = con.execute("SELECT id, source_ref FROM memories").fetchall()
        for row in rows:
            ref = read_ref(row["source_ref"])
            ids = ref.get("source_message_ids")
            if not isinstance(ids, list) or not ids:
                continue
            mapped = []
            for value in ids:
                try:
                    old_id = int(value)
                except (TypeError, ValueError):
                    continue
                new_id = id_map.get(old_id)
                if new_id is None:
                    missing_memory_ids += 1
                else:
                    mapped.append(new_id)
            if mapped != ids:
                ref["source_message_ids"] = mapped
                con.execute(
                    "UPDATE memories SET source_ref = ? WHERE id = ?",
                    (json.dumps(ref, ensure_ascii=False), int(row["id"])),
                )
                updated_memories += 1
        con.commit()
        print(
            f"updated {updated_memories} memories; missing source ids: {missing_memory_ids}"
        )
    finally:
        con.close()

    if args.candidates_dir.exists():
        updated_files = 0
        updated_candidates = 0
        for path in sorted(args.candidates_dir.glob("????-??-??.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError, json.JSONDecodeError):
                continue
            changed_file = False
            for candidate in data.get("candidates") or []:
                if not isinstance(candidate, dict):
                    continue
                ids = candidate.get("source_message_ids")
                if not isinstance(ids, list) or not ids:
                    continue
                mapped = []
                for value in ids:
                    try:
                        old_id = int(value)
                    except (TypeError, ValueError):
                        continue
                    new_id = id_map.get(old_id)
                    if new_id is not None:
                        mapped.append(new_id)
                if mapped != ids:
                    candidate["source_message_ids"] = mapped
                    updated_candidates += 1
                    changed_file = True
            if changed_file:
                path.write_text(
                    json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
                )
                updated_files += 1
        print(
            f"updated candidates: {updated_candidates} in {updated_files} files"
        )
    return 1 if missing_memory_ids else 0


if __name__ == "__main__":
    raise SystemExit(main())
