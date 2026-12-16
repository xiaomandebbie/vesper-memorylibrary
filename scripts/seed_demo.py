#!/usr/bin/env python3
"""Create a small, entirely synthetic demo library.

The script is intentionally destructive for the local demo databases.  Run it
only against a checkout whose ``data/`` directory contains demo data or is
empty.  It creates:

* ``data/memory.db`` with two demo readers, a handful of example memories,
  tags, one annotation, one revision and one countdown event.
* ``data/chat.db`` with a short synthetic conversation and a searchable chunk.
* ``data/chat_stats.json`` for the visualization view.

Demo accounts (change them after first login):
    owner@example.com   / demo-password
    partner@example.com / demo-password
"""
from __future__ import annotations

import json
import os
import sys
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE_DIR))

from werkzeug.security import generate_password_hash  # noqa: E402
from chat_stats import build_chat_stats  # noqa: E402
DATA_DIR = BASE_DIR / "data"
MEMORY_DB = DATA_DIR / "memory.db"
CHAT_DB = DATA_DIR / "chat.db"
STATS_FILE = DATA_DIR / "chat_stats.json"
LOCAL_TZ = timezone(timedelta(hours=8))
DEMO_PASSWORD = os.getenv("DEMO_PASSWORD", "demo-password")


def iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")


def build_demo() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    for path in (MEMORY_DB, CHAT_DB, STATS_FILE, Path(str(CHAT_DB) + "-wal"), Path(str(CHAT_DB) + "-shm")):
        if path.exists():
            path.unlink()

    memory_con = sqlite3.connect(MEMORY_DB)
    memory_con.executescript((BASE_DIR / "schema.sql").read_text(encoding="utf-8"))
    now = iso(datetime.now(LOCAL_TZ))
    password_hash = generate_password_hash(DEMO_PASSWORD)
    reader_a = "读者甲"
    reader_b = "读者乙"

    memory_con.executemany(
        """
        INSERT INTO users(email, password_hash, display_name, role, created_at, color, font)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        [
            ("owner@example.com", password_hash, reader_a, "owner", now, "#cf8b52", "yflqt"),
            ("partner@example.com", password_hash, reader_b, "partner", now, "#83966c", "qiji"),
        ],
    )

    memory_con.executemany(
        "INSERT INTO settings(key, value, updated_by, updated_at) VALUES (?, ?, 1, ?)",
        [
            ("site_title", "记忆图书馆", now),
            ("site_subtitle", "私人阅读室", now),
            ("story_since", "2026-01-01", now),
        ],
    )

    memories = [
        (
            "周末早市",
            "周六早上，两个人去逛了早市，买了热豆浆和水果，又沿着河边慢慢走回家。",
            "2026-01-03",
            7,
            ["日常", "早市", "散步"],
            False,
            "{}",
        ),
        (
            "整理书桌",
            "下午把书桌重新整理了一遍，翻出了几张旧票根，决定把它们夹进书里。",
            "2026-01-10",
            6,
            ["日常", "整理", "票根"],
            False,
            "{}",
        ),
        (
            "雨天热饮",
            "下雨的晚上去了便利店，买了两杯热饮，在门口等雨小了一点才回家。",
            "2026-02-14",
            8,
            ["雨天", "便利店", "热饮"],
            True,
            json.dumps(
                {
                    "source_message_ids": [5, 6, 7],
                    "source_excerpt": "下雨了，去便利店买两杯热饮吧",
                    "title_en": "A Hot Drink on a Rainy Evening",
                    "short_title": "雨天热饮",
                    "short_title_en": "Rainy Drink",
                },
                ensure_ascii=False,
            ),
        ),
        (
            "一起做晚饭",
            "两个人一起做了一顿简单的晚饭，一个人煮汤，一个人切菜，吃完把厨房收拾干净。",
            "2026-03-08",
            7,
            ["晚饭", "厨房", "日常"],
            False,
            "{}",
        ),
        (
            "公园长椅",
            "傍晚在公园坐了很久，看树叶被风吹动，直到天色慢慢变暗。",
            "2026-04-05",
            5,
            ["公园", "傍晚", "散步"],
            False,
            "{}",
        ),
        (
            "写一张明信片",
            "找出一张空白明信片，写了几句话，准备在下次见面时交给对方。",
            "2026-05-20",
            6,
            ["明信片", "写下来", "见面"],
            False,
            "{}",
        ),
    ]

    for title, story, event_date, weight, tags, has_chat_source, ref in memories:
        memory_con.execute(
            """
            INSERT INTO memories(title, story, event_date, weight, status, source,
                                 source_ref, created_by, updated_by, created_at, updated_at)
            VALUES (?, ?, ?, ?, 'approved', ?, ?, 1, 1, ?, ?)
            """,
            (
                title,
                story,
                event_date,
                weight,
                "chat" if has_chat_source else "manual",
                ref,
                now,
                now,
            ),
        )
        memory_id = memory_con.execute("SELECT last_insert_rowid()").fetchone()[0]
        for tag in tags:
            memory_con.execute("INSERT OR IGNORE INTO tags(name) VALUES (?)", (tag,))
            tag_id = memory_con.execute(
                "SELECT id FROM tags WHERE name = ?", (tag,)
            ).fetchone()[0]
            memory_con.execute(
                "INSERT OR IGNORE INTO memory_tags(memory_id, tag_id) VALUES (?, ?)",
                (memory_id, tag_id),
            )

    sentence = "周六早上，两个人去逛了早市，买了热豆浆和水果，又沿着河边慢慢走回家。"
    memory_con.execute(
        """
        INSERT INTO memory_annotations(
            memory_id, user_id, sentence_index, sentence_text, note, created_at, updated_at)
        VALUES (1, 2, 0, ?, ?, ?, ?)
        """,
        (sentence, "这里是一句演示批注。", now, now),
    )
    memory_con.execute(
        """
        INSERT INTO memory_revisions(memory_id, editor_id, edited_at, summary)
        VALUES (1, 1, ?, ?)
        """,
        (now, "示例修订：调整了故事里的一个词。"),
    )
    memory_con.execute(
        """
        INSERT INTO countdown_events(name, event_date, repeat, created_by, created_at)
        VALUES (?, ?, 1, 1, ?)
        """,
        ("示例纪念日", "2026-12-31", now),
    )
    memory_con.commit()
    memory_con.close()

    chat_con = sqlite3.connect(CHAT_DB)
    chat_con.executescript((BASE_DIR / "chat_schema.sql").read_text(encoding="utf-8"))
    start = datetime(2026, 1, 3, 9, 0, tzinfo=LOCAL_TZ)
    chat_start = int(start.timestamp())
    chat_lines = [
        (1, "owner", 1, 1, 0, "周六早上去逛早市吧"),
        (2, "partner", 0, 1, 0, "好，顺便买热豆浆"),
        (3, "owner", 1, 1, 0, "再沿着河边走一圈"),
        (4, "partner", 0, 1, 0, "记得带伞，天气预报说会下雨"),
        (5, "owner", 1, 1, 0, "下雨了，去便利店买两杯热饮吧"),
        (6, "partner", 0, 1, 0, "好，等雨小一点再回家"),
        (7, "owner", 1, 1, 0, "今天走了好多路"),
        (8, "partner", 0, 1, 0, "回去把湿衣服换下来"),
        (9, "owner", 1, 1, 0, "周末一起整理书桌"),
        (10, "partner", 0, 1, 0, "好，我想找一找旧票根"),
        (11, "owner", 1, 1, 0, "找到就夹进书里"),
        (12, "partner", 0, 1, 0, "晚上一起做晚饭"),
        (13, "owner", 1, 1, 0, "我做汤，你切菜"),
        (14, "partner", 0, 47, 0, "示例表情"),
    ]
    messages = []
    for idx, role, is_sender, msg_type, subtype, content in chat_lines:
        ts = chat_start + (idx - 1) * 300
        messages.append(
            (
                idx,
                "demo",
                idx,
                f"demo-{idx}",
                "demo_contact",
                role,
                is_sender,
                msg_type,
                subtype,
                ts,
                iso(datetime.fromtimestamp(ts, LOCAL_TZ)),
                content,
                1 if msg_type == 1 else 0,
            )
        )
    chat_con.executemany(
        """
        INSERT INTO chat_messages(
            id, source_db, source_local_id, msg_svr_id, talker, role, is_sender,
            message_type, subtype, created_at, created_iso, content, searchable)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        messages,
    )
    chunk_text = "\n".join(
        f"{reader_a if role == 'owner' else reader_b}：{content}"
        for _, role, _, _, _, content in chat_lines[:7]
    )
    chunk_two_text = "\n".join(
        f"{reader_a if role == 'owner' else reader_b}：{content}"
        for _, role, _, _, _, content in chat_lines[7:13]
    )
    chat_con.execute(
        """
        INSERT INTO chat_chunks(
            chunk_key, start_message_id, end_message_id, start_timestamp,
            end_timestamp, message_count, searchable_message_count, char_count, text)
        VALUES (?, 1, 7, ?, ?, 7, 7, ?, ?)
        """,
        ("demo-1", chat_start, chat_start + 6 * 300, len(chunk_text), chunk_text),
    )
    chat_con.execute(
        """
        INSERT INTO chat_chunks(
            chunk_key, start_message_id, end_message_id, start_timestamp,
            end_timestamp, message_count, searchable_message_count, char_count, text)
        VALUES (?, 8, 13, ?, ?, 6, 6, ?, ?)
        """,
        (
            "demo-2",
            chat_start + 7 * 300,
            chat_start + 12 * 300,
            len(chunk_two_text),
            chunk_two_text,
        ),
    )
    chat_con.execute(
        "INSERT INTO chat_chunks_fts(rowid, text) SELECT id, text FROM chat_chunks"
    )
    chat_con.executemany(
        "INSERT INTO chat_meta(key, value) VALUES (?, ?)",
        [
            ("schema", "chat-index-v1"),
            ("talker_wxid", "demo_contact"),
            ("target_name", "对方"),
            ("owner_label", reader_a),
            ("partner_label", reader_b),
            ("message_count", str(len(messages))),
            ("searchable_message_count", str(sum(1 for m in messages if m[-1] == 1))),
            ("chunk_count", "2"),
            ("first_timestamp", str(chat_start)),
            ("last_timestamp", str(chat_start + (len(messages) - 1) * 300)),
            ("imported_at", now),
        ],
    )
    chat_con.commit()
    chat_con.close()

    STATS_FILE.write_text(
        json.dumps(build_chat_stats(CHAT_DB), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print("Demo library created.")
    print("  owner@example.com / demo-password")
    print("  partner@example.com / demo-password")
    print(f"  {MEMORY_DB}")
    print(f"  {CHAT_DB}")


if __name__ == "__main__":
    build_demo()
