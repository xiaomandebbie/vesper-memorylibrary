"""Build the JSON payload consumed by the visual prototype from memory.db."""
from __future__ import annotations

import json
import math
import random
import re
import sqlite3
import calendar
from collections import Counter, defaultdict
from datetime import date, datetime, timezone, timedelta
from pathlib import Path
from typing import Any


LOCAL_TZ = timezone(timedelta(hours=8))
SHELF_STYLES_FILE = Path(__file__).with_name("shelf_book_styles.json")
CHAT_STATS_FILE = Path(__file__).with_name("data") / "chat_stats.json"
SURFACING_SNAPSHOT_VERSION = 3
TAG_GRAPH_MIN_FREQUENCY = 2
TAG_GRAPH_FALLBACK_MIN_FREQUENCY = 1
TAG_GRAPH_TOP_COUNT = 30
MEMORY_VIEW_GROWTH = 0.30
MEMORY_SEARCH_GROWTH = 0.20
MEMORY_FEEDBACK_GROWTH = 0.30
MEMORY_NEIGHBOR_SHARE = 0.25
MEMORY_OWNSELF_BOOST_LIMIT = 3.0
MEMORY_TOTAL_BOOST_LIMIT = 4.0


def _shelf_styles() -> list[dict[str, Any]]:
    try:
        rows = json.loads(SHELF_STYLES_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return rows if isinstance(rows, list) else []


def _chat_stats() -> dict[str, Any]:
    try:
        value = json.loads(CHAT_STATS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _build_tag_graph(records: list[dict]) -> dict[str, Any]:
    """Build the keyword co-occurrence graph used by the memory network view."""
    frequencies: Counter[str] = Counter()
    for record in records:
        for tag in set(record.get("tags") or []):
            frequencies[str(tag)] += 1
    common_count = sum(1 for count in frequencies.values() if count >= TAG_GRAPH_MIN_FREQUENCY)
    minimum = (
        TAG_GRAPH_MIN_FREQUENCY
        if common_count >= 20
        else TAG_GRAPH_FALLBACK_MIN_FREQUENCY
    )
    kept = {tag for tag, count in frequencies.items() if count >= minimum}

    edge_counts: Counter[tuple[str, str]] = Counter()
    for record in records:
        tags = sorted({str(tag) for tag in (record.get("tags") or []) if str(tag) in kept})
        for index, left in enumerate(tags):
            for right in tags[index + 1 :]:
                edge_counts[(left, right)] += 1

    links: defaultdict[str, int] = defaultdict(int)
    degree: defaultdict[str, int] = defaultdict(int)
    for (left, right), weight in edge_counts.items():
        links[left] += weight
        links[right] += weight
        degree[left] += 1
        degree[right] += 1

    nodes = [
        {
            "id": tag,
            "name": tag,
            "freq": int(frequencies[tag]),
            "links": int(links.get(tag, 0)),
            "degree": int(degree.get(tag, 0)),
        }
        for tag in kept
    ]
    nodes.sort(key=lambda node: (-node["freq"], -node["links"], node["name"]))
    edges = [
        {"source": left, "target": right, "weight": int(weight)}
        for (left, right), weight in edge_counts.items()
    ]
    edges.sort(key=lambda edge: (-edge["weight"], edge["source"], edge["target"]))
    return {
        "nodes": nodes,
        "edges": edges,
        "topCount": TAG_GRAPH_TOP_COUNT,
        "minFrequency": minimum,
        "tagCount": len(frequencies),
    }


def _apply_tag_link_scores(records: list[dict], graph: dict[str, Any]) -> None:
    """Attach the network-aware weight used by the daily heart list."""
    node_links = {node["id"]: float(node.get("links", 0)) for node in graph["nodes"]}
    scores: list[float] = []
    for record in records:
        values = [
            node_links[str(tag)]
            for tag in (record.get("tags") or [])
            if str(tag) in node_links
        ]
        scores.append(sum(values) / len(values) if values else 0.0)
    strongest = max(scores) if scores else 0.0
    for record, score in zip(records, scores):
        connection = (score / strongest) if strongest else 0.0
        record["link_score"] = score
        record["connection"] = connection
        record["pick_weight"] = (
            max(float(record.get("weight") or 0), 0.5) * (1.0 + connection)
        )


def apply_activity_weights(records: list[dict]) -> dict[int, dict[str, float]]:
    """Slowly grow memory weight from views, search hits and human feedback."""
    own_boosts: dict[int, float] = {}
    for record in records:
        view_count = max(0, int(record.get("view_count") or 0))
        search_count = max(0, int(record.get("search_count") or 0))
        feedback_score = float(record.get("feedback_score") or 0)
        own = (
            math.log1p(view_count) * MEMORY_VIEW_GROWTH
            + math.log1p(search_count) * MEMORY_SEARCH_GROWTH
            + feedback_score * MEMORY_FEEDBACK_GROWTH
        )
        own_boosts[int(record["id"])] = max(
            -MEMORY_OWNSELF_BOOST_LIMIT, min(MEMORY_OWNSELF_BOOST_LIMIT, own)
        )

    tag_sums: dict[str, float] = defaultdict(float)
    tag_counts: Counter[str] = Counter()
    for record in records:
        own = own_boosts[int(record["id"])]
        for tag in set(record.get("tags") or []):
            key = str(tag)
            tag_sums[key] += own
            tag_counts[key] += 1

    result: dict[int, dict[str, float]] = {}
    for record in records:
        memory_id = int(record["id"])
        own = own_boosts[memory_id]
        peer_means: list[float] = []
        for tag in set(record.get("tags") or []):
            key = str(tag)
            count = tag_counts[key]
            if count > 1:
                peer_means.append((tag_sums[key] - own) / (count - 1))
        neighbor = sum(peer_means) / len(peer_means) if peer_means else 0.0
        neighbor_boost = neighbor * MEMORY_NEIGHBOR_SHARE
        boost = max(
            -MEMORY_OWNSELF_BOOST_LIMIT,
            min(MEMORY_TOTAL_BOOST_LIMIT, own + neighbor_boost),
        )
        manual = float(record.get("weight") or 0)
        effective = max(1.0, min(10.0, manual + boost))
        record["activity_boost"] = boost
        record["effective_weight"] = effective
        result[memory_id] = {
            "manual_weight": manual,
            "effective_weight": effective,
            "boost": boost,
            "self_boost": own,
            "neighbor_boost": neighbor_boost,
            "view_count": int(record.get("view_count") or 0),
            "search_count": int(record.get("search_count") or 0),
            "feedback_score": float(record.get("feedback_score") or 0),
        }
    return result


def effective_activity_weights(db: sqlite3.Connection) -> dict[int, dict[str, float]]:
    """Load approved memories and return their manual/effective weight info."""
    rows = db.execute(
        """
        SELECT id, weight, view_count, search_count, feedback_score
        FROM memories
        WHERE deleted_at IS NULL AND status = 'approved'
        """
    ).fetchall()
    tags_by_memory: dict[int, list[str]] = defaultdict(list)
    for row in db.execute(
        """
        SELECT mt.memory_id, t.name
        FROM memory_tags mt JOIN tags t ON t.id = mt.tag_id
        WHERE mt.memory_id IN (
            SELECT id FROM memories
            WHERE deleted_at IS NULL AND status = 'approved'
        )
        ORDER BY mt.memory_id, t.name
        """
    ):
        tags_by_memory[int(row["memory_id"])].append(str(row["name"]))
    records = [
        {
            "id": int(row["id"]),
            "weight": int(row["weight"] or 0),
            "view_count": int(row["view_count"] or 0),
            "search_count": int(row["search_count"] or 0),
            "feedback_score": int(row["feedback_score"] or 0),
            "tags": tags_by_memory.get(int(row["id"]), []),
        }
        for row in rows
    ]
    return apply_activity_weights(records)

# The reader-facing identities are part of the visual language; the memories
# themselves are always loaded from the real library.
PROFILES = {
    "owner": {
        "id": "owner",
        "name": "读者甲",
        "en": "Reader A",
        "number": "001",
        "color": "#cf8b52",
        "colorName": "琥珀",
        "initial": "甲",
        "fontClass": "profile--owner",
        "sample": "示例文字",
    },
    "partner": {
        "id": "partner",
        "name": "读者乙",
        "en": "Reader B",
        "number": "002",
        "color": "#83966c",
        "colorName": "鼠尾草",
        "initial": "乙",
        "fontClass": "profile--partner",
        "sample": "示例文字",
    },
}

PROFILE_ROLE_KEYS = {"owner": "owner", "partner": "partner"}
PROFILE_FONTS = {
    "yflqt": "var(--font-script)",
    "qiji": "var(--font-script-2)",
    "mincho": "var(--font-serif)",
}
PROFILE_DEFAULT_FONTS = {"owner": "yflqt", "partner": "qiji"}


def _profile_key_for_role(role: str) -> str:
    return PROFILE_ROLE_KEYS.get(role, "owner")


def build_profiles(db: sqlite3.Connection) -> dict[str, dict[str, Any]]:
    profiles = {key: dict(value) for key, value in PROFILES.items()}
    for key, profile in profiles.items():
        font_key = PROFILE_DEFAULT_FONTS.get(key, "yflqt")
        profile["fontKey"] = font_key
        profile["fontFamily"] = PROFILE_FONTS.get(font_key, PROFILE_FONTS["yflqt"])
        profile["avatarUrl"] = ""
        profile["user_id"] = None
    for row in db.execute(
        "SELECT id, display_name, role, color, font, avatar FROM users"
    ):
        key = _profile_key_for_role(row["role"])
        profile = profiles.get(key)
        if profile is None:
            continue
        font_key = row["font"] if row["font"] in PROFILE_FONTS else PROFILE_DEFAULT_FONTS[key]
        name = (row["display_name"] or profile["name"]).strip()
        profile.update(
            {
                "id": key,
                "user_id": int(row["id"]),
                "name": name,
                "initial": name[:1] or profile["initial"],
                "color": row["color"] or profile["color"],
                "colorName": "自选色" if row["color"] else profile["colorName"],
                "fontKey": font_key,
                "fontFamily": PROFILE_FONTS.get(font_key, PROFILE_FONTS["yflqt"]),
                "avatarUrl": "/avatars/" + row["avatar"] if row["avatar"] else "",
            }
        )
    return profiles


def split_story_sentences(story: str) -> list[str]:
    text = re.sub(r"\{\{hl\}\}|\{\{\/hl\}\}", "", story or "")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    sentences: list[str] = []
    for paragraph in text.split("\n"):
        for match in re.finditer(r"[^。！？!?]+[。！？!?]*", paragraph):
            chunk = match.group(0)
            if chunk.strip():
                sentences.append(chunk)
    return sentences


def build_annotations(db: sqlite3.Connection) -> dict[int, list[dict[str, Any]]]:
    grouped: dict[int, list[dict[str, Any]]] = {}
    rows = db.execute(
        """
        SELECT a.id, a.memory_id, a.sentence_index, a.sentence_text,
               a.note, a.created_at, a.updated_at, u.role
        FROM memory_annotations a JOIN users u ON u.id = a.user_id
        ORDER BY a.updated_at, a.id
        """
    ).fetchall()
    for row in rows:
        grouped.setdefault(int(row["memory_id"]), []).append(
            {
                "id": int(row["id"]),
                "author": _profile_key_for_role(row["role"]),
                "text": row["note"],
                "sentenceIndex": int(row["sentence_index"]),
                "sentenceText": row["sentence_text"],
                "createdAt": row["created_at"],
                "updatedAt": row["updated_at"],
                "isLatest": False,
            }
        )
    for items in grouped.values():
        latest: dict[int, tuple[str, int]] = {}
        for item in items:
            key = int(item["sentenceIndex"])
            stamp = (str(item["updatedAt"] or ""), int(item["id"]))
            if key not in latest or stamp >= latest[key]:
                latest[key] = stamp
        for item in items:
            item["isLatest"] = (
                (str(item["updatedAt"] or ""), int(item["id"]))
                == latest[int(item["sentenceIndex"])]
            )
    return grouped


def build_countdown_events(db: sqlite3.Connection) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    rows = db.execute(
        """
        SELECT e.id, e.name, e.event_date, e.repeat, e.created_at, u.role
        FROM countdown_events e LEFT JOIN users u ON u.id = e.created_by
        ORDER BY e.event_date, e.id
        """
    ).fetchall()
    for row in rows:
        events.append(
            {
                "id": int(row["id"]),
                "name": row["name"],
                "date": row["event_date"],
                "repeat": bool(row["repeat"]),
                "author": _profile_key_for_role(row["role"]) if row["role"] else None,
                "createdAt": row["created_at"],
            }
        )
    return events

THEMES = ["ink", "moss", "clay", "wine", "slate", "parchment"]
THEME_COVERS = {
    "ink": ["memory-first.jpg", "memory-note.jpg"],
    "moss": ["memory-sea.jpg", "memory-rain.jpg"],
    "clay": ["memory-sunset.jpg", "memory-song.jpg"],
    "wine": ["memory-birthday.jpg", "memory-newyear.jpg"],
    "slate": ["memory-bookshop.jpg", "memory-station.jpg"],
    "parchment": ["memory-milk.jpg", "memory-snow.jpg"],
}


def _source_ref(row: sqlite3.Row) -> dict[str, Any]:
    raw = row["source_ref"]
    if not raw:
        return {}
    try:
        value = json.loads(raw)
    except Exception:
        return {}
    return value if isinstance(value, dict) else {}


def _iso_date(value: Any) -> str:
    if not value:
        return ""
    try:
        return date.fromisoformat(str(value)[:10]).isoformat()
    except ValueError:
        return ""


def _display_date(iso: str) -> str:
    return iso.replace("-", ".") if iso else "未填日期"


def _relative_label(iso: str, today: date) -> str:
    if not iso:
        return "往期"
    try:
        event = date.fromisoformat(iso)
    except ValueError:
        return "往期"
    days = (today - event).days
    if days < 0:
        return "未来"
    if days >= 365:
        return f"{days // 365} 年前"
    if days >= 30:
        return f"{days // 30} 个月前"
    return f"{days} 天前"


def _title_char(title: str) -> str:
    match = re.search(r"[\u4e00-\u9fff]", title or "")
    if match:
        return match.group(0)
    stripped = (title or "").strip()
    return stripped[:1] or "忆"


def _previous_same_day_year(today: date) -> date:
    try:
        return today.replace(year=today.year - 1)
    except ValueError:
        return today.replace(year=today.year - 1, day=28)


def _previous_same_day_month(today: date) -> date:
    if today.month == 1:
        year, month = today.year - 1, 12
    else:
        year, month = today.year, today.month - 1
    day = min(today.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def _history_time(value: str) -> str:
    try:
        parsed = datetime.fromisoformat(str(value))
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone(LOCAL_TZ)
        return parsed.strftime("%Y%m%d %H:%M")
    except (TypeError, ValueError):
        return str(value or "")[:16].replace("T", " ")


def _history_entries(db: sqlite3.Connection) -> dict[int, list[dict]]:
    history: dict[int, list[dict]] = {}
    try:
        rows = db.execute(
            """
            SELECT r.memory_id, r.edited_at, r.id, u.display_name, u.role
            FROM memory_revisions r
            LEFT JOIN users u ON u.id = r.editor_id
            ORDER BY r.edited_at DESC, r.id DESC
            """
        ).fetchall()
    except sqlite3.OperationalError:
        return history
    for row in rows:
        role = row["role"] or "partner"
        profile = PROFILES["owner"] if role == "owner" else PROFILES["partner"]
        history.setdefault(int(row["memory_id"]), []).append(
            {
                "name": row["display_name"] or profile["name"],
                "color": profile["color"],
                "time": _history_time(row["edited_at"]),
            }
        )
    return history


def memory_history(db: sqlite3.Connection, memory_id: int) -> list[dict]:
    """Revision rows for one memory, in the shape the reader renders."""
    return _history_entries(db).get(int(memory_id), [])


def _daily_pick(
    rng: random.Random,
    pool: list[dict],
    count: int,
    used: set[int],
    *,
    weighted: bool = False,
) -> list[dict]:
    """Pick a stable daily set, preferring memories not used by another book."""
    available = [record for record in pool if record["id"] not in used]
    if len(available) < count:
        available += [record for record in pool if record["id"] in used]
    chosen: list[dict] = []
    while available and len(chosen) < count:
        if weighted:
            weights = [
                max(float(record.get("pick_weight", record["weight"]) or 0), 0.5)
                for record in available
            ]
            record = rng.choices(available, weights=weights, k=1)[0]
        else:
            record = rng.choice(available)
        chosen.append(record)
        available.remove(record)
    return chosen


def _load_surfacing_snapshot(
    db: sqlite3.Connection, pick_date: str
) -> tuple[dict, dict] | None:
    try:
        row = db.execute(
            "SELECT payload FROM surfacing_daily WHERE pick_date = ?", (pick_date,)
        ).fetchone()
    except sqlite3.OperationalError:
        return None
    if not row:
        return None
    try:
        payload = json.loads(row[0])
        if not isinstance(payload, dict):
            return None
        if payload.get("version") != SURFACING_SNAPSHOT_VERSION:
            return None
        surfacing = payload.get("surfacing")
        books = payload.get("books")
    except (TypeError, ValueError, json.JSONDecodeError):
        return None
    if not isinstance(surfacing, dict) or not isinstance(books, dict):
        return None
    return surfacing, books


def _save_surfacing_snapshot(
    db: sqlite3.Connection,
    pick_date: str,
    surfacing: dict,
    books: dict,
) -> None:
    try:
        db.execute(
            """
            INSERT OR REPLACE INTO surfacing_daily(pick_date, payload, created_at)
            VALUES (?, ?, ?)
            """,
            (
                pick_date,
                json.dumps(
                    {
                        "version": SURFACING_SNAPSHOT_VERSION,
                        "surfacing": surfacing,
                        "books": books,
                    },
                    ensure_ascii=False,
                ),
                datetime.now(LOCAL_TZ).isoformat(timespec="seconds"),
            ),
        )
        db.commit()
    except sqlite3.OperationalError:
        # The schema migration normally creates this table.  Failing to save a
        # snapshot must not make the whole payload unavailable.
        pass


def _apply_surfacing_snapshot(
    surfacing: dict,
    books: dict,
    memories: dict[str, dict],
) -> None:
    """Drop deleted memories and refresh titles on an in-day snapshot."""
    for category in surfacing.values():
        if not isinstance(category, dict) or not isinstance(category.get("entries"), list):
            continue
        category["entries"] = [
            entry
            for entry in category["entries"]
            if isinstance(entry, dict) and entry.get("memoryId") in memories
        ]

    for category in books.values():
        if not isinstance(category, dict):
            continue
        steps = category.get("steps")
        if isinstance(steps, list):
            kept = []
            for step in steps:
                if not isinstance(step, dict):
                    continue
                memory = memories.get(step.get("memoryId"))
                if not memory:
                    continue
                step["title"] = memory["title"]
                kept.append(step)
            category["steps"] = kept
        groups = category.get("groups")
        if isinstance(groups, list):
            kept_groups = []
            for group in groups:
                if not isinstance(group, dict):
                    continue
                group_steps = group.get("steps")
                if not isinstance(group_steps, list):
                    continue
                kept_steps = []
                for step in group_steps:
                    if not isinstance(step, dict):
                        continue
                    memory = memories.get(step.get("memoryId"))
                    if not memory:
                        continue
                    step["title"] = memory["title"]
                    kept_steps.append(step)
                group["steps"] = kept_steps
                if kept_steps:
                    kept_groups.append(group)
            category["groups"] = kept_groups


def _surfacing(records: list[dict], today: date) -> tuple[dict, dict]:
    by_date = sorted(records, key=lambda r: (r["iso"], r["id"]))
    by_weight = sorted(records, key=lambda r: (-r["weight"], r["id"]))
    hidden = sorted(records, key=lambda r: (r["weight"], r["iso"], r["id"]))
    then_targets = [
        ("去年今日", _previous_same_day_year(today)),
        ("上月今日", _previous_same_day_month(today)),
        ("7天前", today - timedelta(days=7)),
    ]
    then_groups = []
    then_entries = []
    for label, target_date in then_targets:
        matches = [
            r
            for r in records
            if r["iso"] == target_date.isoformat()
        ]
        matches.sort(key=lambda r: (-r["weight"], r["id"]))
        chosen = matches[:3]
        then_groups.append(
            {
                "label": label,
                "date": target_date.isoformat(),
                "records": chosen,
            }
        )
        then_entries.extend(chosen)
    used = {record["id"] for record in then_entries}
    heart_entries = _daily_pick(
        random.Random(today.isoformat() + ":heart"),
        by_weight,
        3,
        used,
        weighted=True,
    )
    used.update(record["id"] for record in heart_entries)
    hidden_entries = _daily_pick(
        random.Random(today.isoformat() + ":hidden"),
        hidden[:30],
        3,
        used,
    )

    def entry(record: dict, label: str, meta: str) -> dict:
        return {"memoryId": record["key"], "label": label, "meta": meta}

    then_memories = []
    for group in then_groups:
        for record in group["records"]:
            then_memories.append(entry(record, group["label"], record["display_date"]))
    heart_memories = []
    for record in heart_entries:
        tag = record["tags"][0] if record["tags"] else "记忆"
        heart_memories.append(
            entry(record, tag, f"关键词 · {tag} · {record['display_date']}")
        )
    hidden_memories = [
        entry(r, "很久没被翻开", r["display_date"]) for r in hidden_entries
    ]

    year_values = sorted({r["iso"][:4] for r in records if r["iso"]})
    year_label = (
        f"{year_values[0]} — {year_values[-1]}"
        if year_values
        else "记忆图书馆"
    )

    surfacing = {
        "then": {
            "id": "then",
            "title": "往期回顾",
            "en": "THEN & NOW",
            "char": "旧",
            "theme": "moss",
            "hint": "从前的一些日子",
            "aria": "往期回顾，从旧日子里抽出一本",
            "entries": then_memories,
            "footNote": "去年今日、上月今日与 7 天前，各取最多 3 条记忆。",
        },
        "heart": {
            "id": "heart",
            "title": "心动书单",
            "en": "HEART LIST",
            "char": "心",
            "theme": "clay",
            "hint": "按权重与关键词连接度挑出的心动记忆",
            "aria": "心动书单，按权重与关键词连接度挑出记忆",
            "entries": heart_memories,
            "footNote": "按权重与关键词连接度挑出的三段记忆。",
        },
        "hidden": {
            "id": "hidden",
            "title": "小众独家",
            "en": "HIDDEN GEMS",
            "char": "隐",
            "theme": "wine",
            "hint": "权重低、很久没被翻开的记忆",
            "aria": "小众独家，权重低又安静的旧记忆",
            "entries": hidden_memories,
            "footNote": "权重低、很久没被翻开的记忆。",
        },
    }

    def step(record: dict, prefix: str) -> dict:
        body = f"{prefix} · {record['display_date']}"
        if record["tags"]:
            body += " · " + " / ".join(record["tags"])
        return {"memoryId": record["key"], "title": record["title"], "body": body}

    then_steps = []
    then_book_groups = []
    for group in then_groups:
        group_steps = [step(record, group["label"]) for record in group["records"]]
        then_steps.extend(group_steps)
        then_book_groups.append(
            {
                "label": group["label"],
                "date": group["date"],
                "steps": group_steps,
            }
        )

    books = {
        "then": {
            "title": "往期回顾",
            "year": year_label,
            "description": "去年今日、上月今日与 7 天前，各取最多 3 条记忆。日期会替我们记住那些没来得及保存的页。",
            "steps": then_steps,
            "groups": then_book_groups,
            "prompt": "去年今日 / 上月今日 / 7天前，各最多 3 条记忆。",
        },
        "heart": {
            "title": "心动书单",
            "year": year_label,
            "description": "按权重与关键词连接度挑出的三段记忆。那些被反复想起的日子，会在这里排成一张小小的记忆网格。",
            "steps": [
                step(
                    r,
                    "关键词 · " + (r["tags"][0] if r["tags"] else "记忆"),
                )
                for r in heart_entries
            ],
            "prompt": "按权重与关键词连接度挑出的三段记忆。",
        },
        "hidden": {
            "title": "小众独家",
            "year": year_label,
            "description": "权重较低、很久没被翻开的记忆。它们不在最近的注意里，却一直安静地躺在书架上。",
            "steps": [step(r, "很久没被翻开") for r in hidden_entries],
            "prompt": "权重较低、很久没被翻开的记忆。",
        },
    }
    return surfacing, books


def build_prototype_payload(
    db: sqlite3.Connection,
    today: date | None = None,
    include_details: bool = True,
) -> dict:
    history_by_memory = _history_entries(db) if include_details else {}
    annotations_by_memory = build_annotations(db) if include_details else {}
    countdown_events = build_countdown_events(db)
    tags_by_memory: dict[int, list[str]] = {}
    for row in db.execute(
        """
        SELECT mt.memory_id, t.name
        FROM memory_tags mt JOIN tags t ON t.id = mt.tag_id
        ORDER BY mt.memory_id, t.name
        """
    ):
        tags_by_memory.setdefault(int(row["memory_id"]), []).append(row["name"])

    rows = db.execute(
        """
        SELECT * FROM memories
        WHERE deleted_at IS NULL AND status = 'approved'
        """
    ).fetchall()
    today = today or datetime.now(LOCAL_TZ).date()
    memories: dict[str, dict] = {}
    records: list[dict] = []
    for row in rows:
        ref = _source_ref(row)
        memory_id = int(row["id"])
        iso = (
            _iso_date(row["event_date"])
            or _iso_date(ref.get("source_date"))
            or _iso_date(row["created_at"])
        )
        display_date = _display_date(iso)
        theme = THEMES[(memory_id - 1) % len(THEMES)]
        covers = THEME_COVERS.get(theme) or ["memory-first.jpg"]
        cover = "assets/covers/" + covers[(memory_id - 1) % len(covers)]
        key = f"m{memory_id}"
        full_title = row["title"]
        full_en = str(ref.get("title_en") or "")
        short_title = str(ref.get("short_title") or full_title).strip()
        short_en = str(ref.get("short_title_en") or full_en).strip()
        memory = {
            "id": memory_id,
            "title": short_title,
            "fullTitle": full_title,
            "en": short_en,
            "fullEn": full_en,
            "cover": cover,
            "char": _title_char(short_title),
            "theme": theme,
            "date": display_date,
            "dateISO": iso,
            "tags": tags_by_memory.get(memory_id, []),
            "hasChatSource": bool(ref.get("source_message_ids")),
            "weight": row["weight"],
            "real": True,
        }
        if include_details:
            annotations = annotations_by_memory.get(memory_id, [])
            memory.update(
                {
                    "story": row["story"],
                    "notes": [
                        {
                            "author": item["author"],
                            "text": item["text"],
                            "sentenceIndex": item["sentenceIndex"],
                            "sentenceText": item["sentenceText"],
                        }
                        for item in annotations
                    ],
                    "annotations": annotations,
                    "history": history_by_memory.get(memory_id, []),
                }
            )
        memories[key] = memory
        records.append(
            {
                "id": memory_id,
                "key": key,
                "iso": iso,
                "display_date": display_date,
                "title": short_title,
                "weight": int(row["weight"] or 5),
                "view_count": int(row["view_count"] or 0),
                "search_count": int(row["search_count"] or 0),
                "feedback_score": int(row["feedback_score"] or 0),
                "tags": memory["tags"],
            }
        )
    activity_weights = apply_activity_weights(records)
    for record in records:
        info = activity_weights.get(int(record["id"]), {})
        memory = memories.get(record["key"])
        if memory:
            memory["effectiveWeight"] = info.get("effective_weight", record["weight"])
            memory["weightBoost"] = info.get("boost", 0.0)
            memory["viewCount"] = info.get("view_count", 0)
            memory["searchCount"] = info.get("search_count", 0)
            memory["feedbackScore"] = info.get("feedback_score", 0.0)
        record["weight"] = info.get("effective_weight", record["weight"])
    tag_graph = _build_tag_graph(records)
    _apply_tag_link_scores(records, tag_graph)
    snapshot = _load_surfacing_snapshot(db, today.isoformat())
    if snapshot:
        surfacing, books = snapshot
        _apply_surfacing_snapshot(surfacing, books, memories)
    else:
        surfacing, books = _surfacing(records, today)
        _save_surfacing_snapshot(db, today.isoformat(), surfacing, books)
    return {
        "TODAY": today.isoformat(),
        "PROFILES": build_profiles(db),
        "COUNTDOWN": countdown_events,
        "CHAT_STATS": _chat_stats(),
        "MEMORIES": memories,
        "TAG_GRAPH": tag_graph,
        "SURFACING": surfacing,
        "BOOKS": books,
        "REAL": True,
        "DETAILS": bool(include_details),
    }


def build_memory_search_index(db: sqlite3.Connection) -> dict[str, str]:
    """Return the full-text search blobs separately from the home summary."""
    tags_by_memory: dict[int, list[str]] = {}
    for row in db.execute(
        """
        SELECT mt.memory_id, t.name
        FROM memory_tags mt JOIN tags t ON t.id = mt.tag_id
        ORDER BY mt.memory_id, t.name
        """
    ):
        tags_by_memory.setdefault(int(row["memory_id"]), []).append(row["name"])
    index: dict[str, str] = {}
    rows = db.execute(
        """
        SELECT id, title, story, source_ref FROM memories
        WHERE deleted_at IS NULL AND status = 'approved'
        """
    ).fetchall()
    for row in rows:
        memory_id = int(row["id"])
        ref = _source_ref(row)
        full_title = str(row["title"] or "")
        full_en = str(ref.get("title_en") or "")
        short_title = str(ref.get("short_title") or full_title).strip()
        short_en = str(ref.get("short_title_en") or full_en).strip()
        story = str(row["story"] or "").replace("{{hl}}", "").replace("{{/hl}}", "")
        blob = " ".join(
            [
                short_title,
                full_title,
                short_en,
                full_en,
                " ".join(tags_by_memory.get(memory_id, [])),
                story,
            ]
        )
        index[f"m{memory_id}"] = blob.lower()
    return index


def _spine_lines(text: Any, max_chars: int = 10, max_lines: int = 5) -> list[str]:
    value = re.sub(r"\s+", " ", str(text or "").strip().upper())
    if not value:
        return [""]
    lines: list[str] = []
    current = ""
    for word in value.split(" "):
        while len(word) > max_chars:
            if current:
                lines.append(current)
                current = ""
            lines.append(word[: max_chars - 1] + "-")
            word = word[max_chars:]
        if not word:
            continue
        if not current:
            current = word
        elif len(current) + 1 + len(word) <= max_chars:
            current += " " + word
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines[:max_lines] or [""]


def _cn_spine_lines(text: Any, chars_per_line: int = 4) -> list[str]:
    value = re.sub(r"\s+", "", str(text or ""))
    if not value:
        return [""]
    return [value[i : i + chars_per_line] for i in range(0, len(value), chars_per_line)]


def build_shelf_books(
    db: sqlite3.Connection, include_admin: bool = False
) -> list[dict[str, Any]]:
    """Build the leather-bound volumes for the 3D home shelf."""
    styles = _shelf_styles()
    if len(styles) < 18:
        return []

    rows = db.execute(
        """
        SELECT id, title, event_date, weight, source_ref, story
        FROM memories
        WHERE deleted_at IS NULL AND status = 'approved'
        ORDER BY event_date DESC, id DESC
        LIMIT 6
        """
    ).fetchall()
    memories: list[dict[str, Any]] = []
    for row in rows:
        ref = _source_ref(row)
        short_title = str(ref.get("short_title") or row["title"]).strip()
        short_en = str(
            ref.get("short_title_en") or ref.get("title_en") or short_title
        ).strip()
        iso = _iso_date(row["event_date"]) or _iso_date(ref.get("source_date"))
        display_date = _display_date(iso)
        memories.append(
            {
                "id": int(row["id"]),
                "key": f"m{int(row['id'])}",
                "title": short_title,
                "title_en": short_en,
                "date": display_date,
                "weight": int(row["weight"] or 5),
                "story": str(row["story"] or ""),
            }
        )
    while len(memories) < 6:
        memories.append(
            {
                "id": 0,
                "key": "",
                "title": "空册",
                "title_en": "EMPTY VOLUME",
                "date": "",
                "weight": 1,
                "story": "",
            }
        )

    def nav(index: int, title: str, en_lines: list[str], keyword: str, target: str, sub: str, price: str) -> dict[str, Any]:
        style = dict(styles[index])
        style.update(
            {
                "t": title,
                "a": "记忆图书馆",
                "y": 1,
                "sub": sub,
                "sp": en_lines,
                "spa": [keyword],
                "price": price,
                "target": target,
                "memoryId": "",
                "line": sub,
                "blurb": sub,
                "bind": "",
                "coll": "",
                "prov": "",
                "ask": "",
            }
        )
        return style

    books: list[dict[str, Any]] = []
    books.append(
        nav(
            0,
            "倒计时",
            ["COUNT-", "DOWN"],
            "TIME",
            "countdown",
            "倒计时 · 日历与纪念日",
            "VOL. 01",
        )
    )
    books.append(
        nav(
            1,
            "记忆浮现",
            ["SUR-", "FACING"],
            "MEMORY",
            "surfacing",
            "三本记忆手册",
            "VOL. 02",
        )
    )
    books.append(
        nav(
            2,
            "记忆可视化",
            ["OUR", "FIGURES"],
            "FIGURES",
            "visualization",
            "聊天里的数字",
            "VOL. 03",
        )
    )
    books.append(
        nav(
            3,
            "记忆库",
            ["ARCHIVE"],
            "VOLUMES",
            "library",
            "全部记忆",
            "VOL. 04",
        )
    )

    books.append(
        nav(
            4,
            "聊天原文",
            ["CHAT", "LOG"],
            "CHAT",
            "chats",
            "微信聊天原文",
            "VOL. 05",
        )
    )

    for index, memory in enumerate(memories[:6], start=5):
        style = dict(styles[index])
        style.update(
            {
                "t": memory["title"],
                "a": "记忆",
                "y": memory["weight"],
                "sub": "记忆 · " + memory["date"],
                "sp": ["MEMORY"],
                "spa": _cn_spine_lines(memory["title"]),
                "price": memory["date"],
                "target": "memory",
                "memoryId": memory["key"],
                "line": memory["date"],
                "blurb": memory["story"],
                "bind": "",
                "coll": "",
                "prov": "",
                "ask": "",
            }
        )
        books.append(style)

    books.append(
        nav(
            17,
            "个人",
            ["READER"],
            "READER",
            "personal",
            "读者证",
            "VOL. 06",
        )
    )

    if include_admin:
        admin_style = styles[18] if len(styles) > 18 else styles[16]
        admin = dict(admin_style)
        admin.update(
            {
                "t": "馆长日志",
                "a": "记忆图书馆",
                "y": 1,
                "sub": "馆长日志 · 管理页面",
                "sp": ["CURATOR", "LOG"],
                "spa": ["馆长日志"],
                "price": "VOL. 07",
                "target": "admin",
                "memoryId": "",
                "line": "馆长日志",
                "blurb": "馆长日志入口",
                "bind": "",
                "coll": "",
                "prov": "",
                "ask": "",
            }
        )
        books.append(admin)

    def decor(index: int, title: str, spine: list[str], keyword: str) -> dict[str, Any]:
        style = dict(styles[index])
        style.update(
            {
                "t": title,
                "a": "馆藏",
                "y": 1,
                "sub": "馆藏补遗",
                "sp": spine,
                "spa": [keyword],
                "price": "MISC",
                "target": "decor",
                "memoryId": "",
                "line": "馆藏补遗",
                "blurb": "书架背景里的一本旧册。",
                "bind": "",
                "coll": "",
                "prov": "",
                "ask": "",
                "decor": True,
            }
        )
        return style

    # The partner shelf keeps a quiet decorative bay.  These volumes are
    # scenery only and never open or search.
    decor_books = [
        (11, "旧页", ["OLD", "PAGES"], "馆藏"),
        (12, "余墨", ["NOTES"], "补遗"),
        (13, "夜航", ["NIGHT", "READ"], "馆藏"),
        (14, "旁注", ["MARGIN"], "补遗"),
        (15, "留白", ["BLANK"], "馆藏"),
        (16, "补遗", ["ADDENDA"], "补遗"),
    ]
    if not include_admin:
        for index, title, spine, keyword in decor_books:
            books.append(decor(index, title, spine, keyword))
    return books
