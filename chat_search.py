from __future__ import annotations

import math
import os
import re
import sqlite3
import struct
import threading
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Iterable

try:
    import numpy as np
except Exception:  # pragma: no cover - numpy is an optional optimisation
    np = None


LOCAL_TZ = timezone(timedelta(hours=8))

# Chat chunks are written once and then only change when chat.db is replaced.
# Keep the normalized vectors in process memory so every query reuses one
# resident matrix instead of re-reading thousands of blobs from SQLite.
_SEMANTIC_CACHE: dict[tuple, tuple[list[int], object]] = {}
_SEMANTIC_CACHE_LOCK = threading.Lock()


def open_chat_db(path: str | Path) -> sqlite3.Connection:
    path = Path(path)
    con = sqlite3.connect(f"file:{path.resolve()}?mode=ro", uri=True, timeout=10)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA temp_store = MEMORY")
    return con


def chat_meta(con: sqlite3.Connection) -> dict:
    return {
        row["key"]: row["value"]
        for row in con.execute("SELECT key, value FROM chat_meta").fetchall()
    }


def get_chat_info(con: sqlite3.Connection) -> dict:
    meta = chat_meta(con)
    embedded = con.execute(
        "SELECT COUNT(*) AS n FROM chat_chunks WHERE embedding IS NOT NULL"
    ).fetchone()["n"]
    return {
        "target_name": meta.get("target_name", ""),
        "owner_label": meta.get("owner_label", "读者甲"),
        "partner_label": meta.get("partner_label", "读者乙"),
        "message_count": int(meta.get("message_count", "0") or 0),
        "chunk_count": int(meta.get("chunk_count", "0") or 0),
        "searchable_message_count": int(meta.get("searchable_message_count", "0") or 0),
        "embedded_chunk_count": embedded,
        "first_timestamp": int(meta.get("first_timestamp", "0") or 0),
        "last_timestamp": int(meta.get("last_timestamp", "0") or 0),
        "imported_at": meta.get("imported_at", ""),
        "embedding_model": meta.get("embedding_model", ""),
    }


def normalize_vector(vector: Iterable[float]) -> list[float]:
    values = [float(v) for v in vector]
    norm = math.sqrt(sum(v * v for v in values))
    if not norm:
        return []
    return [v / norm for v in values]


def unpack_vector(blob: bytes | None) -> list[float] | None:
    if not blob:
        return None
    if len(blob) % 4:
        return None
    count = len(blob) // 4
    try:
        return list(struct.unpack(f"<{count}f", blob))
    except Exception:
        return None


def _dot(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


def query_terms(query: str) -> list[str]:
    normalized = query.strip().lower()
    if not normalized:
        return []
    return [
        part
        for part in re.split(r"[\s,，。.!！?？、;；:：]+", normalized)
        if part
    ]


def keyword_score(text: str, query: str, terms: list[str]) -> float:
    if not terms:
        return 0.0
    haystack = text.lower()
    if query.strip().lower() and query.strip().lower() in haystack:
        return 1.0
    matched = sum(1 for term in terms if term in haystack)
    if not matched:
        return 0.0
    return 0.75 * (matched / len(terms))


def _semantic_scores(rows: list[sqlite3.Row], query_vector: list[float], embedding_model: str | None) -> dict[int, float]:
    if not query_vector or not embedding_model:
        return {}
    qvec = normalize_vector(query_vector)
    if not qvec:
        return {}

    eligible: list[tuple[int, bytes]] = []
    for row in rows:
        if not row["embedding"]:
            continue
        if row["embedding_model"] and row["embedding_model"] != embedding_model:
            continue
        if row["embedding_dim"] and row["embedding_dim"] != len(qvec):
            continue
        eligible.append((row["id"], row["embedding"]))
    if not eligible:
        return {}

    if np is not None:
        try:
            matrix = np.stack(
                [np.frombuffer(blob, dtype="<f4").astype("float32") for _id, blob in eligible]
            )
            if matrix.ndim != 2 or matrix.shape[1] != len(qvec):
                return {}
            scores = matrix @ np.asarray(qvec, dtype="float32")
            return {eligible[i][0]: float(scores[i]) for i in range(len(eligible))}
        except Exception:
            pass

    scores: dict[int, float] = {}
    for chunk_id, blob in eligible:
        vec = unpack_vector(blob)
        if vec and len(vec) == len(qvec):
            scores[chunk_id] = _dot(qvec, vec)
    return scores


def _resident_semantic_scores(
    con: sqlite3.Connection,
    query_vector: list[float],
    embedding_model: str | None,
    cache_tag: str,
) -> dict[int, float]:
    if not query_vector or not embedding_model:
        return {}
    qvec = normalize_vector(query_vector)
    if not qvec:
        return {}

    db_path = ""
    try:
        row = con.execute("PRAGMA database_list").fetchone()
        db_path = str(row[2] or "") if row else ""
    except sqlite3.Error:
        pass
    mtime_ns = 0
    size = 0
    if db_path:
        try:
            stat = os.stat(db_path)
            mtime_ns = stat.st_mtime_ns
            size = stat.st_size
        except OSError:
            pass
    key = (db_path, mtime_ns, size, embedding_model, len(qvec), cache_tag)

    with _SEMANTIC_CACHE_LOCK:
        cached = _SEMANTIC_CACHE.get(key)
    if cached is None:
        rows = con.execute(
            """
            SELECT id, embedding, embedding_model, embedding_dim
            FROM chat_chunks
            WHERE embedding IS NOT NULL
            ORDER BY id
            """
        ).fetchall()
        ids: list[int] = []
        blobs: list[bytes] = []
        for chunk in rows:
            if not chunk["embedding"]:
                continue
            if chunk["embedding_model"] and chunk["embedding_model"] != embedding_model:
                continue
            if chunk["embedding_dim"] and chunk["embedding_dim"] != len(qvec):
                continue
            ids.append(int(chunk["id"]))
            blobs.append(chunk["embedding"])

        matrix = None
        vectors = None
        if np is not None and blobs:
            try:
                matrix = np.stack(
                    [np.frombuffer(blob, dtype="<f4").astype("float32") for blob in blobs]
                )
                if matrix.ndim != 2 or matrix.shape[1] != len(qvec):
                    matrix = None
            except Exception:
                matrix = None
        if matrix is None and blobs:
            vectors = []
            valid_ids = []
            for chunk_id, blob in zip(ids, blobs):
                vec = unpack_vector(blob)
                if vec and len(vec) == len(qvec):
                    valid_ids.append(chunk_id)
                    vectors.append(vec)
            ids = valid_ids
        cached = (ids, matrix if matrix is not None else vectors)
        with _SEMANTIC_CACHE_LOCK:
            _SEMANTIC_CACHE.clear()
            _SEMANTIC_CACHE[key] = cached

    ids, index = cached
    if index is None or not ids:
        return {}
    if np is not None and hasattr(index, "shape"):
        try:
            scores = index @ np.asarray(qvec, dtype="float32")
            return {ids[i]: float(scores[i]) for i in range(len(ids))}
        except Exception:
            return {}

    vectors = index if isinstance(index, list) else []
    scores: dict[int, float] = {}
    for chunk_id, vec in zip(ids, vectors):
        if vec and len(vec) == len(qvec):
            scores[chunk_id] = _dot(qvec, vec)
    return scores


def warm_chat_semantic_index(
    con: sqlite3.Connection, embedding_model: str | None = None
) -> bool:
    """Load the vector matrix once so it stays resident in this worker."""
    try:
        meta = chat_meta(con)
        model = embedding_model or meta.get("embedding_model", "")
        dim_raw = str(meta.get("embedding_dim", "") or "")
        if not model:
            return False
        if not dim_raw.isdigit():
            row = con.execute(
                """
                SELECT embedding_dim FROM chat_chunks
                WHERE embedding IS NOT NULL AND embedding_dim IS NOT NULL
                LIMIT 1
                """
            ).fetchone()
            dim_raw = str(row["embedding_dim"]) if row else ""
        dim = int(dim_raw) if dim_raw.isdigit() else 0
        if dim <= 0:
            return False
        cache_tag = str(meta.get("imported_at", "")) + ":" + str(
            meta.get("embedded_chunk_count", "")
        )
        probe = [1.0] + [0.0] * (dim - 1)
        _resident_semantic_scores(con, probe, model, cache_tag)
        return True
    except Exception:
        return False


def resident_semantic_index_info() -> dict:
    with _SEMANTIC_CACHE_LOCK:
        sizes = [len(value[0]) for value in _SEMANTIC_CACHE.values()]
    return {
        "loaded": bool(sizes),
        "embedded_chunk_count": max(sizes) if sizes else 0,
    }


def _messages_for_chunk(
    con: sqlite3.Connection, start_message_id: int, end_message_id: int, labels: dict
) -> list[dict]:
    rows = con.execute(
        """
        SELECT id, created_at, created_iso, role, is_sender, message_type, subtype,
               content, source_db, source_local_id
        FROM chat_messages
        WHERE id BETWEEN ? AND ?
        ORDER BY id
        """,
        (start_message_id, end_message_id),
    ).fetchall()
    messages = []
    for row in rows:
        role = row["role"]
        messages.append(
            {
                "id": row["id"],
                "created_at": row["created_at"],
                "created_iso": row["created_iso"],
                "role": role,
                "sender_label": labels.get(role, role),
                "is_sender": bool(row["is_sender"]),
                "message_type": row["message_type"],
                "subtype": row["subtype"],
                "content": row["content"],
            }
        )
    return messages


def _chat_labels(con: sqlite3.Connection) -> dict:
    labels = {"owner": "读者甲", "partner": "读者乙"}
    try:
        meta = chat_meta(con)
        labels["owner"] = meta.get("owner_label", labels["owner"])
        labels["partner"] = meta.get("partner_label", labels["partner"])
    except Exception:
        pass
    return labels


def _best_focus_message_id(
    messages: list[dict], query: str, terms: list[str]
) -> int | None:
    best_id = None
    best_score = -1.0
    for message in messages:
        score = keyword_score(str(message.get("content") or ""), query, terms)
        if score > best_score:
            best_score = score
            best_id = message.get("id")
    if best_id is not None and best_score > 0:
        return int(best_id)
    for message in messages:
        if message.get("content"):
            return int(message["id"])
    return None


def get_chat_focus(
    con: sqlite3.Connection, message_id: int, radius: int = 10
) -> dict | None:
    labels = _chat_labels(con)
    row = con.execute(
        """
        SELECT id, created_at, created_iso, role, is_sender, message_type, subtype,
               content, source_db, source_local_id
        FROM chat_messages WHERE id = ?
        """,
        (message_id,),
    ).fetchone()
    if not row:
        return None
    focus = {
        "id": row["id"],
        "created_at": row["created_at"],
        "created_iso": row["created_iso"],
        "role": row["role"],
        "sender_label": labels.get(row["role"], row["role"]),
        "is_sender": bool(row["is_sender"]),
        "message_type": row["message_type"],
        "subtype": row["subtype"],
        "content": row["content"],
    }
    chunk = con.execute(
        """
        SELECT id, start_message_id, end_message_id
        FROM chat_chunks
        WHERE start_message_id <= ? AND end_message_id >= ?
        ORDER BY id LIMIT 1
        """,
        (message_id, message_id),
    ).fetchone()
    if chunk:
        messages = _messages_for_chunk(
            con, chunk["start_message_id"], chunk["end_message_id"], labels
        )
        chunk_id = chunk["id"]
    else:
        rows = con.execute(
            """
            SELECT id, created_at, created_iso, role, is_sender, message_type, subtype,
                   content
            FROM chat_messages
            WHERE id BETWEEN ? AND ? ORDER BY id
            """,
            (message_id - radius, message_id + radius),
        ).fetchall()
        messages = [
            {
                "id": item["id"],
                "created_at": item["created_at"],
                "created_iso": item["created_iso"],
                "role": item["role"],
                "sender_label": labels.get(item["role"], item["role"]),
                "is_sender": bool(item["is_sender"]),
                "message_type": item["message_type"],
                "subtype": item["subtype"],
                "content": item["content"],
            }
            for item in rows
        ]
        chunk_id = None
    focus_index = next(
        (index for index, item in enumerate(messages) if item["id"] == message_id),
        -1,
    )
    if focus_index < 0:
        return None
    return {
        "focus": focus,
        "messages": messages,
        "focus_index": focus_index,
        "visible_start": max(0, focus_index - radius),
        "visible_end": min(len(messages) - 1, focus_index + radius),
        "chunk_id": chunk_id,
    }


def find_focus_for_memory(
    con: sqlite3.Connection, message_ids: list[int], excerpt: str = ""
) -> int | None:
    ids = [int(value) for value in message_ids if str(value).isdigit()]
    if not ids:
        return None
    rows = con.execute(
        f"SELECT id, content FROM chat_messages WHERE id IN ({','.join('?' * len(ids))})",
        ids,
    ).fetchall()
    if not rows:
        return None
    content_by_id = {int(row["id"]): str(row["content"] or "") for row in rows}
    normalized_excerpt = re.sub(r"\s+", "", excerpt or "")
    if normalized_excerpt:
        for message_id in ids:
            content = re.sub(r"\s+", "", content_by_id.get(message_id, ""))
            if content and normalized_excerpt in content:
                return message_id
    terms = query_terms(excerpt)
    for message_id in ids:
        content = content_by_id.get(message_id)
        if content is not None:
            return message_id
    return None


def search_chat(
    con: sqlite3.Connection,
    query: str,
    *,
    query_vector: list[float] | None = None,
    embedding_model: str | None = None,
    limit: int = 8,
    min_similarity: float = 0.22,
) -> list[dict]:
    """Return chat chunks ranked by hybrid keyword + embedding relevance.

    Keyword-only search is intentional when no embedding is available; it
    checks exact substrings, which works well for short Chinese terms.
    """
    query = (query or "").strip()[:500]
    if not query:
        return []
    terms = query_terms(query)
    labels = {
        "owner": "读者甲",
        "partner": "读者乙",
    }
    meta: dict = {}
    try:
        meta = chat_meta(con)
        labels["owner"] = meta.get("owner_label", labels["owner"])
        labels["partner"] = meta.get("partner_label", labels["partner"])
    except Exception:
        pass

    rows = con.execute(
        """
        SELECT id, chunk_key, start_message_id, end_message_id, start_timestamp,
               end_timestamp, message_count, searchable_message_count, char_count,
               text, embedding_model, embedding_dim
        FROM chat_chunks
        ORDER BY id
        """
    ).fetchall()
    if not rows:
        return []

    cache_tag = str(meta.get("imported_at", "")) + ":" + str(
        meta.get("embedded_chunk_count", "")
    )
    semantic = _resident_semantic_scores(
        con, query_vector or [], embedding_model, cache_tag
    )
    candidates: list[dict] = []
    for row in rows:
        kw = keyword_score(row["text"], query, terms)
        semantic_score = semantic.get(row["id"])
        if semantic_score is not None:
            semantic_positive = max(0.0, semantic_score)
            if kw <= 0 and semantic_score < min_similarity:
                continue
            score = semantic_positive * 0.7 + kw * 0.3
        else:
            if kw <= 0:
                continue
            score = kw
        candidates.append(
            {
                "id": row["id"],
                "chunk_key": row["chunk_key"],
                "start_message_id": row["start_message_id"],
                "end_message_id": row["end_message_id"],
                "start_timestamp": row["start_timestamp"],
                "end_timestamp": row["end_timestamp"],
                "message_count": row["message_count"],
                "searchable_message_count": row["searchable_message_count"],
                "char_count": row["char_count"],
                "text": row["text"],
                "keyword_score": round(kw, 4),
                "semantic_score": round(semantic_score, 4) if semantic_score is not None else None,
                "score": round(score, 4),
                "embedding_model": row["embedding_model"],
                "start_iso": datetime.fromtimestamp(
                    row["start_timestamp"], LOCAL_TZ
                ).strftime("%Y-%m-%d %H:%M"),
                "end_iso": datetime.fromtimestamp(
                    row["end_timestamp"], LOCAL_TZ
                ).strftime("%Y-%m-%d %H:%M"),
            }
        )

    candidates.sort(
        key=lambda item: (
            item["score"],
            item["semantic_score"] if item["semantic_score"] is not None else -1,
            item["end_timestamp"],
        ),
        reverse=True,
    )
    limit = max(1, min(int(limit), 20))
    results = candidates[:limit]
    for result in results:
        result["messages"] = _messages_for_chunk(
            con,
            result["start_message_id"],
            result["end_message_id"],
            labels,
        )
        result["focus_message_id"] = _best_focus_message_id(
            result["messages"], query, terms
        )
    return results
