#!/usr/bin/env python3
"""Extract one memory-extraction batch per active chat day.

The output is a directory of JSON files (one per day) containing raw model
results and validated candidate memories.  It does not modify memory.db; a
separate review/import step should decide what becomes a real memory.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import random
import re
import sqlite3
import sys
import time
import urllib.error
import urllib.request
from collections import defaultdict
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any


LOCAL_TZ = timezone(timedelta(hours=8))
BASE_DIR = Path(__file__).resolve().parents[1]
DEFAULT_DB = BASE_DIR / "data" / "chat.db"
DEFAULT_OUT = BASE_DIR / "data" / "memory_candidates"
DEFAULT_MODEL = "Qwen/Qwen3-8B"
SYSTEM_PROMPT = (
    "你负责从真实微信聊天中整理一对伴侣的共同记忆。"
    "只依据聊天原文，不编造、不润色事实、不添加聊天中没有提到的细节。"
    "描述人物时保持聊天中的称呼，不要补写性别、身份等未经确认的信息。"
)
PHONE_RE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")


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


def redact(text: str) -> str:
    text = PHONE_RE.sub("[手机号]", text)
    return EMAIL_RE.sub("[邮箱]", text)


def daily_messages(chat_db: Path) -> dict[str, list[sqlite3.Row]]:
    con = sqlite3.connect(f"file:{chat_db.resolve()}?mode=ro", uri=True, timeout=20)
    con.row_factory = sqlite3.Row
    days: dict[str, list[sqlite3.Row]] = defaultdict(list)
    for row in con.execute(
        """
        SELECT id, created_at, created_iso, role, content
        FROM chat_messages
        WHERE message_type = 1
        ORDER BY created_at, id
        """
    ):
        day = datetime.fromtimestamp(row["created_at"], LOCAL_TZ).date().isoformat()
        days[day].append(row)
    con.close()
    return dict(days)


def labels_for(chat_db: Path) -> dict[str, str]:
    con = sqlite3.connect(f"file:{chat_db.resolve()}?mode=ro", uri=True, timeout=20)
    meta = dict(con.execute("SELECT key, value FROM chat_meta").fetchall())
    con.close()
    return {
        "owner": meta.get("owner_label", "读者甲"),
        "partner": meta.get("partner_label", "读者乙"),
    }


def prompt_for(day: str, messages: list[sqlite3.Row], labels: dict[str, str]) -> str:
    lines = []
    for row in messages:
        dt = datetime.fromtimestamp(row["created_at"], LOCAL_TZ)
        sender = labels.get(row["role"], row["role"])
        lines.append(f'[#{row["id"]}] {dt:%H:%M} {sender}：{redact(row["content"])}')
    return f"""日期：{day}
说话人显示名：{labels["owner"]}、{labels["partner"]}。叙述里请用“我们”“{labels["owner"]}”“{labels["partner"]}”，不要写 owner/partner。

聊天记录：
{chr(10).join(lines)}

请提取这一天里所有真正值得长期记住的记忆。每条必须锚定一个具体的事件、时刻、共同经历或情绪转折，不要泛泛概括。
提取标准：
- 优先：第一次、见面/分开、约定与计划、礼物、旅行、生病与照顾、争吵与和好、生日/节日/纪念日、重要决定、长期心情变化、共同完成的特别事情。
- 排除：普通问候、日常琐事、单纯玩笑/调侃、考试复习/游戏/工作安排，除非它们构成了明确的重要事件或情绪转折。
- 一条只讲一个事件；同一件事合并；不要流水账。
- 标题要具体，不要用“互相调侃”“表达思念”这类空泛标题。
- story 只能写聊天中出现的事实，2到4句；不确定的日期/地点不要补。
- 不要推测人物性别、身份或未在聊天中出现的信息。
- source_excerpt 必须是聊天记录中的一句原文（可截短）；source_message_ids 返回支撑该事件的数字消息ID。
返回严格 JSON 对象，不要解释：
{{"memories":[{{"title":"具体标题","title_en":"English title","event_date":"{day}","story":"故事","tags":["2到5个短标签"],"weight":1到10的整数,"source_excerpt":"原话","source_message_ids":[数字]}}]}}
如果这一天没有值得长期记住的内容，返回 {{"memories":[]}}。
"""


def normalize_text(value: str) -> str:
    return re.sub(r"\s+", "", value or "")


def parse_json_object(content: str) -> dict[str, Any]:
    s = (content or "").strip()
    s = re.sub(r"^```(?:json)?\s*", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\s*```\s*$", "", s)
    s = s.rstrip()
    candidates = [s, s + "}", s + "]}", s + "}]}", s + "}]}}"]
    for candidate in candidates:
        try:
            value = json.loads(candidate)
            if isinstance(value, dict):
                return value
        except json.JSONDecodeError:
            pass
    start = s.find("{")
    if start >= 0:
        try:
            value, _ = json.JSONDecoder().raw_decode(s[start:])
            if isinstance(value, dict):
                return value
        except json.JSONDecodeError:
            pass
    raise ValueError("Model did not return a JSON object")


def call_model(
    api_key: str,
    base_url: str,
    model: str,
    prompt: str,
    *,
    max_tokens: int = 4000,
) -> tuple[str, dict]:
    payload: dict[str, Any] = {
        "model": model,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ],
        "max_tokens": max_tokens,
        "temperature": 0.2,
        "stream": False,
        "response_format": {"type": "json_object"},
    }
    if model.startswith("Qwen/Qwen3"):
        payload["enable_thinking"] = False
    req = urllib.request.Request(
        base_url.rstrip("/") + "/chat/completions",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Authorization": "Bearer " + api_key,
            "Content-Type": "application/json",
        },
        method="POST",
    )
    for attempt in range(5):
        try:
            with urllib.request.urlopen(req, timeout=180) as response:
                data = json.loads(response.read().decode("utf-8"))
            content = data["choices"][0]["message"].get("content") or ""
            return content, data
        except urllib.error.HTTPError as exc:
            if exc.code not in {429, 500, 502, 503, 504} or attempt == 4:
                raise
            retry_after = None
            if exc.headers:
                try:
                    retry_after = float(exc.headers.get("Retry-After", ""))
                except (TypeError, ValueError):
                    retry_after = None
            if exc.code == 429:
                delay = 70.0
                if retry_after is not None:
                    delay = max(delay, min(300.0, retry_after))
            else:
                delay = min(60.0, 4.0 * (2 ** attempt))
                if retry_after is not None:
                    delay = max(delay, min(180.0, retry_after))
            time.sleep(delay + random.uniform(0, 1.0))
        except (urllib.error.URLError, TimeoutError):
            if attempt == 4:
                raise
            time.sleep(min(60.0, 4.0 * (2 ** attempt)) + random.uniform(0, 1.0))
    raise RuntimeError("unreachable")


def normalize_candidate(
    candidate: dict[str, Any],
    *,
    day: str,
    labels: dict[str, str],
    day_ids: set[int],
    excerpt_pool: str,
) -> dict[str, Any] | None:
    title = re.sub(r"\s+", " ", str(candidate.get("title") or "")).strip()
    story = re.sub(r"\s+", " ", str(candidate.get("story") or "")).strip()
    if not title or not story:
        return None
    replacements = {
        r"\bowner\b": labels["owner"],
        r"\bpartner\b": labels["partner"],
    }
    for pattern, replacement in replacements.items():
        title = re.sub(pattern, replacement, title, flags=re.IGNORECASE)
        story = re.sub(pattern, replacement, story, flags=re.IGNORECASE)
    if len(title) > 120 or len(story) > 1200:
        return None

    raw_ids = candidate.get("source_message_ids") or []
    ids: list[int] = []
    if isinstance(raw_ids, list):
        for raw_id in raw_ids:
            try:
                value = int(raw_id)
            except (TypeError, ValueError):
                continue
            if value in day_ids and value not in ids:
                ids.append(value)

    excerpt = re.sub(r"\s+", " ", str(candidate.get("source_excerpt") or "")).strip()
    excerpt_verified = bool(excerpt) and normalize_text(excerpt) in excerpt_pool
    if not ids and excerpt_verified:
        # Let the excerpt recover provenance when the model forgot the IDs.
        ids = [
            int(message_id)
            for message_id in day_ids
            if normalize_text(excerpt) in normalize_text(
                candidate.get("_message_texts", {}).get(message_id, "")
            )
        ]
    if not ids:
        return None

    try:
        weight = int(candidate.get("weight") or 5)
    except (TypeError, ValueError):
        weight = 5
    weight = max(1, min(10, weight))

    tags = candidate.get("tags") or []
    if not isinstance(tags, list):
        tags = []
    tags = [str(tag).strip()[:30] for tag in tags if str(tag).strip()][:5]

    event_date = str(candidate.get("event_date") or "").strip()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", event_date):
        event_date = day

    return {
        "title": title,
        "title_en": str(candidate.get("title_en") or "").strip()[:160],
        "event_date": event_date,
        "source_date": day,
        "story": story,
        "tags": tags,
        "weight": weight,
        "source_excerpt": excerpt[:500],
        "source_excerpt_verified": excerpt_verified,
        "source_message_ids": ids,
    }


def extract_day(
    day: str,
    messages: list[sqlite3.Row],
    labels: dict[str, str],
    *,
    api_key: str,
    base_url: str,
    model: str,
    output_dir: Path,
    force: bool,
) -> tuple[str, int | None, str]:
    output_path = output_dir / f"{day}.json"
    if output_path.exists() and not force:
        try:
            existing = json.loads(output_path.read_text(encoding="utf-8"))
            return day, existing.get("candidate_count"), "skipped"
        except Exception:
            pass

    if not messages:
        result = {"date": day, "model": model, "candidate_count": 0, "candidates": []}
        output_path.write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return day, 0, "empty"

    try:
        content, data = call_model(
            api_key, base_url, model, prompt_for(day, messages, labels)
        )
        parsed = parse_json_object(content)
        raw_memories = parsed.get("memories") or []
        if not isinstance(raw_memories, list):
            raise ValueError("memories was not a list")
        day_ids = {int(row["id"]) for row in messages}
        message_texts = {int(row["id"]): row["content"] for row in messages}
        excerpt_pool = "\n".join(normalize_text(row["content"]) for row in messages)
        candidates = []
        for raw in raw_memories:
            if not isinstance(raw, dict):
                continue
            raw = dict(raw)
            raw["_message_texts"] = message_texts
            normalized = normalize_candidate(
                raw,
                day=day,
                labels=labels,
                day_ids=day_ids,
                excerpt_pool=excerpt_pool,
            )
            if normalized:
                candidates.append(normalized)

        # Drop exact/near-duplicate titles within the day.
        unique = {}
        for candidate in candidates:
            key = normalize_text(candidate["title"]).lower()
            if key not in unique:
                unique[key] = candidate
        candidates = list(unique.values())

        usage = data.get("usage", {})
        finish_reason = data["choices"][0].get("finish_reason")
        result = {
            "date": day,
            "model": model,
            "message_count": len(messages),
            "usage": usage,
            "finish_reason": finish_reason,
            "candidate_count": len(candidates),
            "candidates": candidates,
        }
        output_path.write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        try:
            (output_dir / f"{day}.error.json").unlink()
        except FileNotFoundError:
            pass
        return day, len(candidates), "ok"
    except Exception as exc:
        error_path = output_dir / f"{day}.error.json"
        error_path.write_text(
            json.dumps(
                {"date": day, "error": f"{type(exc).__name__}: {exc}"},
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        return day, None, f"error: {type(exc).__name__}: {exc}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chat-db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--start", default="")
    parser.add_argument("--end", default="")
    parser.add_argument("--force", action="store_true")
    parser.add_argument(
        "--only-changed",
        action="store_true",
        help="re-extract only days whose message count differs from the saved candidate file",
    )
    args = parser.parse_args(argv)

    load_env_file(BASE_DIR / ".env")
    api_key = os.getenv("SILICONFLOW_API_KEY", "").strip()
    base_url = os.getenv("SILICONFLOW_BASE_URL", "https://api.siliconflow.cn/v1")
    if not api_key:
            raise SystemExit("SILICONFLOW_API_KEY is not configured in .env")
    if not args.chat_db.exists():
        raise SystemExit(f"Chat database not found: {args.chat_db}")

    days = daily_messages(args.chat_db)
    labels = labels_for(args.chat_db)
    selected = [
        day
        for day in sorted(days)
        if (not args.start or day >= args.start) and (not args.end or day <= args.end)
    ]
    if args.limit:
        selected = selected[: args.limit]
    args.output.mkdir(parents=True, exist_ok=True)

    jobs: list[tuple[str, bool]] = []
    for day in selected:
        output_path = args.output / f"{day}.json"
        force_day = args.force
        if args.only_changed and not args.force and output_path.exists():
            try:
                previous = json.loads(output_path.read_text(encoding="utf-8"))
                previous_count = int(previous.get("message_count") or 0)
            except (OSError, ValueError, TypeError, json.JSONDecodeError):
                previous_count = -1
            if previous_count == len(days[day]):
                continue
            force_day = True
        jobs.append((day, force_day))
    print(
        f"model={args.model} days={len(jobs)}/{len(selected)} workers={args.workers} "
        f"messages={sum(len(days[day]) for day, _ in jobs)} "
        f"only_changed={args.only_changed}",
        flush=True,
    )
    done = 0
    candidates = 0
    errors = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {
            pool.submit(
                extract_day,
                day,
                days[day],
                labels,
                api_key=api_key,
                base_url=base_url,
                model=args.model,
                output_dir=args.output,
                force=force_day,
            ): day
            for day, force_day in jobs
        }
        for future in concurrent.futures.as_completed(futures):
            day, count, status = future.result()
            done += 1
            if count is not None:
                candidates += count
            if status.startswith("error"):
                errors += 1
            print(f"[{done}/{len(jobs)}] {day} {status} ({count})", flush=True)
    print(f"finished days={done} candidates={candidates} errors={errors}", flush=True)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
