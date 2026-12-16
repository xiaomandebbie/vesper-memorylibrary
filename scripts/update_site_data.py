#!/usr/bin/env python3
"""Run the server-side part of a full WeChat refresh.

The local one-click script decrypts and imports the WeChat source into a fresh
chat.db, uploads it, and invokes this script.  This script then preserves
embeddings for unchanged chat chunks, embeds new chunks, extracts memories for
changed days, imports new candidates idempotently, shortens titles, embeds
memories, and rebuilds the visualization stats.
"""
from __future__ import annotations

import argparse
import os
import shutil
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

try:
    import fcntl
except ImportError:  # Windows is only used for local orchestration/tests.
    fcntl = None


LOCAL_TZ = timezone(timedelta(hours=8))
BASE_DIR = Path(__file__).resolve().parents[1]
DATA_DIR = BASE_DIR / "data"
SCRIPTS_DIR = BASE_DIR / "scripts"


def stamp() -> str:
    return datetime.now(LOCAL_TZ).strftime("%Y%m%d%H%M%S")


def backup(path: Path, label: str) -> Path | None:
    if not path.exists():
        return None
    target = path.with_name(f"{path.name}.bak-{label}-{stamp()}")
    shutil.copy2(path, target)
    print(f"backup: {target.name}", flush=True)
    return target


def run_script(name: str, *arguments: str) -> int:
    command = [sys.executable, str(SCRIPTS_DIR / name), *arguments]
    print("+ " + " ".join(command), flush=True)
    result = subprocess.run(command)
    if result.returncode:
        print(f"warning: {name} exited with {result.returncode}", flush=True)
    return result.returncode


def install_chat_db(incoming: Path, old_backup: Path | None) -> None:
    old = DATA_DIR / "chat.db"
    probe = sqlite3.connect(f"file:{incoming.resolve()}?mode=ro", uri=True)
    try:
        if not probe.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='chat_messages'"
        ).fetchone():
            raise SystemExit("incoming chat database has no chat_messages table")
        print(
            "incoming messages:",
            probe.execute("SELECT COUNT(*) FROM chat_messages").fetchone()[0],
            flush=True,
        )
    finally:
        probe.close()

    if old.exists():
        stable = run_script(
            "check_chat_id_stability.py",
            "--old",
            str(old),
            "--new",
            str(incoming),
        )
        if stable:
            raise SystemExit(
                "chat message IDs changed; refusing to replace chat.db "
                "(memory source links would break)"
            )
        run_script(
            "carry_chat_embeddings.py",
            "--old",
            str(old),
            "--new",
            str(incoming),
        )
    target = DATA_DIR / "chat.db.incoming"
    if incoming.resolve() != target.resolve():
        shutil.copy2(incoming, target)
    os.replace(target, old)
    print("chat.db replaced", flush=True)
    if old_backup is not None:
        remapped = run_script(
            "remap_chat_ids.py",
            "--old-chat",
            str(old_backup),
            "--new-chat",
            str(old),
            "--memory-db",
            str(DATA_DIR / "memory.db"),
            "--candidates-dir",
            str(DATA_DIR / "memory_candidates"),
        )
        if remapped:
            raise SystemExit(
                "memory source-id remap failed after chat.db replacement; "
                "restore the chat/memory backups before retrying"
            )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--incoming-chat-db", type=Path, default=None)
    parser.add_argument("--skip-chat-embeddings", action="store_true")
    parser.add_argument("--skip-extract", action="store_true")
    parser.add_argument("--skip-import", action="store_true")
    parser.add_argument("--skip-titles", action="store_true")
    parser.add_argument("--skip-memory-embeddings", action="store_true")
    parser.add_argument("--skip-stats", action="store_true")
    parser.add_argument("--force-extract", action="store_true")
    parser.add_argument("--force-memory-embeddings", action="store_true")
    args = parser.parse_args(argv)

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    lock_handle = open(DATA_DIR / ".site-update.lock", "w")
    if fcntl is not None:
        try:
            fcntl.flock(lock_handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("another site update is already running")

    errors: list[str] = []

    memory_backup = backup(DATA_DIR / "memory.db", "update")
    if args.incoming_chat_db:
        if not args.incoming_chat_db.exists():
            raise SystemExit(f"incoming chat database not found: {args.incoming_chat_db}")
        chat_backup = backup(DATA_DIR / "chat.db", "update")
        install_chat_db(args.incoming_chat_db, chat_backup)

    if not args.skip_chat_embeddings:
        if run_script("embed_chat.py", "--db", str(DATA_DIR / "chat.db")):
            errors.append("embed_chat")
    if not args.skip_extract:
        extract_args = ["--chat-db", str(DATA_DIR / "chat.db"), "--only-changed"]
        if args.force_extract:
            extract_args.append("--force")
        if run_script("extract_memories.py", *extract_args):
            errors.append("extract_memories")
    if not args.skip_import:
        if run_script("import_memory_candidates.py", "--incremental"):
            errors.append("import_memory_candidates")
    if not args.skip_titles:
        if run_script("shorten_memory_titles.py"):
            errors.append("shorten_memory_titles")
    if not args.skip_memory_embeddings:
        embed_args = ["--db", str(DATA_DIR / "memory.db")]
        if args.force_memory_embeddings:
            embed_args.append("--force")
        if run_script("embed_memories.py", *embed_args):
            errors.append("embed_memories")
    if not args.skip_stats:
        if run_script("build_chat_stats.py"):
            errors.append("build_chat_stats")

    print(
        "site update finished"
        + (f" with errors: {', '.join(errors)}" if errors else ""),
        flush=True,
    )
    lock_handle.close()
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
