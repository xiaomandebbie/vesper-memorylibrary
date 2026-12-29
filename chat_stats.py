"""Aggregate the private chat index for the visualization page."""
from __future__ import annotations

import sqlite3
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone, timedelta
from pathlib import Path


LOCAL_TZ = timezone(timedelta(hours=8))
SESSION_GAP_SECONDS = 30 * 60
YEAR_KEYWORD_LIMIT = 20
YEAR_KEYWORD_STOPWORDS = frozenset(
    """
    我们 你们 他们 她们 它们 自己 这个 那个 这些 那些 这里 那里 这样 那样 这么 那么
    什么 怎么 为什么 哪里 哪儿 谁 多少 几个 一点 一下 一会儿 一些 一直 一定 一起
    然后 但是 可是 不过 因为 所以 如果 虽然 而且 或者 还是 就是 只是 已经 刚才 现在
    今天 明天 昨天 时候 马上 可能 应该 真的 好像 感觉 觉得 知道 可以 不要 不会 不能
    不是 没有 有没有 是不是 怎么办 怎么回事 什么的 好的 好吧 行吧 没事 没关系 谢谢
    对不起 辛苦 哈哈哈 哈哈哈哈 嘿嘿 呵呵 嗯嗯 是呀 对呀 好呀 好的呢 不行 不说 不想
    不像 还有 有点 看看 干什么 怎么样 怎么啦 怎么了 怎么这么 这么点 这么多 那么点
    那么多 晚上 好好 一会 之前 一个 确实 居然 啧啧 一般 当时 早上 中午 下午 夜里
    凌晨 周末 今年 明年 去年 最近 以后 以前 刚刚 东西 事情 时间 地方 样子 想想 说说
    聊聊 问问 试试 必须 肯定 其实 反正 当然 果然 竟然 似乎 因为 所以 但是 不过 然后
    而且 或者 还是 就是 只是 如果 虽然 不用 没 我 你 他 她 它 这 那
    """.split()
)
YEAR_KEYWORD_SKIP_RE = re.compile(
    r"[\d\s\(\)（）\[\]【】{}<>《》「」『』、，。,.!！?？:：;；\"“”'‘’~～·\-—/\\|@#$%^&*_+=\u3000]"
)
YEAR_KEYWORD_REPEAT_RE = re.compile(r"^(哈|呵|嘿|嘻|嗯|啊|哦|额|呃|呀|吧|嘛|哇|呜|咦|哎|唉|啧)+$")
YEAR_KEYWORD_CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def _fmt_ts(value: int | str | None) -> str:
    try:
        timestamp = int(value or 0)
        if not timestamp:
            return ""
        return datetime.fromtimestamp(timestamp, LOCAL_TZ).strftime("%Y.%m.%d %H:%M")
    except (TypeError, ValueError):
        return ""


def _year_keywords(con: sqlite3.Connection) -> list[dict]:
    """Return the most distinctive chat words for each calendar year."""
    try:
        import jieba
        import jieba.analyse
    except Exception:
        return []

    counts: dict[str, Counter[str]] = defaultdict(Counter)
    messages: Counter[str] = Counter()
    totals: Counter[str] = Counter()
    for content, created_at in con.execute(
        """
        SELECT content, created_at
        FROM chat_messages
        WHERE message_type = 1 AND length(content) > 0
        """
    ):
        text = str(content or "")
        if not text:
            continue
        year = str(datetime.fromtimestamp(int(created_at or 0), LOCAL_TZ).year)
        messages[year] += 1
        for raw in jieba.cut(text, cut_all=False):
            word = str(raw or "").strip().lower()
            if len(word) < 2 or len(word) > 16:
                continue
            if word in YEAR_KEYWORD_STOPWORDS:
                continue
            if not YEAR_KEYWORD_CJK_RE.search(word):
                continue
            if YEAR_KEYWORD_SKIP_RE.search(word) or YEAR_KEYWORD_REPEAT_RE.match(word):
                continue
            counts[year][word] += 1
            totals[year] += 1

    if not counts:
        return []
    tfidf = getattr(jieba.analyse, "default_tfidf", None)
    result: list[dict] = []
    for year in sorted(counts, reverse=True):
        total = max(1, totals[year])
        ranked = sorted(
            counts[year].items(),
            key=lambda item: (
                -(item[1] * (tfidf.idf_freq.get(item[0], tfidf.median_idf) if tfidf else 1) / total),
                -item[1],
                item[0],
            ),
        )
        result.append(
            {
                "year": year,
                "messages": int(messages[year]),
                "keywords": [
                    {"word": word, "count": int(count)}
                    for word, count in ranked[:YEAR_KEYWORD_LIMIT]
                ],
            }
        )
    return result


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
            "yearKeywords": _year_keywords(con),
            "source": "chat.db",
        }
    finally:
        con.close()
