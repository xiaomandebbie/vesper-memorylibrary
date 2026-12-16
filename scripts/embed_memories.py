#!/usr/bin/env python3
"""Backfill or refresh semantic embeddings for approved memories."""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone, timedelta
from pathlib import Path


LOCAL_TZ = timezone(timedelta(hours=8))
BASE_DIR = Path(__file__).resolve().parents[1]
DEFAULT_DB = BASE_DIR / "data" / "memory.db"
DEFAULT_MODEL = "BAAI/bge-m3"


def now_iso() -> str:
    return datetime.now(LOCAL_TZ).isoformat(timespec="seconds")


def load_env_file(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def request_embeddings(
    api_key: str, base_url: str, model: str, texts: list[str]
) -> list[list[float]]:
    payload = {"model": model, "input": texts}
    req = urllib.request.Request(
        base_url.rstrip("/") + "/embeddings",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": "Bearer " + api_key,
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=120) as response:
        data = json.loads(response.read().decode("utf-8"))
    items = data.get("data")
    if not isinstance(items, list):
        raise ValueError("Unexpected embedding response")
    items = sorted(items, key=lambda item: item.get("index", 0))
    vectors = []
    for item in items:
        vector = item.get("embedding")
        if not isinstance(vector, list) or not vector:
            raise ValueError("Embedding response contained an empty vector")
        vectors.append([float(value) for value in vector])
    if len(vectors) != len(texts):
        raise ValueError("Embedding response count mismatch")
    return vectors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--batch-size", type=int, default=16)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    load_env_file(BASE_DIR / ".env")
    api_key = os.getenv("SILICONFLOW_API_KEY", "").strip()
    base_url = os.getenv("SILICONFLOW_BASE_URL", "https://api.siliconflow.cn/v1").strip()
    model = os.getenv("SILICONFLOW_EMBEDDING_MODEL", DEFAULT_MODEL).strip()
    if not api_key and not args.dry_run:
        raise SystemExit("SILICONFLOW_API_KEY is not configured")
    if not args.db.exists():
        raise SystemExit(f"Memory database not found: {args.db}")

    con = sqlite3.connect(args.db)
    con.row_factory = sqlite3.Row
    rows = con.execute(
        """
        SELECT id, title, story, embedding, embedding_model
        FROM memories
        WHERE deleted_at IS NULL AND status = 'approved'
        ORDER BY id
        """
    ).fetchall()
    if not args.force:
        rows = [
            row
            for row in rows
            if not row["embedding"] or (row["embedding_model"] or "") != model
        ]
    if args.limit:
        rows = rows[: args.limit]

    tags_by_memory: dict[int, list[str]] = {}
    for row in con.execute(
        """
        SELECT mt.memory_id, t.name
        FROM memory_tags mt JOIN tags t ON t.id = mt.tag_id
        ORDER BY mt.memory_id, t.name
        """
    ):
        tags_by_memory.setdefault(int(row["memory_id"]), []).append(row["name"])

    print(
        f"memories={len(rows)} model={model} batch_size={args.batch_size} "
        f"force={args.force} dry_run={args.dry_run}",
        flush=True,
    )
    if args.dry_run:
        con.close()
        return 0

    done = 0
    failed = 0
    for start in range(0, len(rows), max(1, args.batch_size)):
        batch = rows[start : start + max(1, args.batch_size)]
        texts = []
        for row in batch:
            tags = " ".join(tags_by_memory.get(int(row["id"]), []))
            text = "\n".join([row["title"] or "", row["story"] or "", tags]).strip()
            texts.append(text[:8000])
        try:
            vectors = request_embeddings(api_key, base_url, model, texts)
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, ValueError, json.JSONDecodeError) as exc:
            failed += len(batch)
            print(f"batch {start // args.batch_size + 1} failed: {exc}", flush=True)
            time.sleep(1)
            continue
        now = now_iso()
        for row, vector in zip(batch, vectors):
            con.execute(
                """
                UPDATE memories
                SET embedding = ?, embedding_model = ?, embedding_updated_at = ?
                WHERE id = ?
                """,
                (json.dumps(vector), model, now, int(row["id"])),
            )
        con.commit()
        done += len(batch)
        print(
            f"[{min(start + len(batch), len(rows))}/{len(rows)}] embedded "
            f"{len(batch)} rows",
            flush=True,
        )
    con.close()
    print(f"finished embedded={done} failed={failed}", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
