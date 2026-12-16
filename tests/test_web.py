from __future__ import annotations

import json
import sqlite3
import struct
import sys
import tempfile
import unittest
from unittest import mock
from datetime import datetime, timezone, timedelta
from pathlib import Path

from werkzeug.security import generate_password_hash


BASE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE_DIR))

from app import create_app, get_db, now_iso  # noqa: E402
from prototype_data import (  # noqa: E402
    _apply_tag_link_scores,
    _build_tag_graph,
    apply_activity_weights,
)


LOCAL_TZ = timezone(timedelta(hours=8))
TALKER = "wxid_test_target"


def make_chat_db(path: Path) -> None:
    schema = (BASE_DIR / "chat_schema.sql").read_text(encoding="utf-8")
    con = sqlite3.connect(path)
    con.executescript(schema)
    ts = 1760000000
    iso = datetime.fromtimestamp(ts, LOCAL_TZ).isoformat(timespec="seconds")
    con.executemany(
        "INSERT INTO chat_meta(key, value) VALUES (?, ?)",
        [
            ("schema", "chat-index-v1"),
            ("talker_wxid", TALKER),
            ("target_name", "测试对象"),
            ("owner_label", "读者甲"),
            ("partner_label", "读者乙"),
            ("message_count", "3"),
            ("searchable_message_count", "2"),
            ("chunk_count", "1"),
            ("first_timestamp", str(ts)),
            ("last_timestamp", str(ts)),
        ],
    )
    con.executemany(
        """
        INSERT INTO chat_messages
        (id, source_db, source_local_id, msg_svr_id, talker, role, is_sender,
         message_type, subtype, created_at, created_iso, content, searchable)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (1, "de_MSG0.db", 1, "svr1", TALKER, "owner", 1, 1, 0, ts, iso, "书店见", 1),
            (2, "de_MSG0.db", 2, "svr2", TALKER, "partner", 0, 1, 0, ts, iso, "好", 1),
            (3, "de_MSG0.db", 3, "svr3", TALKER, "owner", 1, 47, 0, ts, iso, "[表情]", 0),
        ],
    )
    con.execute(
        """
        INSERT INTO chat_chunks
        (id, chunk_key, start_message_id, end_message_id, start_timestamp, end_timestamp,
         message_count, searchable_message_count, char_count, text)
        VALUES (1, '1-3', 1, 3, ?, ?, 3, 2, ?, ?)
        """,
        (ts, ts, 10, "读者甲：书店见\n读者乙：好"),
    )
    con.execute(
        "INSERT INTO chat_chunks_fts(rowid, text) SELECT id, text FROM chat_chunks"
    )
    con.commit()
    con.close()


class AppSmokeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="memory-library-test-")
        self.data_dir = Path(self.tmp.name)
        self.chat_path = self.data_dir / "chat.db"
        make_chat_db(self.chat_path)
        self.app = create_app(
            {
                "TESTING": True,
                "SECRET_KEY": "test-secret",
                "DATA_DIR": str(self.data_dir),
                "DATABASE": str(self.data_dir / "memory.db"),
                "UPLOAD_DIR": str(self.data_dir / "uploads"),
                "CHAT_DATABASE": str(self.chat_path),
                "CSRF_ENABLED": False,
                "EMBEDDINGS_ENABLED": False,
                "SILICONFLOW_API_KEY": "",
                "SILICONFLOW_EMBEDDING_MODEL": "test-model",
            }
        )
        with self.app.app_context():
            db = get_db()
            db.execute(
                """
                INSERT INTO users(email, password_hash, display_name, role, created_at)
                VALUES (?, ?, ?, 'owner', ?)
                """,
                (
                    "owner@example.com",
                    generate_password_hash("password123"),
                    "读者甲",
                    now_iso(),
                ),
            )
            db.commit()
        self.client = self.app.test_client()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def login(self) -> None:
        response = self.client.post(
            "/login",
            data={"email": "owner@example.com", "password": "password123"},
        )
        self.assertEqual(response.status_code, 302)

    def test_anonymous_cannot_read_chat_or_prototype(self) -> None:
        self.assertEqual(self.client.get("/chats").status_code, 302)
        self.assertEqual(self.client.get("/api/chat/search?q=书店").status_code, 401)
        self.assertEqual(
            self.client.get("/proto/js/memory-library-data.js").status_code, 401
        )
        preview = self.client.get("/preview/")
        self.assertEqual(preview.status_code, 302)
        self.assertIn("/proto/", preview.headers["Location"])
        self.assertEqual(self.client.get("/proto/home.html").status_code, 302)
        # Styles and fonts are public so the login page can render.
        styles = self.client.get("/proto/css/base.css")
        self.assertEqual(styles.status_code, 200)
        styles.close()

    def test_login_then_prototype_shelf(self) -> None:
        self.login()
        root = self.client.get("/")
        self.assertEqual(root.status_code, 302)
        self.assertTrue(root.headers["Location"].endswith("/proto/home.html"))
        response = self.client.get("/proto/home.html")
        self.assertEqual(response.status_code, 200)
        self.assertIn("记忆图书馆", response.get_data(as_text=True))
        response.close()
        frame = self.client.get("/proto/float.html")
        self.assertEqual(frame.status_code, 200)
        frame.close()

    def test_prototype_data_reads_real_approved_memories(self) -> None:
        with self.app.app_context():
            db = get_db()
            cursor = db.execute(
                """
                INSERT INTO memories
                    (title, story, event_date, weight, status, source, created_by,
                     updated_by, created_at, updated_at)
                VALUES (?, ?, ?, 8, 'approved', 'chat', 1, 1, ?, ?)
                """,
                (
                    "真实记忆",
                    "这是从聊天里提取并入库的真实记忆。",
                    "2026-02-01",
                    now_iso(),
                    now_iso(),
                ),
            )
            memory_id = cursor.lastrowid
            db.execute("INSERT INTO tags(name) VALUES ('真实')")
            tag_id = db.execute("SELECT id FROM tags WHERE name = '真实'").fetchone()["id"]
            db.execute(
                "INSERT INTO memory_tags(memory_id, tag_id) VALUES (?, ?)",
                (memory_id, tag_id),
            )
            db.execute(
                """
                INSERT INTO memories
                    (title, story, event_date, weight, status, source, created_by,
                     updated_by, created_at, updated_at)
                VALUES (?, ?, ?, 5, 'draft', 'chat', 1, 1, ?, ?)
                """,
                ("草稿", "不应出现在原型里。", "2026-02-02", now_iso(), now_iso()),
            )
            db.commit()

        self.login()
        response = self.client.get("/proto/js/memory-library-data.js")
        self.assertEqual(response.status_code, 200)
        text = response.get_data(as_text=True)
        payload = json.loads(text.split("=", 1)[1].strip().rstrip(";"))
        self.assertTrue(payload["REAL"])
        self.assertEqual(len(payload["MEMORIES"]), 1)
        memory = next(iter(payload["MEMORIES"].values()))
        self.assertEqual(memory["title"], "真实记忆")
        self.assertEqual(memory["tags"], ["真实"])
        self.assertEqual(memory["date"], "2026.02.01")
        self.assertIn("聊天", memory["story"])
        self.assertIn("notes", memory)
        self.assertTrue(payload["DETAILS"])
        self.assertEqual(len(payload["SURFACING"]["heart"]["entries"]), 1)
        self.assertIn("TAG_GRAPH", payload)
        self.assertEqual(len(payload["TAG_GRAPH"]["nodes"]), 1)

        summary_response = self.client.get(
            "/proto/js/memory-library-data.js?detail=summary"
        )
        self.assertEqual(summary_response.status_code, 200)
        summary_payload = json.loads(
            summary_response.get_data(as_text=True).split("=", 1)[1].strip().rstrip(";")
        )
        summary_memory = next(iter(summary_payload["MEMORIES"].values()))
        self.assertEqual(summary_memory["title"], "真实记忆")
        self.assertFalse(summary_payload["DETAILS"])
        for key in ("story", "notes", "annotations", "history"):
            self.assertNotIn(key, summary_memory)

        index_response = self.client.get("/api/memory-search-index")
        self.assertEqual(index_response.status_code, 200)
        index_payload = index_response.get_json()
        self.assertIn("真实记忆", index_payload["items"][f"m{memory_id}"])
        self.assertIn("从聊天里提取", index_payload["items"][f"m{memory_id}"])

    def test_allowed_hosts_rejects_main_and_unknown_hosts(self) -> None:
        original = self.app.config.get("ALLOWED_HOSTS")
        self.app.config["ALLOWED_HOSTS"] = ["memlib.example"]
        try:
            allowed = self.client.get(
                "/login", base_url="https://memlib.example"
            )
            self.assertEqual(allowed.status_code, 200)
            blocked = self.client.get(
                "/login", base_url="https://vesperphosphor.example"
            )
            self.assertEqual(blocked.status_code, 404)
        finally:
            self.app.config["ALLOWED_HOSTS"] = original

    def test_tag_graph_and_heart_connection_weights(self) -> None:
        records = [
            {"id": 1, "key": "m1", "iso": "2026-01-01", "display_date": "2026.01.01",
             "title": "甲", "weight": 5, "tags": ["关心", "约定"]},
            {"id": 2, "key": "m2", "iso": "2026-01-02", "display_date": "2026.01.02",
             "title": "乙", "weight": 3, "tags": ["关心", "约定"]},
            {"id": 3, "key": "m3", "iso": "2026-01-03", "display_date": "2026.01.03",
             "title": "丙", "weight": 3, "tags": ["约定", "旅行"]},
            {"id": 4, "key": "m4", "iso": "2026-01-04", "display_date": "2026.01.04",
             "title": "丁", "weight": 5, "tags": ["旅行"]},
        ]
        graph = _build_tag_graph(records)
        nodes = {node["id"]: node for node in graph["nodes"]}
        edges = {
            frozenset((edge["source"], edge["target"])): edge["weight"]
            for edge in graph["edges"]
        }
        self.assertEqual(set(nodes), {"关心", "约定", "旅行"})
        self.assertEqual(nodes["关心"]["freq"], 2)
        self.assertEqual(nodes["约定"]["freq"], 3)
        self.assertEqual(nodes["约定"]["links"], 3)
        self.assertEqual(edges[frozenset(("关心", "约定"))], 2)
        self.assertEqual(edges[frozenset(("约定", "旅行"))], 1)

        _apply_tag_link_scores(records, graph)
        self.assertGreater(records[0]["pick_weight"], records[3]["pick_weight"])
        self.assertEqual(records[0]["connection"], 1.0)

    def test_activity_weights_grow_and_propagate_to_related_memories(self) -> None:
        records = [
            {"id": 1, "weight": 5, "view_count": 10, "search_count": 0,
             "feedback_score": 0, "tags": ["共享"]},
            {"id": 2, "weight": 5, "view_count": 0, "search_count": 0,
             "feedback_score": 0, "tags": ["共享"]},
            {"id": 3, "weight": 4, "view_count": 0, "search_count": 0,
             "feedback_score": 0, "tags": ["孤立"]},
        ]
        weights = apply_activity_weights(records)
        self.assertEqual(weights[1]["manual_weight"], 5.0)
        self.assertGreater(weights[1]["effective_weight"], 5.0)
        self.assertGreater(weights[2]["effective_weight"], 5.0)
        self.assertEqual(weights[3]["effective_weight"], 4.0)

    def test_view_search_and_chat_feedback_update_counters(self) -> None:
        with self.app.app_context():
            db = get_db()
            cursor = db.execute(
                """
                INSERT INTO memories
                    (title, story, event_date, weight, status, source, source_ref,
                     created_by, updated_by, created_at, updated_at)
                VALUES (?, ?, ?, 5, 'approved', 'chat', ?, 1, 1, ?, ?)
                """,
                (
                    "反馈测试",
                    "这条记忆关联了第一条聊天消息。",
                    "2026-02-01",
                    json.dumps({"source_message_ids": [1]}, ensure_ascii=False),
                    now_iso(),
                    now_iso(),
                ),
            )
            memory_id = cursor.lastrowid
            db.execute("INSERT OR IGNORE INTO tags(name) VALUES ('反馈')")
            tag_id = db.execute("SELECT id FROM tags WHERE name = '反馈'").fetchone()["id"]
            db.execute(
                "INSERT INTO memory_tags(memory_id, tag_id) VALUES (?, ?)",
                (memory_id, tag_id),
            )
            db.commit()
        self.login()
        detail = self.client.get(f"/memories/{memory_id}")
        self.assertEqual(detail.status_code, 200)
        self.client.get("/library?q=反馈测试")
        feedback = self.client.post(
            "/api/chat-feedback",
            data={"chunk_id": "1", "vote": "relevant", "query": "书店"},
        )
        self.assertEqual(feedback.status_code, 200)
        self.assertEqual(feedback.get_json()["linked"], 1)
        with self.app.app_context():
            row = get_db().execute(
                "SELECT view_count, search_count, feedback_score FROM memories WHERE id = ?",
                (memory_id,),
            ).fetchone()
        self.assertGreaterEqual(row["view_count"], 1)
        self.assertGreaterEqual(row["search_count"], 1)
        self.assertEqual(row["feedback_score"], 1)
        page = self.client.get("/chats?q=书店")
        self.assertIn("这段相关吗？", page.get_data(as_text=True))
        self.assertIn("data-chat-feedback", page.get_data(as_text=True))

    def test_login_page_uses_prototype_design_and_reports_errors(self) -> None:
        self.client.post("/logout")
        page = self.client.get("/login")
        self.assertEqual(page.status_code, 200)
        html = page.get_data(as_text=True)
        self.assertIn('data-backend="true"', html)
        self.assertIn("login-book", html)
        failed = self.client.post(
            "/login",
            data={"email": "owner@example.com", "password": "wrong-password"},
        )
        self.assertEqual(failed.status_code, 200)
        self.assertIn("邮箱或密码不正确", failed.get_data(as_text=True))

    def test_chat_search_returns_raw_messages(self) -> None:
        self.login()
        page = self.client.get("/chats?q=书店")
        self.assertEqual(page.status_code, 200)
        html = page.get_data(as_text=True)
        self.assertIn("聊天原文", html)
        self.assertIn("书店", html)
        self.assertIn("</mark>见", html)
        self.assertNotIn("测试对象", html)
        self.assertIn("与对方的全部对话", html)
        self.assertNotIn('class="chat-topbar"', html)
        self.assertNotIn('class="chat-footer"', html)
        self.assertIn('id="chatBack"', html)
        self.assertIn("data-home-url=", html)

        response = self.client.get("/api/chat/search?q=书店&limit=2")
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["ok"])
        self.assertEqual(len(payload["results"]), 1)
        messages = payload["results"][0]["messages"]
        self.assertEqual([message["content"] for message in messages], ["书店见", "好", "[表情]"])
        self.assertEqual(messages[0]["sender_label"], "读者甲")
        self.assertEqual(messages[1]["sender_label"], "读者乙")

    def test_memory_crud_and_library_search_still_work(self) -> None:
        self.login()
        response = self.client.post(
            "/memories/new",
            data={
                "title": "示例记忆",
                "story": "我们在书店门口躲雨。",
                "event_date": "2026-12-08",
                "weight": "8",
                "tags": "雨, 旧书店",
            },
        )
        self.assertEqual(response.status_code, 302)

        with self.app.app_context():
            db = get_db()
            memory = db.execute("SELECT * FROM memories").fetchone()
            self.assertIsNotNone(memory)
            memory_id = memory["id"]
            self.assertEqual(memory["title"], "示例记忆")
            tags = [
                row["name"]
                for row in db.execute(
                    """
                    SELECT t.name FROM tags t
                    JOIN memory_tags mt ON mt.tag_id = t.id
                    WHERE mt.memory_id = ? ORDER BY t.name
                    """,
                    (memory_id,),
                ).fetchall()
            ]
            self.assertEqual(tags, ["旧书店", "雨"])

        detail = self.client.get(f"/memories/{memory_id}")
        self.assertEqual(detail.status_code, 200)
        found = self.client.get("/library?q=旧书店")
        self.assertEqual(found.status_code, 200)
        self.assertIn("示例记忆", found.get_data(as_text=True))

        deleted = self.client.post(f"/memories/{memory_id}/delete")
        self.assertEqual(deleted.status_code, 302)
        with self.app.app_context():
            row = get_db().execute(
                "SELECT deleted_at FROM memories WHERE id = ?", (memory_id,)
            ).fetchone()
            self.assertIsNotNone(row["deleted_at"])

    def test_logout_clears_access_to_chat(self) -> None:
        self.login()
        self.assertEqual(self.client.get("/api/chat/search?q=书店").status_code, 200)
        self.assertEqual(self.client.post("/logout").status_code, 302)
        self.assertEqual(self.client.get("/api/chat/search?q=书店").status_code, 401)

    def test_hybrid_search_endpoint_uses_embedding_when_configured(self) -> None:
        con = sqlite3.connect(self.chat_path)
        con.execute(
            """
            UPDATE chat_chunks
            SET embedding = ?, embedding_model = 'test-model', embedding_dim = 3,
                embedding_updated_at = 'test'
            WHERE id = 1
            """,
            (struct.pack("<3f", 1.0, 0.0, 0.0),),
        )
        con.commit()
        con.close()
        self.app.config["EMBEDDINGS_ENABLED"] = True
        self.login()

        with mock.patch("app.embed_text", return_value=[1.0, 0.0, 0.0]):
            empty = self.client.get("/chats")
            self.assertEqual(empty.status_code, 200)
            empty_html = empty.get_data(as_text=True)
            self.assertIn("向量语义检索已开启", empty_html)
            self.assertNotIn("语义请求暂不可用", empty_html)
            page = self.client.get("/chats?q=zzz")
            self.assertEqual(page.status_code, 200)
            self.assertIn("语义 + 原文排序", page.get_data(as_text=True))
            response = self.client.get("/api/chat/search?q=zzz")
            payload = response.get_json()
        self.assertEqual(response.status_code, 200)
        self.assertTrue(payload["semantic_used"])
        self.assertTrue(payload["semantic_available"])
        self.assertEqual(len(payload["results"]), 1)
        self.assertAlmostEqual(payload["results"][0]["semantic_score"], 1.0, places=3)

    def test_text_responses_compress_and_memory_data_revalidates(self) -> None:
        self.login()
        shelf = self.client.get(
            "/proto/shelf.html", headers={"Accept-Encoding": "gzip"}
        )
        self.assertEqual(shelf.status_code, 200)
        self.assertEqual(shelf.headers.get("Content-Encoding"), "gzip")
        self.assertLess(len(shelf.data), 120000)
        shelf.close()

        first = self.client.get(
            "/proto/js/memory-library-data.js",
            headers={"Accept-Encoding": "gzip"},
        )
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.headers.get("Content-Encoding"), "gzip")
        etag = first.headers.get("ETag")
        self.assertTrue(etag)
        self.assertEqual(first.headers.get("Cache-Control"), "no-cache")
        first.close()

    def test_pwa_manifest_service_worker_and_metadata(self) -> None:
        manifest = self.client.get("/manifest.webmanifest")
        self.assertEqual(manifest.status_code, 200)
        manifest_data = json.loads(manifest.get_data(as_text=True))
        self.assertEqual(manifest_data["display"], "standalone")
        self.assertEqual(manifest_data["start_url"], "/")
        self.assertGreaterEqual(len(manifest_data["icons"]), 3)

        worker = self.client.get("/sw.js")
        self.assertEqual(worker.status_code, 200)
        self.assertEqual(worker.headers.get("Service-Worker-Allowed"), "/")
        self.assertIn('addEventListener("fetch"', worker.get_data(as_text=True))

        login_page = self.client.get("/login").get_data(as_text=True)
        self.assertIn('rel="manifest"', login_page)
        self.assertIn("apple-mobile-web-app-capable", login_page)
        self.assertIn("/proto/js/pwa.js", login_page)

        self.login()
        home_page = self.client.get("/proto/home.html").get_data(as_text=True)
        self.assertIn('rel="manifest"', home_page)
        self.assertIn("apple-mobile-web-app-capable", home_page)
        self.assertIn("/proto/js/pwa.js", home_page)

    def test_postcard_embedded_mode_and_reader_activity(self) -> None:
        self.login()
        embedded = self.client.get("/chats?embed=1")
        self.assertEqual(embedded.status_code, 200)
        html = embedded.get_data(as_text=True)
        self.assertIn("chat-page chat-page--embed", html)
        self.assertIn('id="chatBack"', html)
        self.assertNotIn('class="chat-nav"', html)
        self.assertNotIn('class="chat-topbar"', html)
        self.assertNotIn('class="chat-footer"', html)
        self.assertIn("chat-shelf-bg.jpg", html)
        self.assertIn("聊天原文", html)
        self.assertIn("向量语义检索未开启", html)
        self.assertNotIn("语义请求暂不可用", html)

        searched = self.client.get("/chats?q=书店")
        self.assertEqual(searched.status_code, 200)
        self.assertIn("语义 + 原文排序" if self.app.config.get("EMBEDDINGS_ENABLED") else "关键词匹配", searched.get_data(as_text=True))
        with self.app.app_context():
            actions = [
                row["action"]
                for row in get_db().execute(
                    "SELECT action FROM activity_log ORDER BY id"
                ).fetchall()
            ]
        self.assertIn("read_chat", actions)
        self.assertIn("search_chat", actions)

        admin = self.client.get("/admin")
        self.assertEqual(admin.status_code, 200)
        admin_html = admin.get_data(as_text=True)
        self.assertIn("阅览者记录", admin_html)
        self.assertIn("搜索了", admin_html)
        self.assertIn("阅读了", admin_html)

    def test_client_activity_and_memory_annotation_are_logged(self) -> None:
        self.login()
        with self.app.app_context():
            db = get_db()
            cursor = db.execute(
                """
                INSERT INTO memories
                    (title, story, event_date, weight, status, source, created_by,
                     updated_by, created_at, updated_at)
                VALUES (?, ?, ?, 5, 'approved', 'manual', 1, 1, ?, ?)
                """,
                (
                    "被读到的记忆",
                    "第一句话。第二句话。",
                    "2026-12-16",
                    now_iso(),
                    now_iso(),
                ),
            )
            memory_id = cursor.lastrowid
            db.commit()

        read = self.client.post(
            "/api/activity",
            data={"action": "read_memory", "target_id": str(memory_id)},
        )
        self.assertEqual(read.status_code, 200)
        annotated = self.client.post(
            f"/api/memories/{memory_id}/annotations",
            data={"sentence_index": "0", "note": "这一句要记住。"},
        )
        self.assertEqual(annotated.status_code, 200)
        searched = self.client.post(
            "/api/activity",
            data={"action": "search_memory", "detail": "旧书店"},
        )
        self.assertEqual(searched.status_code, 200)
        with self.app.app_context():
            rows = get_db().execute(
                """
                SELECT action, title, detail FROM activity_log
                ORDER BY id
                """
            ).fetchall()
        self.assertTrue(
            any(
                row["action"] == "read_memory" and row["title"] == "被读到的记忆"
                for row in rows
            )
        )
        self.assertTrue(
            any(
                row["action"] == "annotate_memory"
                and row["title"] == "被读到的记忆"
                and "这一句要记住" in row["detail"]
                for row in rows
            )
        )
        self.assertTrue(
            any(
                row["action"] == "search_memory" and row["detail"] == "旧书店"
                for row in rows
            )
        )

    def test_curator_log_merges_admin_and_settings(self) -> None:
        self.login()
        admin = self.client.get("/admin")
        self.assertEqual(admin.status_code, 200)
        html = admin.get_data(as_text=True)
        self.assertIn("馆长日志", html)
        self.assertEqual(html.count('class="postcard"'), 6)
        self.assertNotIn('class="curator-topbar"', html)
        self.assertNotIn('class="curator-hero"', html)
        self.assertNotIn('class="curator-foot"', html)
        self.assertIn("chat-shelf-bg.jpg", html)
        for label in ("邀请", "封存记录", "阅览者记录", "站点", "称呼", "更新"):
            self.assertIn(f'aria-label="{label}"', html)

        settings_get = self.client.get("/settings")
        self.assertEqual(settings_get.status_code, 302)
        self.assertTrue(settings_get.headers["Location"].endswith("/admin#site"))
        sealed_get = self.client.get("/sealed")
        self.assertEqual(sealed_get.status_code, 302)
        self.assertTrue(sealed_get.headers["Location"].endswith("/admin#sealed"))

        site = self.client.post(
            "/settings",
            data={
                "section": "site",
                "site_title": "新馆名",
                "site_subtitle": "新副题",
                "story_since": "2026-01-01",
            },
        )
        self.assertEqual(site.status_code, 302)
        self.assertTrue(site.headers["Location"].endswith("/admin#site"))
        names = self.client.post(
            "/settings",
            data={"section": "names", "display_name_1": "新称呼"},
        )
        self.assertEqual(names.status_code, 302)
        self.assertTrue(names.headers["Location"].endswith("/admin#names"))
        with self.app.app_context():
            db = get_db()
            self.assertEqual(
                db.execute(
                    "SELECT value FROM settings WHERE key = 'site_title'"
                ).fetchone()["value"],
                "新馆名",
            )
            self.assertEqual(
                db.execute(
                    "SELECT display_name FROM users WHERE id = 1"
                ).fetchone()["display_name"],
                "新称呼",
            )

    def test_owner_shelf_has_rightmost_admin_manual(self) -> None:
        with self.app.app_context():
            from prototype_data import build_shelf_books

            db = get_db()
            owner_books = build_shelf_books(db, include_admin=True)
            partner_books = build_shelf_books(db)
            db.execute(
                """
                INSERT INTO users(email, password_hash, display_name, role, created_at)
                VALUES (?, ?, ?, 'partner', ?)
                """,
                (
                    "partner@example.com",
                    generate_password_hash("password123"),
                    "搭档",
                    now_iso(),
                ),
            )
            db.commit()

        self.assertEqual(owner_books[-1]["target"], "admin")
        self.assertEqual(owner_books[-1]["t"], "馆长日志")
        self.assertEqual(owner_books[-2]["target"], "personal")
        self.assertNotIn("admin", [book.get("target") for book in partner_books])

        self.login()
        owner_js = self.client.get("/proto/js/shelf-books.js").get_data(as_text=True)
        self.assertIn("馆长日志", owner_js)

        self.client.post("/logout")
        partner_login = self.client.post(
            "/login",
            data={"email": "partner@example.com", "password": "password123"},
        )
        self.assertEqual(partner_login.status_code, 302)
        partner_js = self.client.get("/proto/js/shelf-books.js").get_data(as_text=True)
        self.assertNotIn("馆长日志", partner_js)


if __name__ == "__main__":
    unittest.main()
