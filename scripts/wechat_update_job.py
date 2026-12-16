#!/usr/bin/env python3
"""Local-agent queue for web-triggered WeChat updates.

The website only writes a pending job into the shared SQLite database.  The
resident listener on the owner's PC claims it through SSH, runs the normal
one-click updater, and records the result here.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parents[1]
DEFAULT_DB = BASE_DIR / "data" / "memory.db"
LOCAL_TZ = timezone(timedelta(hours=8))
STALE_MINUTES = 120


def now_iso() -> str:
    return datetime.now(LOCAL_TZ).isoformat(timespec="seconds")


def connect(path: Path) -> sqlite3.Connection:
    con = sqlite3.connect(path, timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA busy_timeout = 15000")
    con.executescript(
        """
        CREATE TABLE IF NOT EXISTS wechat_update_jobs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            status TEXT NOT NULL DEFAULT 'pending'
                CHECK (status IN ('pending', 'running', 'done', 'error')),
            requested_by INTEGER,
            created_at TEXT NOT NULL,
            started_at TEXT,
            finished_at TEXT,
            message TEXT
        );
        CREATE TABLE IF NOT EXISTS wechat_update_agent (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            last_seen_at TEXT NOT NULL
        );
        """
    )
    return con


def touch_agent(con: sqlite3.Connection) -> None:
    con.execute(
        """
        INSERT INTO wechat_update_agent(id, last_seen_at)
        VALUES (1, ?)
        ON CONFLICT(id) DO UPDATE SET last_seen_at = excluded.last_seen_at
        """,
        (now_iso(),),
    )


def claim(con: sqlite3.Connection) -> dict | None:
    con.execute("BEGIN IMMEDIATE")
    touch_agent(con)
    cutoff = (
        datetime.now(LOCAL_TZ) - timedelta(minutes=STALE_MINUTES)
    ).isoformat(timespec="seconds")
    con.execute(
        """
        UPDATE wechat_update_jobs
        SET status = 'error', finished_at = ?,
            message = '本机监听程序超过两小时没有回报，任务已标记为超时。'
        WHERE status = 'running' AND started_at IS NOT NULL AND started_at < ?
        """,
        (now_iso(), cutoff),
    )
    row = con.execute(
        """
        SELECT id, requested_by, created_at
        FROM wechat_update_jobs
        WHERE status = 'pending'
        ORDER BY id
        LIMIT 1
        """
    ).fetchone()
    job = None
    if row:
        started = now_iso()
        con.execute(
            """
            UPDATE wechat_update_jobs
            SET status = 'running', started_at = ?,
                message = '本机监听程序已领取，开始更新。'
            WHERE id = ? AND status = 'pending'
            """,
            (started, int(row["id"])),
        )
        job = {
            "id": int(row["id"]),
            "status": "running",
            "requested_by": row["requested_by"],
            "created_at": row["created_at"],
            "started_at": started,
        }
    con.commit()
    return job


def complete(
    con: sqlite3.Connection, job_id: int, status: str, message: str
) -> bool:
    con.execute("BEGIN IMMEDIATE")
    touch_agent(con)
    row = con.execute(
        "SELECT id, status FROM wechat_update_jobs WHERE id = ?", (job_id,)
    ).fetchone()
    if not row:
        con.rollback()
        return False
    if not message:
        message = "本机更新完成。" if status == "done" else "本机更新失败。"
    con.execute(
        """
        UPDATE wechat_update_jobs
        SET status = ?, finished_at = ?, message = ?
        WHERE id = ?
        """,
        (status, now_iso(), message, job_id),
    )
    con.commit()
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["claim", "complete"])
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--id", type=int, default=0)
    parser.add_argument("--status", choices=["done", "error"], default="done")
    parser.add_argument("--message", default="")
    args = parser.parse_args(argv)

    con = connect(args.db)
    try:
        if args.command == "claim":
            print(json.dumps({"job": claim(con)}, ensure_ascii=False))
            return 0
        if not args.id:
            print(json.dumps({"ok": False, "error": "missing --id"}))
            return 1
        ok = complete(con, args.id, args.status, args.message)
        print(json.dumps({"ok": ok, "id": args.id, "status": args.status}, ensure_ascii=False))
        return 0 if ok else 1
    finally:
        con.close()


if __name__ == "__main__":
    raise SystemExit(main())
