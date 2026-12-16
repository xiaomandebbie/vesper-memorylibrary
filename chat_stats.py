"""Aggregate the private chat index for the visualization page."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone, timedelta
from pathlib import Path


LOCAL_TZ = timezone(timedelta(hours=8))
SESSION_GAP_SECONDS = 30 * 60


def _fmt_ts(value: int | str | None) -> str:
    try:
        timestamp = int(value or 0)
        if not timestamp:
            return ""
        return datetime.fromtimestamp(timestamp, LOCAL_TZ).strftime("%Y.%m.%d %H:%M")
    except (TypeError, ValueError):
        return ""


def build_chat_stats(chat_db: str | Path) -> dict:
    """Return all numbers used by the visualization view.

    The source is the generated chat index (chat.db), not the live WeChat
    database.  The values are intentionally available as a small JSON payload
    so the home page does not have to recompute them on every request.
    """
    path = Path(chat_db)
    if not path.exists():
        return {}
    con = sqlite3.connect(f"file:{path.resolve()}?mode=ro", uri=True, timeout=20)
    con.row_factory = sqlite3.Row
    try:
        totals = con.execute(
            """
            SELECT COUNT(*) AS total,
                   SUM(CASE WHEN message_type = 1 THEN 1 ELSE 0 END) AS text,
                   SUM(CASE WHEN role = 'owner' THEN 1 ELSE 0 END) AS owner,
                   SUM(CASE WHEN role = 'partner' THEN 1 ELSE 0 END) AS partner,
                   MIN(created_at) AS first_ts,
                   MAX(created_at) AS last_ts
            FROM chat_messages
            """
        ).fetchone()
        total = int(totals["total"] or 0)
        if not total:
            return {}

        hours = [0] * 24
        for row in con.execute(
            """
            SELECT CAST(strftime('%H', created_at, 'unixepoch', '+8 hours') AS INTEGER) AS hour,
                   COUNT(*) AS n
            FROM chat_messages
            GROUP BY hour
            """
        ):
            hours[int(row["hour"])] = int(row["n"])

        monthly_rows = con.execute(
            """
            SELECT strftime('%Y-%m', created_at, 'unixepoch', '+8 hours') AS month,
                   COUNT(*) AS n
            FROM chat_messages
            GROUP BY month
            ORDER BY month
            """
        ).fetchall()
        monthly = [[row["month"], int(row["n"])] for row in monthly_rows]

        type_counts: dict[int, int] = {}
        for row in con.execute(
            "SELECT message_type, COUNT(*) AS n FROM chat_messages GROUP BY message_type"
        ):
            type_counts[int(row["message_type"])] = int(row["n"])
        text_count = type_counts.get(1, int(totals["text"] or 0))
        sticker_count = type_counts.get(47, 0)
        image_count = type_counts.get(3, 0)
        other_count = total - text_count - sticker_count - image_count
        types = [
            {"label": "文本", "value": text_count, "color": "#c7a36b"},
            {"label": "表情/贴纸", "value": sticker_count, "color": "#87966c"},
            {"label": "图片", "value": image_count, "color": "#b56546"},
            {"label": "其他", "value": other_count, "color": "#636e74"},
        ]

        sessions = 0
        first_started = {"owner": 0, "partner": 0}
        previous_ts: int | None = None
        first_role = ""
        for row in con.execute(
            "SELECT created_at, role FROM chat_messages ORDER BY created_at, id"
        ):
            current_ts = int(row["created_at"] or 0)
            role = str(row["role"] or "")
            if previous_ts is None or current_ts - previous_ts > SESSION_GAP_SECONDS:
                sessions += 1
                first_role = role
                if role in first_started:
                    first_started[role] += 1
            previous_ts = current_ts

        peak_hour = max(range(24), key=lambda hour: hours[hour])
        peak_month = max(monthly, key=lambda item: item[1]) if monthly else ["", 0]
        first_ts = int(totals["first_ts"] or 0)
        last_ts = int(totals["last_ts"] or 0)
        first_date = datetime.fromtimestamp(first_ts, LOCAL_TZ).date()
        last_date = datetime.fromtimestamp(last_ts, LOCAL_TZ).date()
        span_days = (last_date - first_date).days + 1 if first_ts and last_ts else 0
        return {
            "total": total,
            "text": int(totals["text"] or 0),
            "days": span_days,
            "firstAt": _fmt_ts(totals["first_ts"]),
            "lastAt": _fmt_ts(totals["last_ts"]),
            "ownerMessages": int(totals["owner"] or 0),
            "partnerMessages": int(totals["partner"] or 0),
            "firstStartedByOwner": first_started["owner"],
            "firstStartedByPartner": first_started["partner"],
            "sessions": sessions,
            "hours": hours,
            "monthly": monthly,
            "types": types,
            "peakHour": peak_hour,
            "peakMonth": peak_month[0],
            "peakMonthCount": peak_month[1],
            "source": "chat.db",
        }
    finally:
        con.close()
