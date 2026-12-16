#!/usr/bin/env python3
"""Copy unchanged chunk embeddings from an older chat.db into a new one."""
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
        print("old chat.db missing; nothing to carry")
        return 0
    old = sqlite3.connect(f"file:{args.old.resolve()}?mode=ro", uri=True)
    old.row_factory = sqlite3.Row
    new = sqlite3.connect(args.new)
    new.row_factory = sqlite3.Row
    carried = 0
    carried_by_text = 0
    try:
        text_embeddings = {}
        rows = old.execute(
            """
            SELECT chunk_key, text, embedding, embedding_model, embedding_dim, embedding_updated_at
            FROM chat_chunks
            WHERE embedding IS NOT NULL
            """
        )
        for row in rows:
            text_embeddings.setdefault(
                row["text"],
                (
                    row["embedding"],
                    row["embedding_model"],
                    row["embedding_dim"],
                    row["embedding_updated_at"],
                ),
            )
            cursor = new.execute(
                """
                UPDATE chat_chunks
                SET embedding = ?, embedding_model = ?, embedding_dim = ?, embedding_updated_at = ?
                WHERE chunk_key = ? AND text = ?
                """,
                (
                    row["embedding"],
                    row["embedding_model"],
                    row["embedding_dim"],
                    row["embedding_updated_at"],
                    row["chunk_key"],
                    row["text"],
                ),
            )
            carried += cursor.rowcount
        # Re-import can shift ids and therefore chunk keys.  Identical chunk
        # text still gets the same embedding, so preserve those too.
        for row in new.execute(
            "SELECT id, text FROM chat_chunks WHERE embedding IS NULL"
        ).fetchall():
            match = text_embeddings.get(row["text"])
            if match is None:
                continue
            embedding, model, dim, updated = match
            new.execute(
                """
                UPDATE chat_chunks
                SET embedding = ?, embedding_model = ?, embedding_dim = ?, embedding_updated_at = ?
                WHERE id = ?
                """,
                (embedding, model, dim, updated, row["id"]),
            )
            carried_by_text += 1
        new.commit()
        print(
            f"carried {carried} chunk embeddings "
            f"+ {carried_by_text} by identical text "
            f"({new.execute('SELECT COUNT(*) FROM chat_chunks WHERE embedding IS NOT NULL').fetchone()[0]} "
            f"/ {new.execute('SELECT COUNT(*) FROM chat_chunks').fetchone()[0]})"
        )
    finally:
        old.close()
        new.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
