from __future__ import annotations

import importlib.util
import sqlite3
import struct
import sys
import tempfile
import unittest
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parents[1]
ROOT_DIR = BASE_DIR.parent
SCHEMA = BASE_DIR / "chat_schema.sql"
TARGET = "wxid_test_target"


def load_import_module():
    path = BASE_DIR / "scripts" / "import_chat.py"
    spec = importlib.util.spec_from_file_location("import_chat", path)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class ChatImportTests(unittest.TestCase):
    def test_import_only_reads_requested_talker(self) -> None:
        module = load_import_module()
        with tempfile.TemporaryDirectory(prefix="chat-import-test-") as tmp:
            source = Path(tmp)
            con = sqlite3.connect(source / "de_MSG0.db")
            con.execute(
                """
                CREATE TABLE MSG (
                    localId INTEGER, MsgSvrID INTEGER, Type INTEGER, SubType INTEGER,
                    IsSender INTEGER, CreateTime INTEGER, StrTalker TEXT, StrContent TEXT
                )
                """
            )
            rows = [
                (1, 101, 1, 0, 1, 1760000000, TARGET, "第一条"),
                (2, 102, 47, 0, 0, 1760000010, TARGET, "<emoji />"),
                (3, 103, 1, 0, 0, 1760000020, TARGET, "第二条"),
                (4, 104, 1, 0, 1, 1760000030, "wxid_someone_else", "不该进库"),
            ]
            con.executemany("INSERT INTO MSG VALUES (?, ?, ?, ?, ?, ?, ?, ?)", rows)
            con.commit()
            con.close()

            messages, info = module.read_source_messages(source, TARGET)
            self.assertEqual(info["archives"], 1)
            self.assertEqual(len(messages), 3)
            self.assertTrue(all(m.content != "不该进库" for m in messages))
            self.assertEqual([m.content for m in messages], ["第一条", "[表情]", "第二条"])
            self.assertEqual(
                [(m.is_sender, m.searchable) for m in messages],
                [(1, True), (0, False), (0, True)],
            )

            chunks, sessions = module.build_chunks(messages, "读者甲", "读者乙")
            self.assertEqual(sessions, 1)
            self.assertEqual(len(chunks), 1)
            chunk = chunks[0]
            self.assertEqual(chunk["message_count"], 3)
            self.assertEqual(chunk["searchable_message_count"], 2)
            self.assertEqual(chunk["text"], "读者甲：第一条\n读者乙：第二条")


class ChatSearchTests(unittest.TestCase):
    def test_semantic_scores_use_embeddings_when_available(self) -> None:
        import sys

        sys.path.insert(0, str(BASE_DIR))
        from chat_search import open_chat_db, search_chat

        with tempfile.TemporaryDirectory(prefix="chat-search-test-") as tmp:
            path = Path(tmp) / "chat.db"
            con = sqlite3.connect(path)
            con.executescript(SCHEMA.read_text(encoding="utf-8"))
            con.execute(
                "INSERT INTO chat_meta(key, value) VALUES ('owner_label', '读者甲'), ('partner_label', '读者乙')"
            )
            ts = 1760000000
            for message_id in (1, 2, 3, 4):
                con.execute(
                    """
                    INSERT INTO chat_messages
                    (id, source_db, source_local_id, msg_svr_id, talker, role, is_sender,
                     message_type, subtype, created_at, created_iso, content, searchable)
                    VALUES (?, 'de_MSG0.db', ?, ?, ?, ?, ?, 1, 0, ?, '2025-10-09T16:53:20+08:00', ?, 1)
                    """,
                    (
                        message_id,
                        message_id,
                        f"svr{message_id}",
                        TARGET,
                        "owner" if message_id % 2 else "partner",
                        1 if message_id % 2 else 0,
                        ts,
                        "pizza" if message_id <= 2 else "ocean",
                    ),
                )
            vectors = {
                1: [1.0, 0.0, 0.0],
                2: [0.0, 1.0, 0.0],
            }
            for chunk_id, vector in vectors.items():
                con.execute(
                    """
                    INSERT INTO chat_chunks
                    (id, chunk_key, start_message_id, end_message_id, start_timestamp,
                     end_timestamp, message_count, searchable_message_count, char_count,
                     text, embedding, embedding_model, embedding_dim, embedding_updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, 2, 2, 20, ?, ?, 'test-model', 3, 'test')
                    """,
                    (
                        chunk_id,
                        f"chunk-{chunk_id}",
                        chunk_id * 2 - 1,
                        chunk_id * 2,
                        ts,
                        ts,
                        "pizza" if chunk_id == 1 else "ocean",
                        struct.pack("<3f", *vector),
                    ),
                )
            con.commit()
            con.close()

            db = open_chat_db(path)
            results = search_chat(
                db,
                "zzz",
                query_vector=[1.0, 0.0, 0.0],
                embedding_model="test-model",
                limit=2,
                min_similarity=0.1,
            )
            db.close()
            self.assertEqual(len(results), 1)
            self.assertEqual(results[0]["id"], 1)
            self.assertAlmostEqual(results[0]["semantic_score"], 1.0, places=3)
            self.assertEqual(results[0]["keyword_score"], 0.0)


if __name__ == "__main__":
    unittest.main()
