#!/usr/bin/env python3
"""One-click local updater for the owner's WeChat memory library.

It runs on the Windows PC with WeChat installed:

  1. refresh the running WeChat account key (when possible),
  2. decrypt the selected WeChat databases,
  3. rebuild a fresh chat.db from the decrypted source,
  4. verify old message ids are stable,
  5. upload the new chat.db to the server,
  6. run the server pipeline: new chat embeddings, changed-day memory
     extraction, incremental candidate import, shortened titles, memory
     embeddings, and visualization stats,
  7. refresh the site process.

Use `--no-upload` while testing locally.  The server address can be
overridden with MEMORY_SSH_HOST / MEMORY_SSH_PORT.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parents[1]
ROOT_DIR = Path(os.getenv("MEMORY_WECHAT_TOOLS_DIR") or BASE_DIR).resolve()
SCRIPTS_DIR = BASE_DIR / "scripts"
CHAT_DB = BASE_DIR / "data" / "chat.db"
STAGING = BASE_DIR / "data" / "chat.db.staging"
SOURCE_DIR = ROOT_DIR / "wechat-report" / "data" / "decrypted" / "Multi"
WX_INFO = ROOT_DIR / "wechat-report" / "wx_info.json"
WECHAT_SCRIPT = ROOT_DIR / "wechat-report" / "scripts" / "decrypt_selected.py"
SSH_HOST = os.getenv("MEMORY_SSH_HOST", "")
SSH_PORT = os.getenv("MEMORY_SSH_PORT", "22")
REMOTE_DIR = os.getenv("MEMORY_REMOTE_DIR", "/opt/memory-library")
REMOTE_INCOMING = REMOTE_DIR + "/data/chat.db.incoming"


def run(command: list[str], *, cwd: Path | None = None, check: bool = True) -> int:
    print("+ " + " ".join(str(part) for part in command), flush=True)
    kwargs: dict = {"cwd": str(cwd) if cwd else None}
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    result = subprocess.run([str(part) for part in command], **kwargs)
    if check and result.returncode:
        raise SystemExit(f"command failed with exit code {result.returncode}")
    return result.returncode


def refresh_wx_info() -> None:
    """Read the key for the currently running WeChat.  Keep the old file on failure."""
    vendor = ROOT_DIR / "vendor"
    for path in (vendor, vendor / "win32", vendor / "win32" / "lib"):
        if str(path) not in sys.path:
            sys.path.insert(0, str(path))
    try:
        from pywxdump import WX_OFFS, get_wx_info

        info = get_wx_info(WX_OFFS)
    except Exception as exc:
        print(f"could not refresh WeChat info ({exc}); using saved key")
        return
    usable = [item for item in (info or []) if isinstance(item, dict) and item.get("key")]
    if not usable:
        print("WeChat is not running or its key could not be read; using saved key")
        return
    if WX_INFO.exists():
        shutil.copy2(WX_INFO, WX_INFO.with_name("wx_info.json.bak"))
    WX_INFO.write_text(json.dumps(usable, ensure_ascii=False, indent=4), encoding="utf-8")
    print(f"refreshed WeChat key for {usable[0].get('wxid', 'unknown account')}")


def decrypt_source() -> None:
    run([sys.executable, str(WECHAT_SCRIPT)], cwd=ROOT_DIR)


def import_chat_staging() -> None:
    run(
        [
            sys.executable,
            str(SCRIPTS_DIR / "import_chat.py"),
            "--source-dir",
            str(SOURCE_DIR),
            "--output",
            str(STAGING),
        ]
    )


def message_change(old: Path, new: Path) -> tuple[int, int]:
    if not old.exists():
        return 1, 0
    old_con = sqlite3.connect(f"file:{old.resolve()}?mode=ro", uri=True)
    new_con = sqlite3.connect(f"file:{new.resolve()}?mode=ro", uri=True)
    try:
        old_count, old_last = old_con.execute(
            "SELECT COUNT(*), COALESCE(MAX(created_at), 0) FROM chat_messages"
        ).fetchone()
        new_count, new_last = new_con.execute(
            "SELECT COUNT(*), COALESCE(MAX(created_at), 0) FROM chat_messages"
        ).fetchone()
        return int(new_count) - int(old_count), int(new_last) - int(old_last)
    finally:
        old_con.close()
        new_con.close()


def check_stability() -> None:
    run(
        [
            sys.executable,
            str(SCRIPTS_DIR / "check_chat_id_stability.py"),
            "--old",
            str(CHAT_DB),
            "--new",
            str(STAGING),
        ]
    )


def remote_command(command: str, *, check: bool = True) -> int:
    return run(
        [
            "ssh",
            "-o",
            "BatchMode=yes",
            "-p",
            SSH_PORT,
            SSH_HOST,
            command,
        ],
        check=check,
    )


def upload_staging() -> None:
    run(
        [
            "scp",
            "-o",
            "BatchMode=yes",
            "-P",
            SSH_PORT,
            str(STAGING),
            f"{SSH_HOST}:{REMOTE_INCOMING}",
        ]
    )
    remote_command(f"chown memory:memory {REMOTE_INCOMING}")


def download_server_chat_db() -> None:
    downloaded = CHAT_DB.with_name("chat.db.downloaded")
    run(
        [
            "scp",
            "-o",
            "BatchMode=yes",
            "-P",
            SSH_PORT,
            f"{SSH_HOST}:{REMOTE_DIR}/data/chat.db",
            str(downloaded),
        ]
    )
    if CHAT_DB.exists():
        shutil.copy2(CHAT_DB, CHAT_DB.with_name("chat.db.bak-update"))
    os.replace(downloaded, CHAT_DB)
    run(
        [
            sys.executable,
            str(SCRIPTS_DIR / "build_chat_stats.py"),
        ]
    )


def run_remote_pipeline(has_changes: bool, force_extract: bool) -> int:
    args = ["scripts/update_site_data.py"]
    if has_changes:
        args += ["--incoming-chat-db", "data/chat.db.incoming"]
    if force_extract:
        args.append("--force-extract")
    command = [
        "ssh",
        "-o",
        "BatchMode=yes",
        "-p",
        SSH_PORT,
        SSH_HOST,
        (
            f"cd {REMOTE_DIR} && runuser -u memory -- "
            f".venv/bin/python {' '.join(args)}"
        ),
    ]
    print("+ " + " ".join(command), flush=True)
    kwargs = {"stdout": subprocess.PIPE, "stderr": subprocess.STDOUT, "text": True,
              "encoding": "utf-8", "errors": "replace"}
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    result = subprocess.run(command, **kwargs)
    if result.stdout:
        print(result.stdout, end="", flush=True)
    return result.returncode


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-upload", action="store_true")
    parser.add_argument("--force-extract", action="store_true")
    parser.add_argument("--skip-decrypt", action="store_true")
    parser.add_argument("--skip-import", action="store_true")
    args = parser.parse_args(argv)

    if not ROOT_DIR.exists() or not WX_INFO.exists():
        raise SystemExit(f"workspace or wx_info.json not found: {ROOT_DIR}")

    if not args.skip_decrypt:
        refresh_wx_info()
        decrypt_source()

    if not args.skip_import:
        import_chat_staging()
        check_stability()
    if not STAGING.exists():
        raise SystemExit(f"staging chat database not found: {STAGING}")

    delta_count, delta_last = message_change(CHAT_DB, STAGING)
    has_changes = delta_count > 0 or delta_last > 0
    print(
        f"new messages: {delta_count}; newest timestamp delta: {delta_last}; "
        f"upload={has_changes and not args.no_upload}",
        flush=True,
    )
    if args.no_upload:
        print("no-upload mode: stopped after building the local staging database")
        return 0

    if has_changes:
        upload_staging()
    elif STAGING.exists():
        print("chat content unchanged; skipping chat.db upload")

    remote_rc = run_remote_pipeline(has_changes, args.force_extract)
    remote_command("systemctl restart memory-library", check=False)
    if remote_rc == 0:
        download_server_chat_db()
        print("local baseline chat.db synced from server")

    if remote_rc:
        print(
            "server pipeline reported errors; check its output. "
            "The site was restarted, but you can rerun this script.",
            flush=True,
        )
        return 1
    print("WeChat update finished", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
