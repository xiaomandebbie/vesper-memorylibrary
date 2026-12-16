#!/usr/bin/env python3
"""Import one WeChat conversation into the site's private chat index.

The source is the already-decrypted local WeChat message databases; the output
is a separate SQLite file used by the Flask app.  Only the requested talker is
read, so unrelated chats never enter the website database.

Usage (from the repository root):

    python scripts/import_chat.py --talker <wxid>

Default source: wechat-report/data/decrypted/Multi/de_MSG*.db
Default output: data/chat.db
"""
from __future__ import annotations

import argparse
import glob
import os
import sqlite3
import sys
from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Iterable


LOCAL_TZ = timezone(timedelta(hours=8))
SESSION_GAP_SECONDS = 30 * 60
MAX_CHUNK_CHARS = 1000
MAX_CHUNK_MESSAGES = 200
DEFAULT_TALKER = os.getenv("WECHAT_TALKER", "")
DEFAULT_TARGET_NAME = "对方"
DEFAULT_OWNER_LABEL = "读者甲"
DEFAULT_PARTNER_LABEL = "读者乙"

ROOT = Path(
    os.getenv("MEMORY_WECHAT_TOOLS_DIR") or Path(__file__).resolve().parents[1]
)
DEFAULT_SOURCE_DIR = ROOT / "wechat-report" / "data" / "decrypted" / "Multi"
DEFAULT_OUTPUT = Path(__file__).resolve().parents[1] / "data" / "chat.db"
SCHEMA = Path(__file__).resolve().parents[1] / "chat_schema.sql"


@dataclass
class Message:
    source_db: str
    source_local_id: int
    msg_svr_id: str | None
    message_type: int
    subtype: int
    is_sender: int
    created_at: int
    content: str
    searchable: bool
    global_id: int = 0


def iso_local(ts: int) -> str:
    return datetime.fromtimestamp(ts, LOCAL_TZ).isoformat(timespec="seconds")


def label_for(message_type: int, subtype: int) -> str:
    if message_type == 3:
        return "[图片]"
    if message_type == 34:
        return "[语音]"
    if message_type == 43:
        return "[视频]"
    if message_type == 47:
        return "[表情]"
    if message_type == 48:
        return "[位置]"
    if message_type == 49:
        if subtype == 57:
            return "[引用消息]"
        if subtype == 5:
            return "[链接]"
        if subtype == 6:
            return "[文件]"
        if subtype in {19, 33, 36}:
            return "[小程序]"
        if subtype == 2000:
            return "[转账]"
        if subtype == 2001:
            return "[红包]"
        return "[卡片消息]"
    if message_type == 50:
        return "[通话]"
    if message_type == 11000:
        return "[系统提示]"
    return "[其他消息]"


def normalize_message(
    source_db: str,
    local_id: int,
    msg_svr_id: str | None,
    message_type: int,
    subtype: int,
    is_sender: int,
    ts: int,
    raw_content: str | None,
) -> Message | None:
    raw = raw_content or ""
    subtype = subtype or 0
    if message_type == 1:
        content = raw
        searchable = bool(content)
    elif message_type == 10000:
        content = raw or "[系统消息]"
        searchable = bool(raw)
    else:
        content = label_for(message_type, subtype)
        searchable = False

    return Message(
        source_db=source_db,
        source_local_id=int(local_id),
        msg_svr_id=str(msg_svr_id) if msg_svr_id else None,
        message_type=int(message_type),
        subtype=int(subtype),
        is_sender=1 if is_sender else 0,
        created_at=int(ts),
        content=content,
        searchable=searchable,
    )


def read_source_messages(source_dir: Path, talker: str) -> tuple[list[Message], dict]:
    paths = sorted(glob.glob(str(source_dir / "de_MSG*.db")))
    if not paths:
        raise SystemExit(f"No decrypted message databases found in {source_dir}")

    messages: list[Message] = []
    archives = 0
    for path in paths:
        # immutable=1 prevents SQLite's WAL sidecar from making read-only reads
        # dependent on files the WeChat process may currently be touching.
        uri = f"file:{os.path.abspath(path)}?mode=ro&immutable=1"
        con = sqlite3.connect(uri, uri=True)
        # Large GROUP BY/ORDER BY queries otherwise try to create temp files in
        # the Windows TEMP location, which is not always writable here.
        con.execute("PRAGMA temp_store = MEMORY")
        rows = con.execute(
            """
            SELECT localId, MsgSvrID, Type, SubType, IsSender, CreateTime, StrContent
            FROM MSG
            WHERE StrTalker = ?
            ORDER BY CreateTime ASC, localId ASC
            """,
            (talker,),
        ).fetchall()
        con.close()
        archives += 1
        for row in rows:
            msg = normalize_message(
                source_db=Path(path).name,
                local_id=row[0],
                msg_svr_id=row[1],
                message_type=row[2],
                subtype=row[3],
                is_sender=row[4],
                ts=row[5],
                raw_content=row[6],
            )
            if msg is not None:
                messages.append(msg)

    messages.sort(key=lambda m: (m.created_at, m.source_db, m.source_local_id))
    for index, msg in enumerate(messages, 1):
        msg.global_id = index
    return messages, {"archives": archives}


def chunk_text(msg: Message, owner_label: str, partner_label: str) -> str:
    sender = owner_label if msg.is_sender else partner_label
    return f"{sender}：{msg.content}"


def iter_sessions(messages: Iterable[Message]) -> Iterable[list[Message]]:
    session: list[Message] = []
    previous_ts: int | None = None
    for msg in messages:
        if previous_ts is not None and msg.created_at - previous_ts > SESSION_GAP_SECONDS:
            if session:
                yield session
            session = []
        session.append(msg)
        previous_ts = msg.created_at
    if session:
        yield session


def build_chunks(
    messages: Iterable[Message], owner_label: str, partner_label: str
) -> tuple[list[dict], int]:
    chunks: list[dict] = []
    session_count = 0

    for session in iter_sessions(messages):
        session_count += 1
        block: list[Message] = []
        lines: list[str] = []
        text_chars = 0

        def flush() -> None:
            nonlocal block, lines, text_chars
            if not block:
                return
            searchable = [m for m in block if m.searchable]
            if not searchable:
                block = []
                lines = []
                text_chars = 0
                return
            chunks.append(
                {
                    "chunk_key": f"{block[0].global_id}-{block[-1].global_id}",
                    "start_message_id": block[0].global_id,
                    "end_message_id": block[-1].global_id,
                    "start_timestamp": block[0].created_at,
                    "end_timestamp": block[-1].created_at,
                    "message_count": len(block),
                    "searchable_message_count": len(searchable),
                    "char_count": text_chars,
                    "text": "\n".join(lines),
                }
            )
            block = []
            lines = []
            text_chars = 0

        for msg in session:
            line = chunk_text(msg, owner_label, partner_label) if msg.searchable else ""
            would_overrun = bool(block) and (
                len(block) >= MAX_CHUNK_MESSAGES
                or (bool(lines) and text_chars + len(line) > MAX_CHUNK_CHARS)
            )
            if would_overrun:
                flush()
            block.append(msg)
            if msg.searchable:
                lines.append(line)
                text_chars += len(line)
        flush()

    return chunks, session_count


def write_database(
    output: Path,
    messages: list[Message],
    chunks: list[dict],
    *,
    talker: str,
    target_name: str,
    owner_label: str,
    partner_label: str,
    archives: int,
) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    tmp = output.with_suffix(output.suffix + ".tmp")
    if tmp.exists():
        tmp.unlink()

    con = sqlite3.connect(tmp)
    con.execute("PRAGMA temp_store = MEMORY")
    con.executescript(SCHEMA.read_text(encoding="utf-8"))

    rows = [
        (
            m.global_id,
            m.source_db,
            m.source_local_id,
            m.msg_svr_id,
            talker,
            "owner" if m.is_sender else "partner",
            m.is_sender,
            m.message_type,
            m.subtype,
            m.created_at,
            iso_local(m.created_at),
            m.content,
            1 if m.searchable else 0,
        )
        for m in messages
    ]
    con.executemany(
        """
        INSERT INTO chat_messages
        (id, source_db, source_local_id, msg_svr_id, talker, role, is_sender,
         message_type, subtype, created_at, created_iso, content, searchable)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rows,
    )
    con.executemany(
        """
        INSERT INTO chat_chunks
        (chunk_key, start_message_id, end_message_id, start_timestamp, end_timestamp,
         message_count, searchable_message_count, char_count, text)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                c["chunk_key"],
                c["start_message_id"],
                c["end_message_id"],
                c["start_timestamp"],
                c["end_timestamp"],
                c["message_count"],
                c["searchable_message_count"],
                c["char_count"],
                c["text"],
            )
            for c in chunks
        ],
    )
    con.execute(
        "INSERT INTO chat_chunks_fts(rowid, text) SELECT id, text FROM chat_chunks"
    )

    meta = {
        "schema": "chat-index-v1",
        "talker_wxid": talker,
        "target_name": target_name,
        "owner_label": owner_label,
        "partner_label": partner_label,
        "source_dir": str(ROOT / "wechat-report" / "data" / "decrypted" / "Multi"),
        "source_archives": str(archives),
        "imported_at": datetime.now(LOCAL_TZ).isoformat(timespec="seconds"),
        "message_count": str(len(messages)),
        "searchable_message_count": str(sum(1 for m in messages if m.searchable)),
        "chunk_count": str(len(chunks)),
        "first_timestamp": str(messages[0].created_at) if messages else "",
        "last_timestamp": str(messages[-1].created_at) if messages else "",
    }
    con.executemany(
        "INSERT INTO chat_meta(key, value) VALUES (?, ?)", list(meta.items())
    )
    con.commit()
    con.execute("VACUUM")
    con.close()
    os.replace(tmp, output)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, default=DEFAULT_SOURCE_DIR)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--talker", default=DEFAULT_TALKER)
    parser.add_argument("--target-name", default=DEFAULT_TARGET_NAME)
    parser.add_argument("--owner-label", default=DEFAULT_OWNER_LABEL)
    parser.add_argument("--partner-label", default=DEFAULT_PARTNER_LABEL)
    args = parser.parse_args(argv)

    messages, info = read_source_messages(args.source_dir, args.talker)
    if not messages:
        raise SystemExit(f"No messages found for talker {args.talker}")
    chunks, sessions = build_chunks(messages, args.owner_label, args.partner_label)
    if not chunks:
        raise SystemExit("No searchable text chunks were produced.")
    write_database(
        args.output,
        messages,
        chunks,
        talker=args.talker,
        target_name=args.target_name,
        owner_label=args.owner_label,
        partner_label=args.partner_label,
        archives=info["archives"],
    )

    first = iso_local(messages[0].created_at)
    last = iso_local(messages[-1].created_at)
    con = sqlite3.connect(f"file:{os.path.abspath(args.output)}?mode=ro", uri=True)
    meta = dict(con.execute("SELECT key, value FROM chat_meta").fetchall())
    con.close()
    print(f"output: {args.output}")
    print(f"messages: {len(messages)}  sessions: {sessions}  chunks: {len(chunks)}")
    print(f"range: {first} -> {last}")
    print(f"searchable messages: {meta.get('searchable_message_count')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
