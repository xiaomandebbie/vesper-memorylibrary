#!/usr/bin/env python3
"""Import extracted memory candidates into memory.db.

This script is intentionally separate from extraction.  The default imports
validated candidates as approved chat memories, because the owner explicitly
asked for the full extraction to become the real library.  Use --status draft
to stage them for a review pass instead.
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from datetime import date, datetime, timezone, timedelta
from pathlib import Path


LOCAL_TZ = timezone(timedelta(hours=8))
BASE_DIR = Path(__file__).resolve().parents[1]
DEFAULT_MEMORY_DB = BASE_DIR / "data" / "memory.db"
DEFAULT_CANDIDATES = BASE_DIR / "data" / "memory_candidates"


def now_iso() -> str:
    return datetime.now(LOCAL_TZ).isoformat(timespec="seconds")


def load_candidate_files(directory: Path) -> list[tuple[dict, dict]]:
    batches: list[tuple[dict, dict]] = []
    for path in sorted(directory.glob("????-??-??.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            print(f"skip invalid JSON: {path.name}", file=sys.stderr)
            continue
        for candidate in data.get("candidates") or []:
            if isinstance(candidate, dict) and candidate.get("title") and candidate.get("story"):
                batches.append((data, candidate))
    return batches


def get_tag_id(db: sqlite3.Connection, name: str) -> int:
    row = db.execute("SELECT id FROM tags WHERE name = ?", (name,)).fetchone()
    if row:
        return int(row[0])
    return int(db.execute("INSERT INTO tags(name) VALUES (?)", (name,)).lastrowid)


def normalized(value: object) -> str:
    return re.sub(r"\s+", "", str(value or "")).lower()


def read_source_ref(value: object) -> dict:
    try:
        parsed = json.loads(str(value or "{}"))
    except (TypeError, ValueError, json.JSONDecodeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def existing_signatures(
    db: sqlite3.Connection,
) -> tuple[set[tuple[str, str]], set[tuple[str, str]], dict[str, list[set[int]]]]:
    titles: set[tuple[str, str]] = set()
    excerpts: set[tuple[str, str]] = set()
    source_ids: dict[str, list[set[int]]] = {}
    for row in db.execute(
        "SELECT title, event_date, source_ref, deleted_at FROM memories WHERE source = 'chat'"
    ):
        ref = read_source_ref(row["source_ref"])
        source_date = str(ref.get("source_date") or row["event_date"] or "")
        title = normalized(row["title"])
        subtitle = str(ref.get("short_title") or "").strip()
        if title:
            titles.add((source_date, title))
        if subtitle:
            titles.add((source_date, normalized(subtitle)))
        excerpt = normalized(ref.get("source_excerpt"))
        if excerpt:
            excerpts.add((source_date, excerpt))
        ids = {
            int(value)
            for value in (ref.get("source_message_ids") or [])
            if str(value).isdigit()
        }
        if ids:
            source_ids.setdefault(source_date, []).append(ids)
    return titles, excerpts, source_ids


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--memory-db", type=Path, default=DEFAULT_MEMORY_DB)
    parser.add_argument("--candidates", type=Path, default=DEFAULT_CANDIDATES)
    parser.add_argument("--status", choices=["draft", "approved"], default="approved")
    parser.add_argument("--replace-chat", action="store_true")
    parser.add_argument("--incremental", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--min-weight", type=int, default=1)
    args = parser.parse_args(argv)

    if not args.memory_db.exists():
        raise SystemExit(f"Memory database not found: {args.memory_db}")
    if not args.candidates.exists():
        raise SystemExit(f"Candidate directory not found: {args.candidates}")

    batches = load_candidate_files(args.candidates)
    print(f"candidates loaded: {len(batches)}")

    con = sqlite3.connect(args.memory_db)
    con.row_factory = sqlite3.Row
    owner_row = con.execute(
        "SELECT id FROM users ORDER BY CASE WHEN role = 'owner' THEN 0 ELSE 1 END, id LIMIT 1"
    ).fetchone()
    owner_id = int(owner_row["id"]) if owner_row else None

    if args.replace_chat:
        con.execute("DELETE FROM memories WHERE source = 'chat'")
        con.commit()

    existing_titles, existing_excerpts, existing_ids = existing_signatures(con)
    inserted = 0
    skipped = 0
    for batch, candidate in batches:
        try:
            weight = int(candidate.get("weight") or 5)
        except (TypeError, ValueError):
            weight = 5
        if weight < args.min_weight:
            skipped += 1
            continue
        source_date = str(candidate.get("source_date") or batch.get("date") or "")
        event_date = str(candidate.get("event_date") or source_date)
        try:
            event_date = date.fromisoformat(event_date[:10]).isoformat()
        except ValueError:
            try:
                event_date = date.fromisoformat(source_date[:10]).isoformat()
            except ValueError:
                event_date = None
        ref = {
            "kind": "chat_extraction",
            "model": batch.get("model", ""),
            "source_date": source_date,
            "title_en": candidate.get("title_en", ""),
            "source_excerpt": candidate.get("source_excerpt", ""),
            "source_excerpt_verified": bool(candidate.get("source_excerpt_verified")),
            "source_message_ids": candidate.get("source_message_ids", []),
        }
        candidate_title_key = (source_date, normalized(candidate.get("title")))
        candidate_excerpt_key = (source_date, normalized(candidate.get("source_excerpt")))
        candidate_ids = {
            int(value)
            for value in (candidate.get("source_message_ids") or [])
            if str(value).isdigit()
        }
        duplicate = False
        if args.incremental:
            if candidate_title_key in existing_titles:
                duplicate = True
            if candidate_excerpt_key in existing_excerpts:
                duplicate = True
            if candidate_ids:
                for existing in existing_ids.get(source_date, []):
                    overlap = len(candidate_ids & existing)
                    if overlap >= 2 and overlap / max(1, min(len(candidate_ids), len(existing))) >= 0.5:
                        duplicate = True
                        break
        if duplicate:
            skipped += 1
            continue
        if args.dry_run:
            inserted += 1
            continue
        cursor = con.execute(
            """
            INSERT INTO memories
                (title, story, event_date, weight, status, source, source_ref,
                 created_by, updated_by, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, 'chat', ?, ?, ?, ?, ?)
            """,
            (
                str(candidate.get("title", "")).strip(),
                str(candidate.get("story", "")).strip(),
                event_date or None,
                max(1, min(10, weight)),
                args.status,
                json.dumps(ref, ensure_ascii=False),
                owner_id,
                owner_id,
                now_iso(),
                now_iso(),
            ),
        )
        memory_id = int(cursor.lastrowid)
        for tag in candidate.get("tags") or []:
            name = str(tag).strip()
            if not name:
                continue
            tag_id = get_tag_id(con, name[:30])
            con.execute(
                "INSERT OR IGNORE INTO memory_tags(memory_id, tag_id) VALUES (?, ?)",
                (memory_id, tag_id),
            )
        inserted += 1
        if args.incremental:
            existing_titles.add(candidate_title_key)
            if candidate_excerpt_key[1]:
                existing_excerpts.add(candidate_excerpt_key)
            if candidate_ids:
                existing_ids.setdefault(source_date, []).append(candidate_ids)
    con.commit()
    con.close()
    print(
        f"inserted={inserted} skipped={skipped} status={args.status} "
        f"source={'chat' if args.replace_chat else 'existing-chat-preserved'} "
        f"incremental={args.incremental} dry_run={args.dry_run}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
