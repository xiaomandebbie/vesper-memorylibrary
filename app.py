from __future__ import annotations

import io
import gzip
import hashlib
import json
import math
import os
import random
import re
import secrets
import sqlite3
import uuid
from datetime import date, datetime, timedelta, timezone
from functools import wraps
from pathlib import Path
from urllib import error as urlerror
from urllib import request as urlrequest

from flask import (
    Flask,
    abort,
    current_app,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    send_from_directory,
    session,
    url_for,
)
from markupsafe import Markup, escape
from PIL import Image
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash, generate_password_hash

from chat_search import (
    find_focus_for_memory,
    get_chat_focus,
    get_chat_info,
    open_chat_db,
    query_terms,
    resident_semantic_index_info,
    search_chat,
    warm_chat_semantic_index,
)
from prototype_data import (
    build_annotations,
    build_countdown_events,
    build_memory_search_index,
    build_profiles,
    build_prototype_payload,
    build_shelf_books,
    effective_activity_weights,
    memory_history,
    split_story_sentences,
)


BASE_DIR = Path(__file__).resolve().parent
SCHEMA_FILE = BASE_DIR / "schema.sql"
PROTOTYPE_DIR = BASE_DIR / "prototype"
ALLOWED_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp"}
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
LOCAL_TZ = timezone(timedelta(hours=8))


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


def today_str() -> str:
    return datetime.now(LOCAL_TZ).date().isoformat()


def get_or_create_secret(data_dir: Path) -> str:
    secret_file = data_dir / ".secret_key"
    if secret_file.exists():
        return secret_file.read_text(encoding="utf-8").strip()
    secret = secrets.token_hex(32)
    secret_file.write_text(secret, encoding="utf-8")
    try:
        secret_file.chmod(0o600)
    except OSError:
        pass
    return secret


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        db = sqlite3.connect(current_app.config["DATABASE"], timeout=15)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        g.db = db
    return g.db


def close_db(_error: Exception | None = None) -> None:
    db = g.pop("db", None)
    if db is not None:
        db.close()


def get_chat_db() -> sqlite3.Connection | None:
    """Open the private raw-chat index read-only, only when it exists."""
    if "chat_db" not in g:
        path = current_app.config.get("CHAT_DATABASE")
        if not path or not Path(path).exists():
            g.chat_db = None
        else:
            g.chat_db = open_chat_db(path)
    return g.chat_db


def close_chat_db(_error: Exception | None = None) -> None:
    db = g.pop("chat_db", None)
    if db is not None:
        db.close()


def init_db() -> None:
    db = get_db()
    db.executescript(SCHEMA_FILE.read_text(encoding="utf-8"))
    user_columns = {row["name"] for row in db.execute("PRAGMA table_info(users)")}
    for column in ("avatar", "color", "font"):
        if column not in user_columns:
            try:
                db.execute(
                    f"ALTER TABLE users ADD COLUMN {column} TEXT NOT NULL DEFAULT ''"
                )
            except sqlite3.OperationalError as error:
                if "duplicate column name" not in str(error).lower():
                    raise
    memory_columns = {row["name"] for row in db.execute("PRAGMA table_info(memories)")}
    for column, ddl in (
        ("view_count", "INTEGER NOT NULL DEFAULT 0"),
        ("search_count", "INTEGER NOT NULL DEFAULT 0"),
        ("feedback_score", "INTEGER NOT NULL DEFAULT 0"),
    ):
        if column not in memory_columns:
            try:
                db.execute(f"ALTER TABLE memories ADD COLUMN {column} {ddl}")
            except sqlite3.OperationalError as error:
                if "duplicate column name" not in str(error).lower():
                    raise
    db.execute("PRAGMA journal_mode = WAL")
    db.commit()


def user_count() -> int:
    return get_db().execute("SELECT COUNT(*) AS n FROM users").fetchone()["n"]


def get_setting(key: str, default: str | None = None) -> str | None:
    row = get_db().execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


ACTIVITY_VERBS = {
    "read_memory": "阅读了",
    "search_memory": "搜索了",
    "read_chat": "阅读了",
    "search_chat": "搜索了",
    "edit_memory": "编辑了",
    "create_memory": "新增了",
    "delete_memory": "删除了",
    "annotate_memory": "批注了",
    "update_profile": "修改了",
    "update_countdown": "修改了",
    "create_countdown": "新增了",
    "update_settings": "修改了",
    "seal_memory": "封存了",
    "unseal_memory": "解封了",
    "restore_memory": "恢复了",
    "invite_reader": "邀请了",
    "trigger_wechat_update": "触发了",
    "feedback_chat": "反馈了",
}
CLIENT_ACTIVITY_ACTIONS = {"read_memory", "search_memory"}


def log_activity(
    action: str,
    *,
    target_type: str = "",
    target_id: object = "",
    title: str = "",
    detail: str = "",
) -> None:
    """Record one reader action without ever breaking the action itself."""
    user = getattr(g, "user", None)
    if not user:
        return
    try:
        get_db().execute(
            """
            INSERT INTO activity_log
                (user_id, action, target_type, target_id, title, detail, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                int(user["id"]),
                action[:64],
                str(target_type or "")[:32],
                str(target_id or "")[:80],
                str(title or "").strip()[:240],
                str(detail or "").strip()[:1200],
                now_iso(),
            ),
        )
        get_db().commit()
    except Exception:
        current_app.logger.exception("could not write activity log")


def is_email(value: str) -> bool:
    return bool(EMAIL_RE.match(value))


def password_problem(password: str) -> str | None:
    if len(password) < 8:
        return "密码至少需要 8 位。"
    if len(password) > 200:
        return "密码太长了。"
    return None


def normalize_tags(value: str | None) -> list[str]:
    if not value:
        return []
    parts = re.split(r"[,，、]+", value)
    seen: set[str] = set()
    tags: list[str] = []
    for part in parts:
        name = part.strip().lower()
        if name and name not in seen:
            seen.add(name)
            tags.append(name)
    return tags[:30]


def parse_event_date(value: str | None) -> tuple[str | None, str | None]:
    value = (value or "").strip()
    if not value:
        return None, None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None, "日期格式不对，请用 2026-01-01 这样的格式。"
    return parsed.isoformat(), None


def memory_to_dict(db: sqlite3.Connection, row: sqlite3.Row) -> dict:
    memory = dict(row)
    memory["tags"] = [
        r["name"]
        for r in db.execute(
            """
            SELECT t.name
            FROM tags t
            JOIN memory_tags mt ON mt.tag_id = t.id
            WHERE mt.memory_id = ?
            ORDER BY t.name
            """,
            (memory["id"],),
        )
    ]
    memory["images"] = [
        dict(r)
        for r in db.execute(
            "SELECT * FROM images WHERE memory_id = ? ORDER BY id", (memory["id"],)
        )
    ]
    names = db.execute(
        "SELECT id, display_name FROM users WHERE id IN (?, ?)",
        (memory.get("created_by"), memory.get("updated_by")),
    ).fetchall()
    name_by_id = {row["id"]: row["display_name"] for row in names}
    memory["created_by_name"] = name_by_id.get(memory.get("created_by"), "")
    memory["updated_by_name"] = name_by_id.get(memory.get("updated_by"), "")
    memory["cover"] = memory["images"][0] if memory["images"] else None
    memory["tags_short"] = memory["tags"][:4]
    memory["created_at_display"] = short_time_str(memory.get("created_at"))
    memory["updated_at_display"] = short_time_str(memory.get("updated_at"))
    memory["deleted_at_display"] = short_time_str(memory.get("deleted_at"))
    return memory


def short_time_str(value: str | None) -> str:
    return str(value)[:16].replace("T", " ") if value else ""


def get_memory(db: sqlite3.Connection, memory_id: int, include_deleted: bool = False) -> dict | None:
    sql = "SELECT * FROM memories WHERE id = ?"
    if not include_deleted:
        sql += " AND deleted_at IS NULL"
    row = db.execute(sql, (memory_id,)).fetchone()
    return memory_to_dict(db, row) if row else None


def all_memories(db: sqlite3.Connection, include_deleted: bool = False) -> list[dict]:
    sql = "SELECT * FROM memories"
    if not include_deleted:
        sql += " WHERE deleted_at IS NULL"
    sql += " ORDER BY updated_at DESC"
    return [memory_to_dict(db, r) for r in db.execute(sql).fetchall()]


def sealed_memory_records(db: sqlite3.Connection) -> list[dict]:
    rows = db.execute(
        """
        SELECT m.*, s.sealed_at, s.sealed_by, u.display_name AS sealed_by_name
        FROM sealed_memories s
        JOIN memories m ON m.id = s.memory_id
        LEFT JOIN users u ON u.id = s.sealed_by
        WHERE m.deleted_at IS NOT NULL
        ORDER BY s.sealed_at DESC
        """
    ).fetchall()
    memories = []
    for row in rows:
        memory = memory_to_dict(db, row)
        ref = parse_source_ref(row["source_ref"])
        memory["short_title"] = str(ref.get("short_title") or "").strip()
        memory["sealed_at_display"] = str(row["sealed_at"] or "")[:16].replace("T", " ")
        memory["sealed_by_name"] = row["sealed_by_name"] or "管理员"
        memory["sealed_at"] = row["sealed_at"]
        memories.append(memory)
    return memories


def set_tags(db: sqlite3.Connection, memory_id: int, tags: list[str]) -> None:
    db.execute("DELETE FROM memory_tags WHERE memory_id = ?", (memory_id,))
    for name in tags:
        db.execute("INSERT OR IGNORE INTO tags (name) VALUES (?)", (name,))
        tag_id = db.execute("SELECT id FROM tags WHERE name = ?", (name,)).fetchone()["id"]
        db.execute(
            "INSERT OR IGNORE INTO memory_tags (memory_id, tag_id) VALUES (?, ?)",
            (memory_id, tag_id),
        )


def parse_source_ref(value: str | None) -> dict:
    if not value:
        return {}
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def record_revision(db: sqlite3.Connection, memory_id: int, editor_id: int) -> None:
    db.execute(
        """
        INSERT INTO memory_revisions(memory_id, editor_id, edited_at)
        VALUES (?, ?, ?)
        """,
        (memory_id, editor_id, now_iso()),
    )


def cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if not na or not nb:
        return 0.0
    return dot / (na * nb)


def embed_text(text: str) -> list[float] | None:
    api_key = current_app.config.get("SILICONFLOW_API_KEY")
    if not api_key:
        return None
    base_url = current_app.config["SILICONFLOW_BASE_URL"].rstrip("/")
    payload = {
        "model": current_app.config["SILICONFLOW_EMBEDDING_MODEL"],
        "input": text[:8000],
    }
    req = urlrequest.Request(
        base_url + "/embeddings",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": "Bearer " + api_key,
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urlrequest.urlopen(req, timeout=30) as response:
            data = json.loads(response.read().decode("utf-8"))
        vector = data["data"][0]["embedding"]
        if not isinstance(vector, list) or not vector:
            return None
        return [float(x) for x in vector]
    except (urlerror.URLError, urlerror.HTTPError, TimeoutError, KeyError, ValueError, json.JSONDecodeError) as exc:
        current_app.logger.warning("SiliconFlow embedding failed: %s", exc)
        return None


def update_memory_embedding(db: sqlite3.Connection, memory_id: int) -> bool:
    if not current_app.config.get("EMBEDDINGS_ENABLED"):
        return False
    row = db.execute(
        "SELECT title, story FROM memories WHERE id = ?", (memory_id,)
    ).fetchone()
    if not row:
        return False
    tags = [
        r["name"]
        for r in db.execute(
            """
            SELECT t.name FROM tags t
            JOIN memory_tags mt ON mt.tag_id = t.id
            WHERE mt.memory_id = ?
            """,
            (memory_id,),
        )
    ]
    text = row["title"] + "\n" + row["story"] + "\n" + " ".join(tags)
    vector = embed_text(text)
    if vector is None:
        db.execute(
            "UPDATE memories SET embedding = NULL, embedding_model = NULL, embedding_updated_at = NULL WHERE id = ?",
            (memory_id,),
        )
        db.commit()
        return False
    db.execute(
        """
        UPDATE memories
        SET embedding = ?, embedding_model = ?, embedding_updated_at = ?
        WHERE id = ?
        """,
        (
            json.dumps(vector),
            current_app.config["SILICONFLOW_EMBEDDING_MODEL"],
            now_iso(),
            memory_id,
        ),
    )
    db.commit()
    return True


def semantic_scores(db: sqlite3.Connection, query: str) -> dict[int, float]:
    if not current_app.config.get("EMBEDDINGS_ENABLED"):
        return {}
    query_vector = embed_text(query)
    if query_vector is None:
        return {}
    scores: dict[int, float] = {}
    rows = db.execute(
        "SELECT id, embedding FROM memories WHERE deleted_at IS NULL AND embedding IS NOT NULL"
    ).fetchall()
    for row in rows:
        try:
            vector = json.loads(row["embedding"])
            scores[row["id"]] = cosine_similarity(query_vector, vector)
        except (TypeError, ValueError, json.JSONDecodeError):
            continue
    return scores


def save_memory_images(
    db: sqlite3.Connection, memory_id: int, files: list, uploaded_by: int
) -> int:
    count = 0
    upload_dir = Path(current_app.config["UPLOAD_DIR"])
    for file in files:
        if not file or not file.filename:
            continue
        ext = Path(file.filename).suffix.lower()
        if ext not in ALLOWED_IMAGE_EXTENSIONS:
            flash("只能上传 JPG、PNG、WEBP、GIF 或 BMP 图片。", "error")
            continue
        data = file.read()
        if not data:
            continue
        try:
            with Image.open(io.BytesIO(data)) as image:
                image.verify()
        except Exception:
            flash("其中一个文件不是有效的图片，已跳过。", "error")
            continue
        filename = uuid.uuid4().hex + ext
        (upload_dir / filename).write_bytes(data)
        db.execute(
            """
            INSERT INTO images (memory_id, filename, original_name, uploaded_by, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (memory_id, filename, file.filename, uploaded_by, now_iso()),
        )
        count += 1
    db.commit()
    return count


def remove_memory_image(db: sqlite3.Connection, image_id: int, memory_id: int) -> None:
    row = db.execute(
        "SELECT filename FROM images WHERE id = ? AND memory_id = ?",
        (image_id, memory_id),
    ).fetchone()
    if not row:
        return
    db.execute("DELETE FROM images WHERE id = ?", (image_id,))
    db.commit()
    try:
        (Path(current_app.config["UPLOAD_DIR"]) / row["filename"]).unlink(missing_ok=True)
    except OSError:
        pass


def get_daily_picks(db: sqlite3.Connection, pick_date: str) -> list[dict]:
    existing = db.execute(
        """
        SELECT dp.slot, dp.reason, m.*
        FROM daily_picks dp
        JOIN memories m ON m.id = dp.memory_id
        WHERE dp.pick_date = ? AND m.deleted_at IS NULL
        ORDER BY dp.slot
        """,
        (pick_date,),
    ).fetchall()
    if existing:
        return [
            {"slot": r["slot"], "reason": r["reason"], "memory": memory_to_dict(db, r)}
            for r in existing
        ]

    candidates = [
        dict(r)
        for r in db.execute(
            """
            SELECT id, event_date, weight, last_surfaced_at
            FROM memories
            WHERE deleted_at IS NULL AND status = 'approved'
            ORDER BY weight DESC, id ASC
            """
        ).fetchall()
    ]
    if not candidates:
        return []
    activity_weights = effective_activity_weights(db)
    for item in candidates:
        info = activity_weights.get(int(item["id"]))
        item["effective_weight"] = (
            info["effective_weight"] if info else float(item["weight"] or 0)
        )
    candidates.sort(key=lambda item: (-item["effective_weight"], item["id"]))

    today = date.fromisoformat(pick_date)
    today_md = pick_date[5:]
    now = now_iso()
    selected: list[tuple[dict, str]] = []
    chosen_ids: set[int] = set()

    # Anniversary memories first (at most two).
    anniversaries = [
        item
        for item in candidates
        if item["event_date"]
        and item["event_date"][5:] == today_md
        and item["event_date"][:4] < pick_date[:4]
    ]
    for item in anniversaries[:2]:
        selected.append((item, "on_this_day"))
        chosen_ids.add(item["id"])

    # Fill remaining slots with weighted random picks, preferring less recently shown memories.
    rng = random.Random(pick_date)
    while len(selected) < 3:
        pool = [item for item in candidates if item["id"] not in chosen_ids]
        if not pool:
            break
        weights: list[float] = []
        for item in pool:
            weight = max(float(item["effective_weight"]), 0.5)
            last = item["last_surfaced_at"]
            if last:
                try:
                    if (today - date.fromisoformat(last[:10])).days < 14:
                        weight *= 0.2
                except ValueError:
                    pass
            weights.append(weight)
        choice = rng.choices(pool, weights=weights, k=1)[0]
        selected.append((choice, "weighted"))
        chosen_ids.add(choice["id"])

    for slot, (item, reason) in enumerate(selected):
        db.execute(
            """
            INSERT OR IGNORE INTO daily_picks (pick_date, slot, memory_id, reason, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (pick_date, slot, item["id"], reason, now),
        )
        db.execute(
            """
            UPDATE memories
            SET last_surfaced_at = ?, surfaced_count = surfaced_count + 1
            WHERE id = ?
            """,
            (now, item["id"]),
        )
    db.commit()

    rows = db.execute(
        """
        SELECT dp.slot, dp.reason, m.*
        FROM daily_picks dp
        JOIN memories m ON m.id = dp.memory_id
        WHERE dp.pick_date = ? AND m.deleted_at IS NULL
        ORDER BY dp.slot
        """,
        (pick_date,),
    ).fetchall()
    return [
        {"slot": r["slot"], "reason": r["reason"], "memory": memory_to_dict(db, r)}
        for r in rows
    ]


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not g.get("user"):
            if user_count() == 0:
                return redirect(url_for("main.setup"))
            return redirect(url_for("main.login", next=request.script_root + request.full_path))
        return view(*args, **kwargs)

    return wrapped


def owner_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not g.get("user"):
            return redirect(url_for("main.login"))
        if g.user["role"] != "owner":
            abort(403)
        return view(*args, **kwargs)

    return wrapped


def api_login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not g.get("user"):
            return jsonify({"ok": False, "error": "login_required"}), 401
        return view(*args, **kwargs)

    return wrapped


def format_integer(value) -> str:
    try:
        return f"{int(value):,}"
    except (TypeError, ValueError):
        return "0"


def highlight_chat_text(value: str, query: str) -> Markup:
    """Escape chat text and mark literal query terms for the HTML result page."""
    text = str(value or "")
    terms = query_terms(query)
    if not terms:
        return escape(text)
    pattern = re.compile(
        "|".join(re.escape(term) for term in sorted(terms, key=len, reverse=True)),
        re.IGNORECASE,
    )
    parts: list = []
    last = 0
    for match in pattern.finditer(text):
        parts.append(escape(text[last : match.start()]))
        parts.append(Markup("<mark>"))
        parts.append(escape(match.group(0)))
        parts.append(Markup("</mark>"))
        last = match.end()
    parts.append(escape(text[last:]))
    return Markup("").join(parts)


def chat_runtime_info(db: sqlite3.Connection) -> dict:
    info = get_chat_info(db)
    model = current_app.config.get("SILICONFLOW_EMBEDDING_MODEL") or ""
    try:
        indexed = db.execute(
            """
            SELECT COUNT(*) AS n FROM chat_chunks
            WHERE embedding IS NOT NULL AND embedding_model = ?
            """,
            (model,),
        ).fetchone()["n"]
    except sqlite3.Error:
        indexed = 0
    info["embedding_model"] = model
    info["model_embedded_chunk_count"] = int(indexed)
    # Never expose the real contact name from chat metadata in the web UI
    # or API. The transcript itself stays private and unchanged.
    info["target_name"] = "对方"
    info["semantic_available"] = bool(
        current_app.config.get("EMBEDDINGS_ENABLED") and indexed
    )
    return info


def search_chat_with_context(
    db: sqlite3.Connection, query: str, limit: int = 6
) -> tuple[dict, list[dict], bool]:
    info = chat_runtime_info(db)
    query_vector = None
    if query and info.get("semantic_available"):
        query_vector = embed_text(query)
    results = search_chat(
        db,
        query,
        query_vector=query_vector,
        embedding_model=info.get("embedding_model"),
        limit=limit,
    )
    semantic_used = bool(query_vector)
    return info, results, semantic_used


def before_request() -> None:
    uid = session.get("user_id")
    g.user = None
    if uid:
        row = get_db().execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
        if row:
            g.user = dict(row)
        else:
            session.clear()

    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    g.csrf_token = session["csrf_token"]

    if (
        request.method in {"POST", "PUT", "PATCH", "DELETE"}
        and current_app.config.get("CSRF_ENABLED", True)
    ):
        token = request.form.get("csrf_token", "")
        if not token or not secrets.compare_digest(token, g.csrf_token):
            abort(400)


def after_request(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    # The visual prototype uses same-origin iframes for memory books.
    if (
        request.path.startswith("/proto")
        or request.path.startswith("/preview")
        or request.path.startswith("/chats")
    ):
        response.headers["X-Frame-Options"] = "SAMEORIGIN"
    else:
        response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    if request.path.startswith("/chats") or request.path.startswith("/api/chat"):
        response.headers["Cache-Control"] = "no-store"
    elif request.path == "/proto/js/memory-library-data.js":
        if not response.headers.get("Cache-Control"):
            response.headers["Cache-Control"] = "no-cache"
    elif request.path == "/proto/js/shelf-books.js":
        response.headers["Cache-Control"] = "no-store"
    elif (
        request.path.startswith("/proto/assets/")
        or request.path.startswith("/proto/css/")
        or request.path.startswith("/proto/js/")
    ):
        response.headers["Cache-Control"] = "public, max-age=604800"
    elif request.path.startswith("/proto") or request.path.startswith("/preview"):
        if "no-store" not in response.headers.get("Cache-Control", ""):
            response.headers["Cache-Control"] = "no-cache"

    # The production link is a plain WSGI server (no reverse-proxy gzip).
    # Compress textual responses here so HTML/JS/CSS reach the phone smaller.
    compressible = {
        "text/html",
        "text/css",
        "text/plain",
        "text/xml",
        "text/javascript",
        "application/javascript",
        "application/json",
        "application/xml",
        "image/svg+xml",
    }
    accepts_gzip = "gzip" in request.headers.get("Accept-Encoding", "").lower()
    if (
        accepts_gzip
        and request.method != "HEAD"
        and response.status_code == 200
        and response.mimetype in compressible
        and "Content-Encoding" not in response.headers
        and "Content-Range" not in response.headers
    ):
        response.direct_passthrough = False
        body = response.get_data()
        if len(body) >= 1024:
            compressed = gzip.compress(body, compresslevel=6)
            if len(compressed) < len(body):
                response.set_data(compressed)
                response.headers["Content-Encoding"] = "gzip"
                response.headers["Content-Length"] = str(len(compressed))
                response.headers.pop("ETag", None)
                response.headers.pop("Accept-Ranges", None)
                vary = [
                    part.strip()
                    for part in response.headers.get("Vary", "").split(",")
                    if part.strip()
                ]
                if "Accept-Encoding" not in vary:
                    vary.append("Accept-Encoding")
                response.headers["Vary"] = ", ".join(vary)
    return response


def inject_globals():
    story_days = None
    story_since = get_setting(
        "story_since", current_app.config.get("STORY_SINCE") or ""
    )
    if story_since:
        try:
            story_days = (
                datetime.now(LOCAL_TZ).date() - date.fromisoformat(story_since)
            ).days + 1
        except ValueError:
            story_days = None
    return {
        "current_user": g.get("user"),
        "csrf_token": lambda: g.get("csrf_token", ""),
        "app_title": get_setting(
            "site_title", current_app.config.get("APP_TITLE", "记忆图书馆")
        ),
        "app_subtitle": get_setting(
            "site_subtitle",
            current_app.config.get("APP_SUBTITLE", "私人阅读室"),
        ),
        "story_since": story_since,
        "story_days": story_days,
        "today": today_str(),
    }


def short_time_filter(value: str | None) -> str:
    return short_time_str(value)


def initial_filter(value: str | None) -> str:
    return (value or "?")[:1]


def cn_date_filter(value: str | None) -> str:
    if not value:
        return "未填写日期"
    try:
        parsed = date.fromisoformat(str(value)[:10])
    except ValueError:
        return str(value)
    return f"{parsed.year} 年 {parsed.month} 月 {parsed.day} 日"


def create_app(test_config: dict | None = None) -> Flask:
    load_env_file(BASE_DIR / ".env")
    app = Flask(__name__)
    default_data_dir = Path(os.getenv("DATA_DIR") or (BASE_DIR / "data"))
    app.config.from_mapping(
        SECRET_KEY=os.getenv("SECRET_KEY") or "",
        DATA_DIR=str(default_data_dir),
        DATABASE=os.getenv("DATABASE") or str(default_data_dir / "memory.db"),
        UPLOAD_DIR=os.getenv("UPLOAD_DIR") or str(default_data_dir / "uploads"),
        CHAT_DATABASE=os.getenv("CHAT_DATABASE") or str(default_data_dir / "chat.db"),
        MAX_CONTENT_LENGTH=64 * 1024 * 1024,
        CSRF_ENABLED=True,
        EMBEDDINGS_ENABLED=bool(os.getenv("SILICONFLOW_API_KEY")),
        APP_TITLE=os.getenv("APP_TITLE") or "记忆图书馆",
        APP_SUBTITLE=os.getenv("APP_SUBTITLE") or "私人阅读室",
        STORY_SINCE=os.getenv("STORY_SINCE") or "2026-01-01",
        SETUP_CODE=os.getenv("SETUP_CODE") or "",
        SILICONFLOW_API_KEY=os.getenv("SILICONFLOW_API_KEY") or "",
        SILICONFLOW_BASE_URL=os.getenv("SILICONFLOW_BASE_URL") or "https://api.siliconflow.cn/v1",
        SILICONFLOW_EMBEDDING_MODEL=os.getenv("SILICONFLOW_EMBEDDING_MODEL") or "BAAI/bge-m3",
        CHAT_TARGET_NAME=os.getenv("CHAT_TARGET_NAME") or "",
        SESSION_COOKIE_NAME=os.getenv("SESSION_COOKIE_NAME") or "memory_library_session",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.getenv("SESSION_COOKIE_SECURE", "0") == "1",
        ALLOWED_HOSTS=[
            host.strip().lower()
            for host in (os.getenv("ALLOWED_HOSTS") or "").split(",")
            if host.strip()
        ],
        PERMANENT_SESSION_LIFETIME=timedelta(days=30),
    )
    if test_config:
        app.config.update(test_config)

    Path(app.config["DATA_DIR"]).mkdir(parents=True, exist_ok=True)
    Path(app.config["UPLOAD_DIR"]).mkdir(parents=True, exist_ok=True)
    if not app.config.get("SECRET_KEY"):
        app.config["SECRET_KEY"] = get_or_create_secret(Path(app.config["DATA_DIR"]))

    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)

    @app.before_request
    def enforce_allowed_host():
        allowed_hosts = app.config.get("ALLOWED_HOSTS") or []
        if not allowed_hosts:
            return None
        host = (request.host or "").split(":", 1)[0].strip().lower()
        if host not in allowed_hosts:
            return "Not Found", 404
        return None

    app.register_blueprint(bp)
    app.teardown_appcontext(close_db)
    app.teardown_appcontext(close_chat_db)
    app.before_request(before_request)
    app.after_request(after_request)
    app.context_processor(inject_globals)
    app.jinja_env.filters["cn_date"] = cn_date_filter
    app.jinja_env.filters["short_time"] = short_time_filter
    app.jinja_env.filters["initial"] = initial_filter
    app.jinja_env.filters["thousands"] = format_integer
    app.jinja_env.filters["chat_highlight"] = highlight_chat_text

    @app.errorhandler(400)
    def handle_400(_error):
        return render_template("error.html", title="请求无效", message="请刷新页面再试一次。"), 400

    @app.errorhandler(403)
    def handle_403(_error):
        return render_template("error.html", title="没有权限", message="这个页面只有记忆库的主人可以打开。"), 403

    @app.errorhandler(404)
    def handle_404(_error):
        return render_template("error.html", title="没有找到", message="这条记忆或这个页面不存在。"), 404

    with app.app_context():
        init_db()
        try:
            chat_conn = get_chat_db()
            if chat_conn is not None:
                warm_chat_semantic_index(
                    chat_conn,
                    app.config.get("SILICONFLOW_EMBEDDING_MODEL"),
                )
        except Exception:
            app.logger.exception("could not warm the resident chat embeddings")
    return app


from flask import Blueprint  # noqa: E402

bp = Blueprint("main", __name__)


@bp.route("/")
@login_required
def home():
    return redirect(url_for("main.prototype_asset", filename="home.html"))


@bp.route("/manifest.webmanifest")
def pwa_manifest():
    response = send_from_directory(
        str(PROTOTYPE_DIR),
        "manifest.webmanifest",
        mimetype="application/manifest+json",
    )
    response.headers["Cache-Control"] = "no-cache"
    return response


@bp.route("/sw.js")
def pwa_service_worker():
    response = send_from_directory(
        str(PROTOTYPE_DIR),
        "sw.js",
        mimetype="application/javascript",
    )
    response.headers["Cache-Control"] = "no-cache"
    response.headers["Service-Worker-Allowed"] = "/"
    return response


@bp.route("/favicon.ico")
def favicon():
    response = send_from_directory(
        str(PROTOTYPE_DIR),
        "assets/icons/favicon.ico",
        mimetype="image/x-icon",
    )
    response.headers["Cache-Control"] = "public, max-age=604800"
    return response


@bp.route("/classic")
@login_required
def classic_home():
    """The original card-style home, kept as a fallback for daily picks."""
    db = get_db()
    picks = get_daily_picks(db, today_str())
    recent_rows = db.execute(
        """
        SELECT * FROM memories
        WHERE deleted_at IS NULL
        ORDER BY updated_at DESC
        LIMIT 6
        """
    ).fetchall()
    recent = [memory_to_dict(db, row) for row in recent_rows]
    total = db.execute("SELECT COUNT(*) AS n FROM memories WHERE deleted_at IS NULL").fetchone()["n"]
    return render_template("home.html", picks=picks, recent=recent, total=total)


@bp.route("/setup", methods=["GET", "POST"])
def setup():
    if g.get("user"):
        return redirect(url_for("main.home"))
    if user_count() > 0:
        return redirect(url_for("main.login"))

    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        display_name = (request.form.get("display_name") or "").strip()
        password = request.form.get("password") or ""
        code = request.form.get("setup_code") or ""
        errors: list[str] = []
        if current_app.config.get("SETUP_CODE") and code != current_app.config["SETUP_CODE"]:
            errors.append("初始化码不正确。")
        if not is_email(email):
            errors.append("请输入有效的邮箱。")
        if not display_name or len(display_name) > 50:
            errors.append("请输入称呼（最多 50 个字）。")
        problem = password_problem(password)
        if problem:
            errors.append(problem)
        if errors:
            for message in errors:
                flash(message, "error")
        else:
            db = get_db()
            cursor = db.execute(
                """
                INSERT INTO users (email, password_hash, display_name, role, created_at)
                VALUES (?, ?, ?, 'owner', ?)
                """,
                (email, generate_password_hash(password), display_name, now_iso()),
            )
            db.commit()
            session.clear()
            session["user_id"] = cursor.lastrowid
            session["csrf_token"] = secrets.token_urlsafe(32)
            session.permanent = True
            flash("记忆库创建好了。", "success")
            return redirect(url_for("main.home"))
    return render_template(
        "setup.html", setup_code_required=bool(current_app.config.get("SETUP_CODE"))
    )


@bp.route("/login", methods=["GET", "POST"])
def login():
    if g.get("user"):
        return redirect(url_for("main.home"))
    if user_count() == 0:
        return redirect(url_for("main.setup"))

    next_url = request.form.get("next") or request.args.get("next") or ""
    if next_url and (not next_url.startswith("/") or next_url.startswith("//")):
        next_url = ""

    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""
        user = get_db().execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        if user and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["csrf_token"] = secrets.token_urlsafe(32)
            session.permanent = True
            get_db().execute(
                "UPDATE users SET last_login_at = ? WHERE id = ?", (now_iso(), user["id"])
            )
            get_db().commit()
            if next_url:
                return redirect(next_url)
            return redirect(url_for("main.home"))
        return render_template(
            "reader_login.html",
            next_url=next_url,
            login_error="邮箱或密码不正确。",
        )
    return render_template(
        "reader_login.html", next_url=next_url, login_error=""
    )


@bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("main.login"))


@bp.route("/invite/<token>", methods=["GET", "POST"])
def invite(token: str):
    if g.get("user"):
        return redirect(url_for("main.home"))
    db = get_db()
    invitation = db.execute("SELECT * FROM invites WHERE token = ?", (token,)).fetchone()
    if not invitation or invitation["accepted_at"]:
        return render_template("error.html", title="邀请无效", message="这个邀请已经用过或不存在。"), 404
    if invitation["expires_at"] and invitation["expires_at"] < now_iso():
        return render_template("error.html", title="邀请过期", message="这个邀请已经失效了。"), 404

    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        display_name = (request.form.get("display_name") or "").strip()
        password = request.form.get("password") or ""
        errors: list[str] = []
        if not is_email(email):
            errors.append("请输入有效的邮箱。")
        if not display_name or len(display_name) > 50:
            errors.append("请输入称呼（最多 50 个字）。")
        problem = password_problem(password)
        if problem:
            errors.append(problem)
        if db.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone():
            errors.append("这个邮箱已经注册过了。")
        if errors:
            for message in errors:
                flash(message, "error")
        else:
            cursor = db.execute(
                """
                INSERT INTO users (email, password_hash, display_name, role, created_at)
                VALUES (?, ?, ?, 'partner', ?)
                """,
                (email, generate_password_hash(password), display_name, now_iso()),
            )
            db.execute(
                "UPDATE invites SET accepted_at = ?, accepted_by = ? WHERE id = ?",
                (now_iso(), cursor.lastrowid, invitation["id"]),
            )
            db.commit()
            session.clear()
            session["user_id"] = cursor.lastrowid
            session["csrf_token"] = secrets.token_urlsafe(32)
            session.permanent = True
            flash("你已加入这个记忆库。", "success")
            return redirect(url_for("main.home"))
    return render_template("invite.html", invitation=invitation)


@bp.route("/library")
@login_required
def library():
    db = get_db()
    query = (request.args.get("q") or "").strip()[:200]
    selected_tag = (request.args.get("tag") or "").strip().lower()
    sort = request.args.get("sort") or "updated"
    memories = all_memories(db)
    activity_weights = effective_activity_weights(db)
    for memory in memories:
        info = activity_weights.get(int(memory["id"]))
        if info:
            memory["effective_weight"] = info["effective_weight"]
            memory["weight_boost"] = info["boost"]
        else:
            memory["effective_weight"] = float(memory["weight"] or 0)
            memory["weight_boost"] = 0.0
    tag_counts: dict[str, int] = {}
    for memory in memories:
        for tag in memory["tags"]:
            tag_counts[tag] = tag_counts.get(tag, 0) + 1
    all_tags = sorted(tag_counts.items(), key=lambda item: (-item[1], item[0]))

    filtered = memories
    if selected_tag:
        filtered = [memory for memory in filtered if selected_tag in memory["tags"]]

    semantic: dict[int, float] = {}
    terms: list[str] = []
    if query:
        terms = [term for term in query.lower().split() if term]
        semantic = semantic_scores(db, query)
        scored: list[tuple[float, dict]] = []
        for memory in filtered:
            haystack = (
                memory["title"]
                + "\n"
                + memory["story"]
                + "\n"
                + " ".join(memory["tags"])
            ).lower()
            keyword_hit = bool(terms) and all(term in haystack for term in terms)
            similarity = semantic.get(memory["id"], 0.0)
            if not keyword_hit and similarity < 0.32:
                continue
            score = (0.55 if keyword_hit else 0.0) + max(similarity, 0.0) * 0.55
            score += memory["effective_weight"] * 0.02
            scored.append((score, memory))
        scored.sort(key=lambda item: (item[0], item[1]["updated_at"]), reverse=True)
        results = [memory for _score, memory in scored]
    else:
        if sort == "date":
            results = sorted(
                filtered,
                key=lambda memory: (
                    memory["event_date"] is not None,
                    memory["event_date"] or "",
                    memory["updated_at"],
                ),
                reverse=True,
            )
        elif sort == "weight":
            results = sorted(
                filtered,
                key=lambda memory: memory["effective_weight"],
                reverse=True,
            )
        else:
            results = filtered

    if query:
        for memory in results[:24]:
            if memory.get("status") == "approved":
                db.execute(
                    "UPDATE memories SET search_count = search_count + 1 WHERE id = ?",
                    (memory["id"],),
                )
        db.commit()
        log_activity(
            "search_memory",
            target_type="library",
            title="记忆库",
            detail=query,
        )

    return render_template(
        "library.html",
        memories=results[:200],
        total_results=len(results),
        all_tags=all_tags,
        selected_tag=selected_tag,
        q=query,
        sort=sort,
        embeddings_enabled=current_app.config.get("EMBEDDINGS_ENABLED"),
    )


@bp.route("/chats")
@login_required
def chats():
    query = (request.args.get("q") or "").strip()[:200]
    embedded = request.args.get("embed") == "1"
    db = get_chat_db()
    if db is None:
        return render_template(
            "chats.html",
            q=query,
            info=None,
            results=[],
            semantic_used=False,
            focus=None,
            embedded=embedded,
        )
    focus = None
    memory_id = request.args.get("memory") or ""
    if memory_id:
        try:
            memory_row = get_db().execute(
                "SELECT source_ref FROM memories WHERE id = ? AND deleted_at IS NULL",
                (int(memory_id),),
            ).fetchone()
        except ValueError:
            memory_row = None
        if memory_row:
            source = parse_source_ref(memory_row["source_ref"])
            message_ids = source.get("source_message_ids") or []
            excerpt = str(source.get("source_excerpt") or "").strip()
            if not query and excerpt:
                query = excerpt[:200]
            focus_message_id = find_focus_for_memory(db, message_ids, excerpt)
            if focus_message_id is not None:
                focus = get_chat_focus(db, focus_message_id, radius=10)
    if focus is None:
        raw_focus = (request.args.get("focus") or "").strip()
        if raw_focus.isdigit():
            focus = get_chat_focus(db, int(raw_focus), radius=10)
    if focus is not None:
        info, results, semantic_used = chat_runtime_info(db), [], False
    else:
        info, results, semantic_used = search_chat_with_context(db, query, limit=6)
    if query and results:
        memory_db = get_db()
        linked_ids: set[int] = set()
        for result in results:
            try:
                linked_ids.update(
                    _linked_memory_ids_for_chunk(memory_db, db, int(result["id"]))
                )
            except (KeyError, TypeError, ValueError):
                continue
        if linked_ids:
            memory_db.executemany(
                "UPDATE memories SET search_count = search_count + 1 WHERE id = ?",
                [(memory_id_item,) for memory_id_item in sorted(linked_ids)],
            )
            memory_db.commit()
    if focus is not None:
        log_activity(
            "read_chat",
            target_type="chat",
            title="聊天原文",
            detail="定位到原句",
        )
    elif query:
        log_activity(
            "search_chat",
            target_type="chat",
            title="聊天原文",
            detail=query,
        )
    else:
        log_activity("read_chat", target_type="chat", title="聊天原文")
    return render_template(
        "chats.html",
        q=query,
        info=info,
        results=results,
        semantic_used=semantic_used,
        focus=focus,
        embedded=embedded,
    )


def _read_memory_form() -> tuple[dict, list[str]]:
    title = (request.form.get("title") or "").strip()
    story = (request.form.get("story") or "").strip()
    date_value, date_error = parse_event_date(request.form.get("event_date"))
    weight_raw = request.form.get("weight") or "5"
    errors: list[str] = []
    if not title:
        errors.append("标题不能为空。")
    if len(title) > 200:
        errors.append("标题太长了，控制在 200 个字内。")
    if not story:
        errors.append("故事内容不能为空。")
    if date_error:
        errors.append(date_error)
    try:
        weight = int(weight_raw)
    except ValueError:
        weight = 5
    weight = max(1, min(10, weight))
    tags = normalize_tags(request.form.get("tags"))
    payload = {
        "title": title,
        "story": story,
        "event_date": date_value,
        "weight": weight,
        "tags_text": ", ".join(tags),
        "tags": tags,
    }
    return payload, errors


@bp.route("/memories/new", methods=["GET", "POST"])
@login_required
def memory_new():
    db = get_db()
    if request.method == "POST":
        payload, errors = _read_memory_form()
        if errors:
            for message in errors:
                flash(message, "error")
            return render_template("memory_form.html", memory=None, form=payload)
        cursor = db.execute(
            """
            INSERT INTO memories
                (title, story, event_date, weight, source, created_by, updated_by, created_at, updated_at)
            VALUES (?, ?, ?, ?, 'manual', ?, ?, ?, ?)
            """,
            (
                payload["title"],
                payload["story"],
                payload["event_date"],
                payload["weight"],
                g.user["id"],
                g.user["id"],
                now_iso(),
                now_iso(),
            ),
        )
        memory_id = cursor.lastrowid
        db.commit()
        set_tags(db, memory_id, payload["tags"])
        db.commit()
        save_memory_images(db, memory_id, request.files.getlist("images"), g.user["id"])
        if current_app.config.get("EMBEDDINGS_ENABLED"):
            if not update_memory_embedding(db, memory_id):
                flash("记忆已保存，但向量检索暂时没有更新成功。", "info")
        log_activity(
            "create_memory",
            target_type="memory",
            target_id=memory_id,
            title=payload["title"],
        )
        flash("记忆保存好了。", "success")
        return redirect(url_for("main.memory_detail", memory_id=memory_id))
    return render_template(
        "memory_form.html",
        memory=None,
        form={"event_date": today_str(), "weight": 5, "tags_text": ""},
    )


@bp.route("/memories/<int:memory_id>")
@login_required
def memory_detail(memory_id: int):
    db = get_db()
    memory = get_memory(db, memory_id)
    if not memory:
        abort(404)
    db.execute(
        "UPDATE memories SET view_count = view_count + 1 WHERE id = ?",
        (memory_id,),
    )
    db.commit()
    weights = effective_activity_weights(db)
    info = weights.get(int(memory_id), {})
    memory["effective_weight"] = info.get("effective_weight", float(memory["weight"]))
    memory["weight_boost"] = info.get("boost", 0.0)
    memory["view_count"] = info.get("view_count", memory.get("view_count", 0) + 1)
    memory["search_count"] = info.get("search_count", memory.get("search_count", 0))
    memory["feedback_score"] = info.get("feedback_score", memory.get("feedback_score", 0))
    log_activity(
        "read_memory",
        target_type="memory",
        target_id=memory_id,
        title=memory["title"],
    )
    return render_template("memory_detail.html", memory=memory)


@bp.route("/memories/<int:memory_id>/edit", methods=["GET", "POST"])
@login_required
def memory_edit(memory_id: int):
    db = get_db()
    memory = get_memory(db, memory_id, include_deleted=True)
    if not memory or memory["deleted_at"]:
        abort(404)
    if request.method == "POST":
        payload, errors = _read_memory_form()
        if errors:
            for message in errors:
                flash(message, "error")
            return render_template("memory_form.html", memory=memory, form=payload)
        db.execute(
            """
            UPDATE memories
            SET title = ?, story = ?, event_date = ?, weight = ?, updated_by = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                payload["title"],
                payload["story"],
                payload["event_date"],
                payload["weight"],
                g.user["id"],
                now_iso(),
                memory_id,
            ),
        )
        db.commit()
        set_tags(db, memory_id, payload["tags"])
        db.commit()
        record_revision(db, memory_id, g.user["id"])
        db.commit()
        for image_id in request.form.getlist("remove_image"):
            try:
                remove_memory_image(db, int(image_id), memory_id)
            except ValueError:
                pass
        save_memory_images(db, memory_id, request.files.getlist("images"), g.user["id"])
        if current_app.config.get("EMBEDDINGS_ENABLED"):
            if not update_memory_embedding(db, memory_id):
                flash("记忆已保存，但向量检索暂时没有更新成功。", "info")
        log_activity(
            "edit_memory",
            target_type="memory",
            target_id=memory_id,
            title=payload["title"],
        )
        flash("修改保存好了。", "success")
        return redirect(url_for("main.memory_detail", memory_id=memory_id))
    form = {
        "title": memory["title"],
        "story": memory["story"],
        "event_date": memory["event_date"] or "",
        "weight": memory["weight"],
        "tags_text": ", ".join(memory["tags"]),
    }
    return render_template("memory_form.html", memory=memory, form=form)


@bp.route("/memories/<int:memory_id>/delete", methods=["POST"])
@login_required
def memory_delete(memory_id: int):
    db = get_db()
    memory = db.execute(
        "SELECT id, title FROM memories WHERE id = ? AND deleted_at IS NULL",
        (memory_id,),
    ).fetchone()
    if not memory:
        abort(404)
    db.execute(
        "UPDATE memories SET deleted_at = ?, updated_by = ?, updated_at = ? WHERE id = ?",
        (now_iso(), g.user["id"], now_iso(), memory_id),
    )
    db.commit()
    log_activity(
        "delete_memory",
        target_type="memory",
        target_id=memory_id,
        title=memory["title"],
    )
    flash("这条记忆已移到回收站，主人可以在管理页恢复。", "success")
    return redirect(url_for("main.library"))


@bp.route("/api/memories/<int:memory_id>", methods=["POST"])
@login_required
def api_memory_update(memory_id: int):
    """Update one memory from the reader edit sheet and keep an edit log."""
    db = get_db()
    row = db.execute(
        "SELECT * FROM memories WHERE id = ? AND deleted_at IS NULL", (memory_id,)
    ).fetchone()
    if not row:
        return jsonify({"ok": False, "errors": ["这条记忆不存在，或已经封存。"]}), 404

    payload, errors = _read_memory_form()
    short_title = (request.form.get("short_title") or "").strip()
    short_title_en = (request.form.get("short_title_en") or "").strip()
    if not short_title:
        errors.append("封面标题不能为空。")
    if len(short_title) > 8:
        errors.append("封面标题最多 8 个字。")
    if len(short_title_en) > 36:
        errors.append("英文封面标题最多 36 个字符。")
    if errors:
        return jsonify({"ok": False, "errors": errors}), 400

    ref = parse_source_ref(row["source_ref"])
    old_short = str(ref.get("short_title") or "").strip()
    old_short_en = str(ref.get("short_title_en") or "").strip()
    old_tags = [
        item["name"]
        for item in db.execute(
            """
            SELECT t.name FROM tags t
            JOIN memory_tags mt ON mt.tag_id = t.id
            WHERE mt.memory_id = ? ORDER BY t.name
            """,
            (memory_id,),
        ).fetchall()
    ]
    changed = (
        payload["title"] != row["title"]
        or payload["story"] != row["story"]
        or payload["event_date"] != row["event_date"]
        or payload["weight"] != row["weight"]
        or sorted(payload["tags"]) != sorted(old_tags)
        or short_title != old_short
        or short_title_en != old_short_en
    )
    if changed:
        db.execute(
            """
            UPDATE memories
            SET title = ?, story = ?, event_date = ?, weight = ?,
                updated_by = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                payload["title"],
                payload["story"],
                payload["event_date"],
                payload["weight"],
                g.user["id"],
                now_iso(),
                memory_id,
            ),
        )
        set_tags(db, memory_id, payload["tags"])
        ref["short_title"] = short_title
        ref["short_title_en"] = short_title_en
        db.execute(
            "UPDATE memories SET source_ref = ? WHERE id = ?",
            (json.dumps(ref, ensure_ascii=False), memory_id),
        )
        record_revision(db, memory_id, g.user["id"])
        db.commit()
        if current_app.config.get("EMBEDDINGS_ENABLED"):
            update_memory_embedding(db, memory_id)
        db.commit()
        log_activity(
            "edit_memory",
            target_type="memory",
            target_id=memory_id,
            title=payload["title"],
        )
    date_iso = payload["event_date"] or ""
    return jsonify(
        {
            "ok": True,
            "changed": bool(changed),
            "memory": {
                "title": short_title,
                "fullTitle": payload["title"],
                "en": short_title_en,
                "story": payload["story"],
                "dateISO": date_iso,
                "date": date_iso.replace("-", ".") if date_iso else "未填日期",
                "tags": payload["tags"],
                "weight": payload["weight"],
                "history": memory_history(db, memory_id),
            },
        }
    )


@bp.route("/api/memories/<int:memory_id>/seal", methods=["POST"])
@login_required
def api_memory_seal(memory_id: int):
    if g.user["role"] != "owner":
        return jsonify({"ok": False, "errors": ["只有管理员可以封存记忆。"]}), 403
    db = get_db()
    row = db.execute(
        "SELECT id, title FROM memories WHERE id = ? AND deleted_at IS NULL",
        (memory_id,),
    ).fetchone()
    if not row:
        return jsonify({"ok": False, "errors": ["这条记忆不存在，或已经封存。"]}), 404
    now = now_iso()
    db.execute(
        "INSERT OR REPLACE INTO sealed_memories(memory_id, sealed_by, sealed_at) VALUES (?, ?, ?)",
        (memory_id, g.user["id"], now),
    )
    db.execute(
        "UPDATE memories SET deleted_at = ?, updated_by = ?, updated_at = ? WHERE id = ?",
        (now, g.user["id"], now, memory_id),
    )
    db.commit()
    log_activity(
        "seal_memory",
        target_type="memory",
        target_id=memory_id,
        title=row["title"],
    )
    return jsonify({"ok": True})


@bp.route("/api/memories/<int:memory_id>/unseal", methods=["POST"])
@login_required
def api_memory_unseal(memory_id: int):
    if g.user["role"] != "owner":
        return jsonify({"ok": False, "errors": ["只有管理员可以撤销封存。"]}), 403
    db = get_db()
    sealed = db.execute(
        """
        SELECT s.memory_id, m.title
        FROM sealed_memories s
        JOIN memories m ON m.id = s.memory_id
        WHERE s.memory_id = ?
        """,
        (memory_id,),
    ).fetchone()
    if not sealed:
        return jsonify({"ok": False, "errors": ["这条记忆没有封存。"]}), 404
    db.execute("DELETE FROM sealed_memories WHERE memory_id = ?", (memory_id,))
    db.execute(
        "UPDATE memories SET deleted_at = NULL, updated_by = ?, updated_at = ? WHERE id = ?",
        (g.user["id"], now_iso(), memory_id),
    )
    db.commit()
    log_activity(
        "unseal_memory",
        target_type="memory",
        target_id=memory_id,
        title=sealed["title"],
    )
    return jsonify({"ok": True})


@bp.route("/api/memories/<int:memory_id>/annotations", methods=["POST"])
@login_required
def api_memory_annotation(memory_id: int):
    db = get_db()
    row = db.execute(
        """
        SELECT id, title, story FROM memories
        WHERE id = ? AND deleted_at IS NULL AND status = 'approved'
        """,
        (memory_id,),
    ).fetchone()
    if not row:
        return jsonify({"ok": False, "errors": ["这条记忆不存在，或已经封存。"]}), 404
    try:
        sentence_index = int(request.form.get("sentence_index", ""))
    except (TypeError, ValueError):
        return jsonify({"ok": False, "errors": ["句子编号无效。"]}), 400
    sentences = split_story_sentences(row["story"])
    if sentence_index < 0 or sentence_index >= len(sentences):
        return jsonify({"ok": False, "errors": ["这句话已经变了，请重新选择。"]}), 400
    note = (request.form.get("note") or "").strip()
    if not note:
        return jsonify({"ok": False, "errors": ["批注不能为空。"]}), 400
    if len(note) > 1000:
        return jsonify({"ok": False, "errors": ["批注最多 1000 个字。"]}), 400
    now = now_iso()
    db.execute(
        """
        INSERT INTO memory_annotations
            (memory_id, user_id, sentence_index, sentence_text, note, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(memory_id, user_id, sentence_index) DO UPDATE SET
            sentence_text = excluded.sentence_text,
            note = excluded.note,
            updated_at = excluded.updated_at
        """,
        (
            memory_id,
            g.user["id"],
            sentence_index,
            sentences[sentence_index],
            note,
            now,
            now,
        ),
    )
    db.commit()
    log_activity(
        "annotate_memory",
        target_type="memory",
        target_id=memory_id,
        title=row["title"],
        detail=note,
    )
    return jsonify(
        {"ok": True, "annotations": build_annotations(db).get(memory_id, [])}
    )


@bp.route("/api/profile", methods=["POST"])
@login_required
def api_profile_update():
    db = get_db()
    user_id = int(g.user["id"])
    color = (request.form.get("color") or "").strip()
    font = (request.form.get("font") or "").strip()
    if color and not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
        return jsonify({"ok": False, "errors": ["代表色格式不正确。"]}), 400
    if font and font not in {"yflqt", "qiji", "mincho"}:
        return jsonify({"ok": False, "errors": ["没有这个字体选项。"]}), 400

    old = db.execute("SELECT avatar FROM users WHERE id = ?", (user_id,)).fetchone()
    avatar_name = old["avatar"] if old else ""
    old_avatar = avatar_name
    file = request.files.get("avatar")
    if file and file.filename:
        ext = Path(file.filename).suffix.lower()
        if ext not in ALLOWED_IMAGE_EXTENSIONS:
            return jsonify({"ok": False, "errors": ["头像只支持 JPG、PNG、WEBP、GIF 或 BMP。"]}), 400
        data = file.read()
        try:
            with Image.open(io.BytesIO(data)) as image:
                image.verify()
        except Exception:
            return jsonify({"ok": False, "errors": ["头像不是有效的图片。"]}), 400
        avatar_name = uuid.uuid4().hex + ext
        (Path(current_app.config["UPLOAD_DIR"]) / avatar_name).write_bytes(data)

    db.execute(
        "UPDATE users SET color = ?, font = ?, avatar = ? WHERE id = ?",
        (color, font, avatar_name, user_id),
    )
    db.commit()
    log_activity(
        "update_profile",
        target_type="profile",
        target_id=user_id,
        title="读者证",
        detail="更新个人资料",
    )
    if old_avatar and old_avatar != avatar_name:
        (Path(current_app.config["UPLOAD_DIR"]) / old_avatar).unlink(missing_ok=True)

    profiles = build_profiles(db)
    profile = next(
        (item for item in profiles.values() if item.get("user_id") == user_id), None
    )
    return jsonify({"ok": True, "profile": profile})


@bp.route("/api/countdown", methods=["POST"])
@login_required
def api_countdown_create():
    db = get_db()
    name = (request.form.get("name") or "").strip()
    event_date = (request.form.get("date") or "").strip()
    repeat = 1 if (request.form.get("repeat") or "").lower() in {"1", "true", "on"} else 0
    if not name or len(name) > 60:
        return jsonify({"ok": False, "errors": ["日子名称需要在 1 到 60 个字之间。"]}), 400
    try:
        date.fromisoformat(event_date)
    except ValueError:
        return jsonify({"ok": False, "errors": ["日期格式不正确。"]}), 400
    db.execute(
        """
        INSERT INTO countdown_events(name, event_date, repeat, created_by, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (name, event_date, repeat, g.user["id"], now_iso()),
    )
    db.commit()
    log_activity(
        "create_countdown",
        target_type="countdown",
        title="倒计时",
        detail=name,
    )
    return jsonify({"ok": True, "events": build_countdown_events(db)})


@bp.route("/avatars/<path:filename>")
@login_required
def avatar_file(filename: str):
    return send_from_directory(
        str(Path(current_app.config["UPLOAD_DIR"]).resolve()), filename
    )


@bp.route("/images/<int:image_id>")
@login_required
def image_file(image_id: int):
    row = get_db().execute(
        """
        SELECT i.filename, m.deleted_at
        FROM images i
        JOIN memories m ON m.id = i.memory_id
        WHERE i.id = ?
        """,
        (image_id,),
    ).fetchone()
    if not row or row["deleted_at"]:
        abort(404)
    return send_from_directory(current_app.config["UPLOAD_DIR"], row["filename"])


@bp.route("/admin")
@owner_required
def admin():
    db = get_db()
    users = db.execute(
        "SELECT id, email, display_name, role, created_at, last_login_at FROM users ORDER BY id"
    ).fetchall()
    invitations = db.execute(
        "SELECT * FROM invites WHERE accepted_at IS NULL ORDER BY id DESC"
    ).fetchall()
    deleted_rows = db.execute(
        """
        SELECT * FROM memories
        WHERE deleted_at IS NOT NULL
          AND id NOT IN (SELECT memory_id FROM sealed_memories)
        ORDER BY deleted_at DESC
        """
    ).fetchall()
    deleted = [memory_to_dict(db, row) for row in deleted_rows]
    chat_index = None
    chat_cache = resident_semantic_index_info()
    try:
        chat_conn = get_chat_db()
        if chat_conn is not None:
            chat_index = chat_runtime_info(chat_conn)
            chat_cache = resident_semantic_index_info()
    except sqlite3.Error:
        chat_index = None
    activity_page_size = 40
    try:
        activity_page = int(request.args.get("activity_page", "1"))
    except (TypeError, ValueError):
        activity_page = 1
    activity_total = db.execute(
        "SELECT COUNT(*) AS n FROM activity_log"
    ).fetchone()["n"]
    activity_pages = max(1, (activity_total + activity_page_size - 1) // activity_page_size)
    activity_page = max(1, min(activity_page, activity_pages))
    activity_rows = db.execute(
        """
        SELECT a.*, u.display_name AS user_name
        FROM activity_log a
        LEFT JOIN users u ON u.id = a.user_id
        ORDER BY a.id DESC
        LIMIT ? OFFSET ?
        """,
        (
            activity_page_size,
            (activity_page - 1) * activity_page_size,
        ),
    ).fetchall()
    activities = []
    for row in activity_rows:
        item = dict(row)
        item["verb"] = ACTIVITY_VERBS.get(item["action"], item["action"])
        item["created_display"] = (
            (item["created_at"] or "")[:16].replace("T", " ")
        )
        item["target_label"] = (
            "《" + item["title"] + "》"
            if item["target_type"] == "memory" and item["title"]
            else item["title"]
        )
        activities.append(item)
    return render_template(
        "curator_log.html",
        users=users,
        invitations=invitations,
        sealed_memories=sealed_memory_records(db),
        deleted_memories=deleted,
        site_title=get_setting("site_title", current_app.config.get("APP_TITLE", "")),
        site_subtitle=get_setting(
            "site_subtitle", current_app.config.get("APP_SUBTITLE", "")
        ),
        story_since=get_setting(
            "story_since", current_app.config.get("STORY_SINCE", "")
        ),
        wechat_update=wechat_update_state(db),
        embeddings_enabled=current_app.config.get("EMBEDDINGS_ENABLED"),
        embedding_model=current_app.config.get("SILICONFLOW_EMBEDDING_MODEL"),
        activities=activities,
        activity_page=activity_page,
        activity_pages=activity_pages,
        activity_total=activity_total,
        chat_index=chat_index,
        chat_cache=chat_cache,
    )


@bp.route("/sealed")
@owner_required
def sealed_list():
    return redirect(url_for("main.admin") + "#sealed")


@bp.route("/sealed/<int:memory_id>/unseal", methods=["POST"])
@owner_required
def unseal_memory(memory_id: int):
    db = get_db()
    row = db.execute(
        "SELECT memory_id FROM sealed_memories WHERE memory_id = ?", (memory_id,)
    ).fetchone()
    if not row:
        abort(404)
    db.execute("DELETE FROM sealed_memories WHERE memory_id = ?", (memory_id,))
    db.execute(
        "UPDATE memories SET deleted_at = NULL, updated_by = ?, updated_at = ? WHERE id = ?",
        (g.user["id"], now_iso(), memory_id),
    )
    db.commit()
    memory = db.execute(
        "SELECT title FROM memories WHERE id = ?", (memory_id,)
    ).fetchone()
    log_activity(
        "unseal_memory",
        target_type="memory",
        target_id=memory_id,
        title=memory["title"] if memory else "",
    )
    flash("已撤销封存。", "success")
    return redirect(url_for("main.admin") + "#sealed")


@bp.route("/admin/invite", methods=["POST"])
@owner_required
def admin_invite():
    token = secrets.token_urlsafe(32)
    get_db().execute(
        """
        INSERT INTO invites (token, created_by, created_at, expires_at)
        VALUES (?, ?, ?, ?)
        """,
        (
            token,
            g.user["id"],
            now_iso(),
            (datetime.now(LOCAL_TZ) + timedelta(days=7)).isoformat(timespec="seconds"),
        ),
    )
    get_db().commit()
    log_activity(
        "invite_reader",
        target_type="invite",
        title="邀请链接",
        detail="生成新的邀请链接",
    )
    flash("新的邀请链接已经生成，7 天内有效。", "success")
    return redirect(url_for("main.admin") + "#invite")


@bp.route("/admin/memories/<int:memory_id>/restore", methods=["POST"])
@owner_required
def restore_memory(memory_id: int):
    db = get_db()
    memory = db.execute(
        "SELECT title FROM memories WHERE id = ?", (memory_id,)
    ).fetchone()
    db.execute("DELETE FROM sealed_memories WHERE memory_id = ?", (memory_id,))
    db.execute("UPDATE memories SET deleted_at = NULL WHERE id = ?", (memory_id,))
    db.commit()
    log_activity(
        "restore_memory",
        target_type="memory",
        target_id=memory_id,
        title=memory["title"] if memory else "",
    )
    flash("记忆已恢复。", "success")
    return redirect(url_for("main.admin") + "#sealed")


def wechat_update_state(db: sqlite3.Connection) -> dict:
    job = db.execute(
        """
        SELECT id, status, requested_by, created_at, started_at, finished_at, message
        FROM wechat_update_jobs
        ORDER BY id DESC
        LIMIT 1
        """
    ).fetchone()
    agent = db.execute(
        "SELECT last_seen_at FROM wechat_update_agent WHERE id = 1"
    ).fetchone()
    online = False
    if agent:
        try:
            seen = datetime.fromisoformat(agent["last_seen_at"])
            if seen.tzinfo is None:
                seen = seen.replace(tzinfo=LOCAL_TZ)
            online = (datetime.now(LOCAL_TZ) - seen).total_seconds() <= 45
        except (TypeError, ValueError):
            online = False
    active = bool(job and job["status"] in {"pending", "running"})
    return {
        "job": dict(job) if job else None,
        "agent_online": online,
        "active": active,
    }


@bp.route("/settings", methods=["GET", "POST"])
@owner_required
def settings():
    if request.method != "POST":
        return redirect(url_for("main.admin") + "#site")

    db = get_db()
    users = db.execute(
        "SELECT id, display_name, role, email FROM users ORDER BY id"
    ).fetchall()

    section = (request.form.get("section") or "all").strip()
    include_site = section in {"site", "all"}
    include_names = section in {"names", "all"}
    site_title = (request.form.get("site_title") or "").strip()
    site_subtitle = (request.form.get("site_subtitle") or "").strip()
    story_since = (request.form.get("story_since") or "").strip()
    errors: list[str] = []
    new_names: dict[int, str] = {}

    if include_site:
        if not site_title:
            errors.append("站点名称不能为空。")
        if len(site_title) > 80:
            errors.append("站点名称太长了。")
        if len(site_subtitle) > 120:
            errors.append("副标题太长了。")
        if story_since:
            try:
                date.fromisoformat(story_since)
            except ValueError:
                errors.append("故事开始日期格式不对。")

    if include_names:
        for user in users:
            value = (request.form.get(f"display_name_{user['id']}") or "").strip()
            if not value:
                errors.append(f"{user['display_name']} 的称呼不能为空。")
            elif len(value) > 50:
                errors.append(f"{user['display_name']} 的称呼太长了。")
            new_names[user["id"]] = value

    anchor = "#names" if include_names and not include_site else "#site"
    if errors:
        for message in errors:
            flash(message, "error")
        return redirect(url_for("main.admin") + anchor)

    if include_site:
        for key, value in (
            ("site_title", site_title),
            ("site_subtitle", site_subtitle),
            ("story_since", story_since),
        ):
            db.execute(
                """
                INSERT INTO settings (key, value, updated_by, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value = excluded.value,
                    updated_by = excluded.updated_by,
                    updated_at = excluded.updated_at
                """,
                (key, value, g.user["id"], now_iso()),
            )
    if include_names:
        for user_id, name in new_names.items():
            db.execute("UPDATE users SET display_name = ? WHERE id = ?", (name, user_id))
    db.commit()
    detail = (
        "更新站点设置"
        if include_site and not include_names
        else "更新读者称呼"
        if include_names and not include_site
        else "更新馆长日志设置"
    )
    log_activity(
        "update_settings",
        target_type="settings",
        title="馆长日志",
        detail=detail,
    )
    flash("已保存。", "success")
    return redirect(url_for("main.admin") + anchor)


@bp.route("/settings/wechat-update", methods=["POST"])
@owner_required
def wechat_update_request():
    db = get_db()
    active = db.execute(
        """
        SELECT id FROM wechat_update_jobs
        WHERE status IN ('pending', 'running')
        ORDER BY id DESC
        LIMIT 1
        """
    ).fetchone()
    if active:
        flash("已经有一个微信更新任务在排队或正在运行。", "error")
        return redirect(url_for("main.admin") + "#update")
    db.execute(
        """
        INSERT INTO wechat_update_jobs(requested_by, created_at, message)
        VALUES (?, ?, ?)
        """,
        (g.user["id"], now_iso(), "等待本机监听程序领取。"),
    )
    db.commit()
    log_activity(
        "trigger_wechat_update",
        target_type="wechat_update",
        title="微信记录更新",
        detail="从网页排队更新任务",
    )
    flash("更新任务已排队，等待本机监听程序领取。", "success")
    return redirect(url_for("main.admin") + "#update")


@bp.route("/api/wechat-update/status")
@owner_required
def wechat_update_status():
    return jsonify({"ok": True, **wechat_update_state(get_db())})


@bp.route("/owner/wechat-update-script")
@owner_required
def owner_wechat_update_script():
    script = """@echo off
setlocal
set "ROOT=%~dp0"
cd /d "%ROOT%"
if not exist "scripts\\update_wechat_local.py" (
  echo Could not find the memory-library workspace. Put this bat in the repository root.
  pause
  exit /b 1
)
set "PY=python"
if exist "%ROOT%.venv\\Scripts\\python.exe" set "PY=%ROOT%.venv\\Scripts\\python.exe"
"%PY%" -u "scripts\\update_wechat_local.py"
echo.
pause
"""
    response = current_app.response_class(
        script.replace("\n", "\r\n").encode("ascii"),
        mimetype="application/octet-stream",
    )
    response.headers["Content-Disposition"] = 'attachment; filename="update_wechat.bat"'
    return response


@bp.route("/api/chat/search")
@api_login_required
def chat_search_api():
    query = (request.args.get("q") or "").strip()[:500]
    raw_limit = request.args.get("limit") or "8"
    try:
        limit = max(1, min(int(raw_limit), 20))
    except ValueError:
        limit = 8
    db = get_chat_db()
    if db is None:
        return jsonify({"ok": False, "error": "chat_index_missing"}), 503
    info, results, semantic_used = search_chat_with_context(db, query, limit=limit)
    if query:
        log_activity(
            "search_chat",
            target_type="chat",
            title="聊天原文",
            detail=query,
        )
    return jsonify(
        {
            "ok": True,
            "query": query,
            "target_name": info.get("target_name"),
            "message_count": info.get("message_count"),
            "chunk_count": info.get("chunk_count"),
            "semantic_used": semantic_used,
            "semantic_available": info.get("semantic_available"),
            "embedding_model": info.get("embedding_model"),
            "results": results,
        }
    )


def _linked_memory_ids_for_chunk(
    db: sqlite3.Connection,
    chat_db: sqlite3.Connection,
    chunk_id: int,
) -> list[int]:
    chunk = chat_db.execute(
        "SELECT start_message_id, end_message_id FROM chat_chunks WHERE id = ?",
        (chunk_id,),
    ).fetchone()
    if not chunk:
        return []
    message_ids = set(range(int(chunk["start_message_id"]), int(chunk["end_message_id"]) + 1))
    linked: list[int] = []
    for row in db.execute(
        """
        SELECT id, source_ref FROM memories
        WHERE deleted_at IS NULL AND status = 'approved'
          AND source_ref IS NOT NULL AND source_ref <> ''
        """
    ):
        ref = parse_source_ref(row["source_ref"])
        ids: set[int] = set()
        for value in ref.get("source_message_ids") or []:
            try:
                ids.add(int(value))
            except (TypeError, ValueError):
                continue
        if ids & message_ids:
            linked.append(int(row["id"]))
    return linked


@bp.route("/api/chat-feedback", methods=["POST"])
@api_login_required
def chat_feedback():
    vote = (request.form.get("vote") or "").strip()
    if vote not in {"relevant", "irrelevant"}:
        return jsonify({"ok": False, "error": "invalid_vote"}), 400
    try:
        chunk_id = int(request.form.get("chunk_id") or "")
    except ValueError:
        return jsonify({"ok": False, "error": "invalid_chunk"}), 400
    chat_db = get_chat_db()
    if chat_db is None:
        return jsonify({"ok": False, "error": "chat_index_missing"}), 503
    chunk = chat_db.execute(
        "SELECT id FROM chat_chunks WHERE id = ?", (chunk_id,)
    ).fetchone()
    if not chunk:
        return jsonify({"ok": False, "error": "chunk_not_found"}), 404
    db = get_db()
    linked = _linked_memory_ids_for_chunk(db, chat_db, chunk_id)
    delta = 1 if vote == "relevant" else -1
    if linked:
        db.executemany(
            "UPDATE memories SET feedback_score = feedback_score + ? WHERE id = ?",
            [(delta, memory_id) for memory_id in linked],
        )
        db.commit()
    query = (request.form.get("query") or "").strip()[:500]
    log_activity(
        "feedback_chat",
        target_type="chat",
        target_id=str(chunk_id),
        title="对话原文反馈",
        detail=(("相关" if vote == "relevant" else "不相关") + ((" · " + query) if query else ""))[:1200],
    )
    return jsonify({"ok": True, "linked": len(linked), "vote": vote})


@bp.route("/api/activity", methods=["POST"])
@login_required
def api_activity():
    action = (request.form.get("action") or "").strip()
    if action not in CLIENT_ACTIVITY_ACTIONS:
        return jsonify({"ok": False, "error": "unknown_activity"}), 400
    target_type = (request.form.get("target_type") or "").strip()[:32]
    target_id = (request.form.get("target_id") or "").strip()[:80]
    title = (request.form.get("title") or "").strip()[:240]
    detail = (request.form.get("detail") or "").strip()[:1200]
    if action == "read_memory":
        memory = None
        if target_id.isdigit():
            db = get_db()
            memory = db.execute(
                "SELECT id, title FROM memories WHERE id = ? AND deleted_at IS NULL",
                (int(target_id),),
            ).fetchone()
        if not memory:
            return jsonify({"ok": False, "error": "memory_not_found"}), 404
        db.execute(
            "UPDATE memories SET view_count = view_count + 1 WHERE id = ?",
            (int(memory["id"]),),
        )
        db.commit()
        target_type = "memory"
        target_id = str(memory["id"])
        title = memory["title"]
        detail = ""
    elif action == "search_memory":
        if not detail:
            return jsonify({"ok": False, "error": "empty_search"}), 400
        target_type = "library"
        title = "记忆库"
    log_activity(
        action,
        target_type=target_type,
        target_id=target_id,
        title=title,
        detail=detail,
    )
    return jsonify({"ok": True})


@bp.route("/proto/<path:filename>")
def prototype_asset(filename):
    if filename.endswith(".html"):
        if not g.get("user"):
            return redirect(url_for("main.login", next=request.script_root + request.full_path))
        return send_from_directory(str(PROTOTYPE_DIR), filename)
    if not (
        filename.startswith("assets/")
        or filename.startswith("css/")
        or filename.startswith("js/")
    ):
        abort(404)
    return send_from_directory(str(PROTOTYPE_DIR), filename)


@bp.route("/proto/js/memory-library-data.js")
def prototype_memory_data():
    if not g.get("user"):
        return "", 401, {"Content-Type": "application/javascript; charset=utf-8"}
    summary = request.args.get("detail") == "summary"
    payload = build_prototype_payload(get_db(), include_details=not summary)
    payload["IS_ADMIN"] = g.user.get("role") == "owner"
    payload["CURRENT_USER"] = {
        "id": g.user["id"],
        "name": g.user["display_name"],
        "role": g.user["role"],
    }
    payload["CSRF_TOKEN"] = g.get("csrf_token", "")
    js = ("window.MemoryLibraryData = " + json.dumps(payload, ensure_ascii=False) + ";\n").encode("utf-8")
    raw_js = js
    compressed = False
    headers = {"Content-Type": "application/javascript; charset=utf-8"}
    if "gzip" in request.headers.get("Accept-Encoding", "").lower():
        js = gzip.compress(js, compresslevel=6)
        compressed = True
        headers["Content-Encoding"] = "gzip"
        headers["Vary"] = "Accept-Encoding"
    etag = '"' + hashlib.sha256(raw_js).hexdigest() + ("-gz" if compressed else "") + '"'
    if request.headers.get("If-None-Match") == etag:
        response = current_app.response_class(status=304)
        response.headers["ETag"] = etag
        response.headers["Cache-Control"] = "no-cache"
        response.headers["Vary"] = "Accept-Encoding, Cookie"
        return response
    response = current_app.response_class(js, headers=headers)
    response.headers["Cache-Control"] = "no-cache"
    response.headers["ETag"] = etag
    return response


@bp.route("/api/memory-search-index")
@api_login_required
def memory_search_index():
    return jsonify({"ok": True, "items": build_memory_search_index(get_db())})


@bp.route("/proto/js/shelf-books.js")
def prototype_shelf_books():
    if not g.get("user"):
        return "", 401, {"Content-Type": "application/javascript; charset=utf-8"}
    books = build_shelf_books(get_db(), include_admin=g.user.get("role") == "owner")
    profiles = build_profiles(get_db())
    reader_key = "owner" if g.user.get("role") == "owner" else "partner"
    reader = profiles.get(reader_key) or profiles.get("owner")
    js = (
        "window.SHELF_BOOKS = "
        + json.dumps(books, ensure_ascii=False)
        + ";\nwindow.SHELF_READER = "
        + json.dumps(reader, ensure_ascii=False)
        + ";\n"
    ).encode("utf-8")
    response = current_app.response_class(
        js,
        headers={"Content-Type": "application/javascript; charset=utf-8"},
    )
    response.headers["Cache-Control"] = "no-store"
    return response


@bp.route("/proto/")
def prototype_home():
    if not g.get("user"):
        return redirect(url_for("main.login", next=request.script_root + request.full_path))
    return send_from_directory(str(PROTOTYPE_DIR), "home.html")


@bp.route("/preview/")
@bp.route("/preview")
def prototype_preview_home():
    # The sample-only public preview was useful while designing; now that the
    # library holds real memories it would be confusing to leave it reachable.
    return redirect(url_for("main.prototype_home"))


@bp.route("/preview/<path:filename>")
def prototype_preview(filename: str):
    return redirect(url_for("main.prototype_asset", filename=filename))


@bp.route("/robots.txt")
def robots():
    return "User-agent: *\nDisallow: /\n", 200, {"Content-Type": "text/plain; charset=utf-8"}


if __name__ == "__main__":
    create_app().run(host="127.0.0.1", port=8001, debug=True)
