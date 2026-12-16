#!/usr/bin/env python3
"""Add short cover titles to chat-derived memories.

The full, descriptive title stays in memories.title.  A compact Chinese title
(<= 8 visible characters) and a short English subtitle are stored in
source_ref as short_title / short_title_en for use on book covers and cards.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import re
import sqlite3
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any


BASE_DIR = Path(__file__).resolve().parents[1]
DEFAULT_DB = BASE_DIR / "data" / "memory.db"
DEFAULT_MODEL = "deepseek-ai/DeepSeek-V3.2"
PUNCTUATION_RE = re.compile(r"[\s，。、“”‘’；;：:！!？?,.<>《》〈〉（）()\[\]【】{}|/\\~`^_\-—–·…\"']+")


def load_env_file(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        if key.strip() and key.strip() not in os.environ:
            os.environ[key.strip()] = value.strip().strip('"').strip("'")


def compact_zh(value: str) -> str:
    return PUNCTUATION_RE.sub("", value or "")


def clean_en(value: str) -> str:
    text = re.sub(r"\s+", " ", (value or "").strip()).strip("\"'")
    text = text.rstrip(".!?。！？")
    return text


def valid_zh(value: str, full_original: str | None = None) -> bool:
    text = compact_zh(value)
    if not (2 <= len(text) <= 8):
        return False
    if text.startswith(("共同回忆", "关于", "一次", "记忆")):
        return False
    if text[-1] in "的得地了着过和与及或但而因把被让给对为在于从向到是有不还也就都又再才只":
        return False
    if full_original and len(full_original) > 8 and full_original.startswith(text):
        return False
    return True


def valid_en(value: str) -> bool:
    text = clean_en(value)
    if re.search(r"[\u4e00-\u9fff]", text):
        return False
    return bool(text) and len(text) <= 36 and 1 <= len(text.split()) <= 5


def read_ref(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        value = json.loads(raw)
    except Exception:
        return {}
    return value if isinstance(value, dict) else {}


def parse_json_object(content: str) -> dict[str, Any]:
    s = (content or "").strip()
    s = re.sub(r"^```(?:json)?\s*", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\s*```\s*$", "", s)
    for candidate in [s, s + "}", s + "]}", s + "}]}", s + "}]}}"]:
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
    raise ValueError("No JSON object returned")


def call_model(
    api_key: str, base_url: str, model: str, items: list[dict], *, tight: bool = False
) -> dict[int, dict]:
    if tight:
        prompt = (
            "请重新为下面每条记忆写一个更短的中文书名。\n"
            "中文 short：只能4到6个可见字符，绝不超过6个；省略“读者甲/读者乙”等人名；"
            "必须是完整语义，不能是原标题的截断，不能以虚词收尾，不能有标点。\n"
            "如果必须用代词，保持中性，不要臆测性别。\n"
            "英文 short_en：纯英文，2到4个单词，不超过30个字符，不要中文；即使原英文为空也要意译。\n"
            "只依据标题和故事，不新增事实。返回严格 JSON："
            '{"items":[{"id":数字,"short":"...","short_en":"..."}]}\n\n'
            "待处理：\n"
            + json.dumps(items, ensure_ascii=False)
        )
    else:
        prompt = (
            "你是中文图书编辑。请把下面这些记忆的标题浓缩成书封标题，只依据给出的信息，不新增事实。\n"
            "中文 short：4到8个可见字符（汉字、数字、拉丁字母都计入），去掉标点和空格；"
            "必须是一个语义完整、能独立当书名的小标题，优先写清楚事件的核心（发生了什么事/两个人的关键动作或情绪）；"
            "如果“读者甲/读者乙”等人名占掉了事件空间，可以省略人名，优先保留事件和情绪，不要把人物称呼和事件硬塞在一起；"
            "不要机械截取原标题前几个字，不要以“的、了、着、过、和、与、在、把、被、对、为、而、因”等不完整虚词收尾，"
            "不要用“共同回忆、关于、一次、记忆”开头，不要生造细节，不要加引号或句号。"
            "如果标题里用到代词，保持中性，不要臆测性别。"
            "如果实在难以归纳，宁可写短一点的完整词组（例如4到6字），不要把原标题截断成不通顺的8字。\n"
            "英文 short_en：必须是纯英文，2到5个英文单词，最多36个字符，不要句号；"
            "即使原标题英文为空，也要根据中文标题意译成英文，绝不能输出中文。如果原标题英文已经符合要求，可以原样返回。\n"
            "返回严格 JSON 对象，不要解释："
            '{"items":[{"id":数字,"short":"中文短标题","short_en":"English short title"}]}\n\n'
            "待处理：\n"
            + json.dumps(items, ensure_ascii=False)
        )
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": 3000,
        "temperature": 0.3,
        "stream": False,
        "response_format": {"type": "json_object"},
    }
    request = urllib.request.Request(
        base_url.rstrip("/") + "/chat/completions",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Authorization": "Bearer " + api_key,
            "Content-Type": "application/json",
        },
        method="POST",
    )
    for attempt in range(4):
        try:
            with urllib.request.urlopen(request, timeout=180) as response:
                data = json.loads(response.read().decode("utf-8"))
            content = data["choices"][0]["message"].get("content") or ""
            parsed = parse_json_object(content)
            output: dict[int, dict] = {}
            for item in parsed.get("items") or []:
                if not isinstance(item, dict):
                    continue
                try:
                    item_id = int(item.get("id"))
                except (TypeError, ValueError):
                    continue
                output[item_id] = {
                    "short": str(item.get("short") or "").strip(),
                    "short_en": str(item.get("short_en") or "").strip(),
                }
            return output
        except urllib.error.HTTPError as exc:
            if exc.code not in {429, 500, 502, 503, 504} or attempt == 3:
                raise
            time.sleep(2.0 * (attempt + 1))
        except (urllib.error.URLError, TimeoutError):
            if attempt == 3:
                raise
            time.sleep(2.0 * (attempt + 1))
    raise RuntimeError("unreachable")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--memory-db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--batch-size", type=int, default=20)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    load_env_file(BASE_DIR / ".env")
    api_key = os.getenv("SILICONFLOW_API_KEY", "").strip()
    base_url = os.getenv("SILICONFLOW_BASE_URL", "https://api.siliconflow.cn/v1")
    if not api_key:
        raise SystemExit("SILICONFLOW_API_KEY is not configured")
    if not args.memory_db.exists():
        raise SystemExit(f"Memory database not found: {args.memory_db}")

    con = sqlite3.connect(args.memory_db)
    con.row_factory = sqlite3.Row
    rows = con.execute(
        """
        SELECT id, title, story, source_ref FROM memories
        WHERE deleted_at IS NULL
        ORDER BY id
        """
    ).fetchall()
    rows = rows[: args.limit] if args.limit else rows

    todo: list[dict] = []
    originals: dict[int, dict] = {}
    for row in rows:
        ref = read_ref(row["source_ref"])
        title = str(row["title"] or "").strip()
        title_en = str(ref.get("title_en") or "").strip()
        zh_original = compact_zh(title)
        en_original = clean_en(title_en)
        zh_already_good = 2 <= len(zh_original) <= 8
        en_already_good = valid_en(en_original)
        existing_zh = str(ref.get("short_title") or "").strip()
        existing_en = str(ref.get("short_title_en") or "").strip()
        if (
            not args.force
            and valid_zh(existing_zh, zh_original)
            and valid_en(existing_en)
        ):
            continue
        originals[int(row["id"])] = {
            "title": title,
            "title_en": title_en,
            "zh_original": zh_original,
            "en_original": en_original,
            "zh_already_good": zh_already_good,
            "en_already_good": en_already_good,
        }
        todo.append(
            {
                "id": int(row["id"]),
                "title": title[:160],
                "title_en": title_en[:180],
                "story": str(row["story"] or "")[:220],
            }
        )

    print(f"rows={len(rows)} to_shorten={len(todo)}", flush=True)
    if not todo:
        con.close()
        return 0

    batches = [todo[i : i + args.batch_size] for i in range(0, len(todo), args.batch_size)]
    results: dict[int, dict] = {}
    failures: list[dict] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {
            pool.submit(call_model, api_key, base_url, args.model, batch): batch
            for batch in batches
        }
        done = 0
        for future in concurrent.futures.as_completed(futures):
            batch = futures[future]
            done += 1
            try:
                results.update(future.result())
            except Exception as exc:
                print(f"batch {done}/{len(batches)} failed: {type(exc).__name__}: {exc}", flush=True)
                failures.extend(batch)
            if done % 10 == 0 or done == len(batches):
                print(f"batches {done}/{len(batches)}", flush=True)

    unresolved: list[dict] = []
    for item in todo:
        item_id = item["id"]
        original = originals[item_id]
        result = results.get(item_id, {})
        short_zh = compact_zh(result.get("short", "")) if result else ""
        short_en = clean_en(result.get("short_en", "")) if result else ""
        if original["zh_already_good"]:
            short_zh = original["zh_original"]
        if original["en_already_good"]:
            short_en = original["en_original"]
        if not valid_zh(short_zh, original["zh_original"]) or not valid_en(short_en):
            unresolved.append(item)
            continue
        results[item_id] = {"short": short_zh, "short_en": short_en}

    if unresolved:
        initial_results = {
            item["id"]: dict(results.get(item["id"], {})) for item in unresolved
        }
        retry_results: dict[int, dict] = {}
        retry_batches = [
            unresolved[i : i + max(4, args.batch_size // 2)]
            for i in range(0, len(unresolved), max(4, args.batch_size // 2))
        ]
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
            futures = {
                pool.submit(call_model, api_key, base_url, args.model, batch): batch
                for batch in retry_batches
            }
            for future in concurrent.futures.as_completed(futures):
                batch = futures[future]
                try:
                    retry_results.update(future.result())
                except Exception:
                    failures.extend(batch)
        still_missing = []
        for item in unresolved:
            item_id = item["id"]
            original = originals[item_id]
            initial = initial_results.get(item_id, {})
            retried = retry_results.get(item_id, {})
            initial_zh = compact_zh(initial.get("short", ""))
            initial_en = clean_en(initial.get("short_en", ""))
            retried_zh = compact_zh(retried.get("short", ""))
            retried_en = clean_en(retried.get("short_en", ""))
            if original["zh_already_good"]:
                short_zh = original["zh_original"]
            elif valid_zh(initial_zh, original["zh_original"]):
                short_zh = initial_zh
            elif valid_zh(retried_zh, original["zh_original"]):
                short_zh = retried_zh
            else:
                short_zh = ""
            if original["en_already_good"]:
                short_en = original["en_original"]
            elif valid_en(initial_en):
                short_en = initial_en
            elif valid_en(retried_en):
                short_en = retried_en
            else:
                short_en = ""
            if valid_zh(short_zh, original["zh_original"]) and valid_en(short_en):
                results[item_id] = {"short": short_zh, "short_en": short_en}
            else:
                still_missing.append(item_id)
    else:
        still_missing = []

    if still_missing:
        tight_items = [
            next(item for item in todo if item["id"] == item_id) for item_id in still_missing
        ]
        tight_batches = [
            tight_items[i : i + max(4, args.batch_size // 2)]
            for i in range(0, len(tight_items), max(4, args.batch_size // 2))
        ]
        tight_results: dict[int, dict] = {}
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
            futures = {
                pool.submit(call_model, api_key, base_url, args.model, batch, tight=True): batch
                for batch in tight_batches
            }
            for future in concurrent.futures.as_completed(futures):
                batch = futures[future]
                try:
                    tight_results.update(future.result())
                except Exception:
                    failures.extend(batch)
        remaining = []
        for item_id in still_missing:
            original = originals[item_id]
            current = results.get(item_id, {})
            tight = tight_results.get(item_id, {})
            short_zh = compact_zh(current.get("short", ""))
            short_en = clean_en(current.get("short_en", ""))
            if not valid_zh(short_zh, original["zh_original"]):
                candidate = compact_zh(tight.get("short", ""))
                if valid_zh(candidate, original["zh_original"]):
                    short_zh = candidate
            if not valid_en(short_en):
                candidate = clean_en(tight.get("short_en", ""))
                if valid_en(candidate):
                    short_en = candidate
            if valid_zh(short_zh, original["zh_original"]) and valid_en(short_en):
                results[item_id] = {"short": short_zh, "short_en": short_en}
            else:
                remaining.append(item_id)
        still_missing = remaining

    final: dict[int, dict] = {}
    for item in todo:
        item_id = item["id"]
        original = originals[item_id]
        result = results.get(item_id, {})
        short_zh = compact_zh(result.get("short", "")) if result else ""
        short_en = clean_en(result.get("short_en", "")) if result else ""
        if original["zh_already_good"]:
            short_zh = original["zh_original"]
        if original["en_already_good"]:
            short_en = original["en_original"]
        if not valid_zh(short_zh, original["zh_original"]):
            short_zh = original["zh_original"][:8] or original["title"][:8]
        if not short_en:
            words = original["en_original"].split()
            short_en = " ".join(words[:4])[:36].rstrip()
        if not short_en and original["title_en"]:
            short_en = original["title_en"][:36].strip()
        final[item_id] = {"short": short_zh, "short_en": short_en}

    print(
        f"resolved={len(results)} missing={len(still_missing)} "
        f"fallback_zh={sum(1 for v in final.values() if v['short'] == '')}",
        flush=True,
    )
    if args.dry_run:
        for item_id in sorted(final)[:10]:
            original = originals[item_id]
            print(item_id, ascii(original["title"]), "->", ascii(final[item_id]["short"]), "|", ascii(final[item_id]["short_en"]))
        con.close()
        return 0

    updates = 0
    for item_id, value in final.items():
        row = con.execute("SELECT source_ref FROM memories WHERE id = ?", (item_id,)).fetchone()
        ref = read_ref(row["source_ref"] if row else None)
        ref["short_title"] = value["short"]
        ref["short_title_en"] = value["short_en"]
        con.execute(
            "UPDATE memories SET source_ref = ? WHERE id = ?",
            (json.dumps(ref, ensure_ascii=False), item_id),
        )
        updates += 1
    con.commit()
    con.close()
    print(f"updated={updates}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
