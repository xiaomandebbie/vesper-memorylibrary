#!/usr/bin/env python3
"""Fill chat_chunks.embedding with SiliconFlow embeddings.

Set SILICONFLOW_API_KEY in the environment or in .env.
The script is resumable: chunks with a current embedding for the configured
model are skipped unless --force is given.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sqlite3
import struct
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone, timedelta
from pathlib import Path


LOCAL_TZ = timezone(timedelta(hours=8))
BASE_DIR = Path(__file__).resolve().parents[1]
DEFAULT_DB = BASE_DIR / "data" / "chat.db"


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


def now_iso() -> str:
    return datetime.now(LOCAL_TZ).isoformat(timespec="seconds")


def normalize(vec: list[float]) -> list[float]:
    norm = math.sqrt(sum(v * v for v in vec))
    if not norm:
        return []
    return [v / norm for v in vec]


def pack_vector(vec: list[float]) -> bytes:
    return struct.pack(f"<{len(vec)}f", *vec)


def request_embeddings(api_key: str, base_url: str, model: str, texts: list[str]) -> list[list[float]]:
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
    with urllib.request.urlopen(req, timeout=90) as response:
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
        vectors.append([float(x) for x in vector])
    if len(vectors) != len(texts):
        raise ValueError("Embedding response count mismatch")
    return vectors


def record_meta(con: sqlite3.Connection, model: str) -> int:
    embedded = con.execute(
        "SELECT COUNT(*) FROM chat_chunks WHERE embedding IS NOT NULL"
    ).fetchone()[0]
    dim_row = con.execute(
        """
        SELECT embedding_dim FROM chat_chunks
        WHERE embedding IS NOT NULL AND embedding_dim IS NOT NULL
        LIMIT 1
        """
    ).fetchone()
    meta = {
        "embedding_model": model,
        "embedded_chunk_count": str(embedded),
        "embedding_dim": str(dim_row[0]) if dim_row else "",
        "embedding_updated_at": now_iso(),
    }
    con.executemany(
        """
        INSERT INTO chat_meta(key, value) VALUES (?, ?)
        ON CONFLICT(key) DO UPDATE SET value = excluded.value
        """,
        list(meta.items()),
    )
    con.commit()
    return embedded


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--batch-size", type=int, default=16)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)

    load_env_file(BASE_DIR / ".env")
    api_key = os.getenv("SILICONFLOW_API_KEY", "").strip()
    base_url = os.getenv("SILICONFLOW_BASE_URL", "https://api.siliconflow.cn/v1").strip()
    model = os.getenv("SILICONFLOW_EMBEDDING_MODEL", "BAAI/bge-m3").strip()
    if not api_key:
        raise SystemExit(
"SILICONFLOW_API_KEY is not configured. Add it to .env "
            "(or the server environment) and run this script again."
        )
    if not args.db.exists():
        raise SystemExit(f"Chat database not found: {args.db}. Run import_chat.py first.")

    con = sqlite3.connect(args.db)
    con.execute("PRAGMA temp_store = MEMORY")
    if args.force:
        rows = con.execute(
            "SELECT id, text FROM chat_chunks WHERE text <> '' ORDER BY id"
        ).fetchall()
    else:
        rows = con.execute(
            """
            SELECT id, text FROM chat_chunks
            WHERE text <> '' AND (
                embedding IS NULL OR embedding_model IS NULL OR embedding_model <> ?
            )
            ORDER BY id
            """,
            (model,),
        ).fetchall()
    if args.limit:
        rows = rows[: args.limit]
    if not rows:
        embedded = record_meta(con, model)
        print(f"No chunks need embedding. Index already has {embedded} embeddings ({model}).")
        con.close()
        return 0

    total = len(rows)
    done = 0
    batch_size = max(1, args.batch_size)
    for start in range(0, total, batch_size):
        batch = rows[start : start + batch_size]
        texts = [row[1] for row in batch]
        vectors = None
        for attempt in range(3):
            try:
                vectors = request_embeddings(api_key, base_url, model, texts)
                break
            except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, ValueError, json.JSONDecodeError) as exc:
                if attempt == 2:
                    raise SystemExit(f"Embedding request failed after retries: {exc}")
                time.sleep(1.5 * (attempt + 1))
        assert vectors is not None
        updates = []
        for (chunk_id, _text), vector in zip(batch, vectors):
            normalized = normalize(vector)
            if not normalized:
                continue
            updates.append(
                (
                    pack_vector(normalized),
                    model,
                    len(normalized),
                    now_iso(),
                    chunk_id,
                )
            )
        con.executemany(
            """
            UPDATE chat_chunks
            SET embedding = ?, embedding_model = ?, embedding_dim = ?,
                embedding_updated_at = ?
            WHERE id = ?
            """,
            updates,
        )
        con.commit()
        done += len(batch)
        print(f"embedded {done}/{total} chunks", flush=True)
    embedded = record_meta(con, model)
    con.close()
    print(f"done: {done} new chunks ({model}); index has {embedded} embeddings")
    return 0


if __name__ == "__main__":
    sys.exit(main())
