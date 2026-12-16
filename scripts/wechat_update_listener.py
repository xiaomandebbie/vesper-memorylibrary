#!/usr/bin/env python3
"""Resident listener that lets the owner start an update from the website.

The listener polls the server over the existing SSH connection.  When the
website has queued a job it claims it, runs the normal one-click updater on
this PC, and reports back.  No inbound port is opened on the PC.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import shlex
import subprocess
import sys
import time
from pathlib import Path


SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from update_wechat_local import (  # noqa: E402
    BASE_DIR,
    ROOT_DIR,
    SSH_HOST,
    SSH_PORT,
    REMOTE_DIR,
)


UPDATE_SCRIPT = SCRIPTS_DIR / "update_wechat_local.py"
LISTENER_LOCK = BASE_DIR / "data" / "wechat-listener.lock"
LISTENER_LOG = BASE_DIR / "data" / "wechat-listener.log"
UPDATE_LOG = BASE_DIR / "data" / "wechat-update.log"
REMOTE_SCRIPT = "scripts/wechat_update_job.py"


def logger() -> logging.Logger:
    LISTENER_LOG.parent.mkdir(parents=True, exist_ok=True)
    log = logging.getLogger("wechat-listener")
    if log.handlers:
        return log
    log.setLevel(logging.INFO)
    formatter = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    file_handler = logging.FileHandler(LISTENER_LOG, encoding="utf-8")
    file_handler.setFormatter(formatter)
    log.addHandler(file_handler)
    if sys.stderr is not None:
        stream_handler = logging.StreamHandler()
        stream_handler.setFormatter(formatter)
        log.addHandler(stream_handler)
    return log


def lock_listener():
    LISTENER_LOCK.parent.mkdir(parents=True, exist_ok=True)
    handle = open(LISTENER_LOCK, "a+")
    try:
        if os.name == "nt":
            import msvcrt

            handle.seek(0)
            if handle.read(1) == "":
                handle.write(" ")
                handle.flush()
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except (OSError, BlockingIOError):
        handle.close()
        return None
    return handle


def ssh(command: str, *, timeout: int = 30) -> str:
    result = subprocess.run(
        [
            "ssh",
            "-o",
            "BatchMode=yes",
            "-o",
            "ConnectTimeout=10",
            "-p",
            SSH_PORT,
            SSH_HOST,
            command,
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        **({"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if os.name == "nt" else {}),
    )
    if result.returncode:
        raise RuntimeError((result.stderr or result.stdout).strip())
    return result.stdout


def remote_job_command(name: str, *arguments: str) -> str:
    args = " ".join(shlex.quote(str(value)) for value in (name, *arguments))
    return (
        f"cd {REMOTE_DIR} && runuser -u memory -- "
        f".venv/bin/python {REMOTE_SCRIPT} {args}"
    )


def claim_job() -> dict | None:
    text = ssh(remote_job_command("claim"), timeout=25)
    for line in reversed(text.splitlines()):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            payload = json.loads(line)
        except json.JSONDecodeError:
            continue
        return payload.get("job")
    raise RuntimeError("server returned no claim JSON")


def complete_job(job_id: int, status: str, message: str = "") -> None:
    arguments = ["--id", str(job_id), "--status", status]
    if message:
        arguments += ["--message", message]
    ssh(
        remote_job_command("complete", *arguments),
        timeout=30,
    )


def run_update() -> tuple[str, str]:
    UPDATE_LOG.parent.mkdir(parents=True, exist_ok=True)
    with UPDATE_LOG.open("a", encoding="utf-8") as output:
        output.write(
            "\n===== web-triggered update "
            + time.strftime("%Y-%m-%d %H:%M:%S")
            + " =====\n"
        )
        output.flush()
        result = subprocess.run(
            [sys.executable, "-u", str(UPDATE_SCRIPT)],
            cwd=str(ROOT_DIR),
            stdout=output,
            stderr=subprocess.STDOUT,
            **({"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if os.name == "nt" else {}),
        )
    if result.returncode == 0:
        return "done", "本机更新完成。"
    return "error", f"本机更新脚本返回错误码 {result.returncode}，请查看 wechat-update.log。"


def serve(interval: int, once: bool) -> int:
    log = logger()
    lock = lock_listener()
    if lock is None:
        log.warning("another WeChat update listener is already running")
        return 0
    log.info("listener started; polling every %s seconds", interval)
    try:
        while True:
            try:
                job = claim_job()
            except Exception as exc:
                log.warning("poll failed: %s", exc)
                job = None
                if once:
                    return 1
            if job:
                job_id = int(job["id"])
                log.info("claimed job #%s", job_id)
                status, message = run_update()
                log.info("job #%s finished locally: %s", job_id, status)
                completed = False
                for attempt in range(3):
                    try:
                        complete_job(job_id, status, message)
                        completed = True
                        break
                    except Exception as exc:
                        log.warning(
                            "could not report job #%s (attempt %s): %s",
                            job_id,
                            attempt + 1,
                            exc,
                        )
                        time.sleep(3)
                if not completed:
                    log.error("job #%s left running; server report failed", job_id)
                else:
                    log.info("reported job #%s as %s: %s", job_id, status, message)
            if once:
                return 0
            time.sleep(max(2, interval))
    finally:
        try:
            lock.close()
        except OSError:
            pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--interval", type=int, default=8)
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args(argv)
    return serve(max(2, args.interval), args.once)


if __name__ == "__main__":
    raise SystemExit(main())
