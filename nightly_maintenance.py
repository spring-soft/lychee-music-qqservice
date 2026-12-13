#!/usr/bin/env python3
"""凌晨维护：补齐 QQ 收藏和每日30首缓存，扫描完成后再同步收藏歌单。

由 qqmusic-nightly.timer 在每天 03:00 调用。只在播放器空闲时运行；
下载复用 sync_fav.py，每日30首复用 /v1/cache/prewarm_daily，
扫描等待完成后复用 sync_fav_playlist.py 重建 Navidrome「收藏」歌单。
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

HOST = "http://127.0.0.1:3210"
DATA = Path(os.environ.get("QQ_DATA_DIR", "/opt/qqmusic/data"))
MUSIC_MOUNT = Path(os.environ.get("QQ_MUSIC_MOUNT", "/mnt/usb"))
REPORT = DATA / "nightly_report.json"
LOCK = Path("/tmp/qqmusic-nightly.lock")
HERE = Path(__file__).resolve().parent


def log(msg: str) -> None:
    print(time.strftime("%Y-%m-%d %H:%M:%S ") + msg, flush=True)


def get_json(path: str, timeout: float = 30) -> dict[str, Any]:
    with urllib.request.urlopen(HOST + path, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def post_json(path: str, timeout: float) -> dict[str, Any]:
    req = urllib.request.Request(HOST + path, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def wait_mount(seconds: int) -> bool:
    deadline = time.time() + max(0, seconds)
    while True:
        if MUSIC_MOUNT.is_mount():
            return True
        if time.time() >= deadline:
            return False
        log(f"曲库盘未挂载，等待 {MUSIC_MOUNT} ...")
        time.sleep(10)


def player_busy() -> tuple[bool, str]:
    try:
        st = get_json("/v1/player/status", timeout=10)
    except Exception as e:                                  # noqa: BLE001
        return True, f"读播放器状态失败: {e}"
    state = str(st.get("state") or "stopped")
    return state in {"playing", "preparing"}, state


def save_report(report: dict[str, Any]) -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    tmp = REPORT.with_suffix(".tmp")
    tmp.write_text(json.dumps(report, ensure_ascii=False, indent=1), "utf-8")
    tmp.replace(REPORT)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--daily-limit", type=int, default=30)
    ap.add_argument("--fav-passes", type=int, default=2)
    ap.add_argument("--fav-batch", type=int, default=30)
    ap.add_argument("--fav-limit", type=int, default=0)
    ap.add_argument("--mount-wait", type=int, default=300)
    ap.add_argument("--skip-favorites", action="store_true")
    ap.add_argument("--skip-daily", action="store_true")
    ap.add_argument("--skip-playlist", action="store_true")
    ap.add_argument("--skip-scan", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    DATA.mkdir(parents=True, exist_ok=True)
    lock_f = LOCK.open("w")
    try:
        fcntl.flock(lock_f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        log("已有凌晨维护任务在运行，退出")
        return 0

    t0 = time.time()
    report: dict[str, Any] = {
        "started_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "dry_run": bool(args.dry_run),
        "steps": {},
    }
    save_report(report)
    rc = 0

    try:
        get_json("/v1/health", timeout=20)
    except urllib.error.HTTPError as e:
        log(f"qqmusic HTTP {e.code}，退出")
        report["error"] = f"health HTTP {e.code}"
        report["elapsed_s"] = int(time.time() - t0)
        save_report(report)
        return 1
    except Exception as e:                                  # noqa: BLE001
        log(f"qqmusic 不可达，退出: {e}")
        report["error"] = f"health: {type(e).__name__}: {e}"[:180]
        report["elapsed_s"] = int(time.time() - t0)
        save_report(report)
        return 1

    if not wait_mount(args.mount_wait):
        report["skipped"] = "usb_offline"
        report["elapsed_s"] = int(time.time() - t0)
        report["finished_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        save_report(report)
        log("曲库盘一直未挂载，本次跳过")
        return 0

    busy, state = player_busy()
    if busy and not args.dry_run:
        report["skipped"] = f"player_{'preparing' if state == 'preparing' else 'busy'}"
        report["player_state"] = state
        report["elapsed_s"] = int(time.time() - t0)
        report["finished_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        save_report(report)
        log(f"播放器状态 {state}，本次跳过")
        return 0

    if not args.skip_favorites:
        cmd = [
            sys.executable, str(HERE / "sync_fav.py"),
            "--passes", str(max(1, args.fav_passes)),
            "--batch", str(max(1, args.fav_batch)),
            "--no-check",
        ]
        if args.fav_limit > 0:
            cmd += ["--limit", str(args.fav_limit)]
        if args.dry_run:
            cmd.append("--dry-run")
        log("开始同步收藏: " + " ".join(cmd))
        try:
            p = subprocess.run(cmd, cwd=str(HERE), timeout=5 * 3600)
            fav_rc = p.returncode
        except subprocess.TimeoutExpired:
            fav_rc = 124
            log("收藏同步超过 5 小时，终止")
        except Exception as e:                              # noqa: BLE001
            fav_rc = 1
            log(f"收藏同步启动失败: {type(e).__name__}: {e}")
        report["steps"]["favorites"] = {"returncode": fav_rc}
        if fav_rc != 0:
            rc = 1
            log(f"收藏同步失败，returncode={fav_rc}")
        else:
            log("收藏同步完成")
        save_report(report)

    if not args.skip_daily:
        busy, state = player_busy()
        if busy and not args.dry_run:
            report["steps"]["daily"] = {"skipped": f"player_{state}"}
            log(f"收藏同步后播放器状态 {state}，跳过每日30首缓存")
        else:
            path = (f"/v1/cache/prewarm_daily?limit={max(1, args.daily_limit)}"
                    f"&dry_run={1 if args.dry_run else 0}")
            log("开始准备每日30首缓存")
            try:
                daily = post_json(path, timeout=5 * 3600)
            except urllib.error.HTTPError as e:
                detail = e.read().decode("utf-8", "replace")[:180]
                daily = {"ok": False, "error": f"HTTP {e.code}: {detail}"}
            except Exception as e:                          # noqa: BLE001
                daily = {"ok": False, "error": f"{type(e).__name__}: {e}"[:180]}
            report["steps"]["daily"] = daily
            if not daily.get("ok"):
                rc = 1
            log("每日30首: 成功 %s / %s" %
                (daily.get("cached", 0), daily.get("count", 0)))
        save_report(report)

    scan_ok = True
    if not args.skip_scan and not args.dry_run:
        try:
            scan = post_json("/v1/cache/scan?wait=1&timeout=600", timeout=700)
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:180]
            scan = {"ok": False, "error": f"HTTP {e.code}: {detail}"}
        except Exception as e:                              # noqa: BLE001
            scan = {"ok": False, "error": f"{type(e).__name__}: {e}"[:180]}
        report["steps"]["scan"] = scan
        scan_ok = bool(scan.get("ok"))
        if not scan_ok:
            rc = 1
            log(f"Navidrome 扫描失败/超时: {scan}")
        else:
            log("Navidrome 扫描完成")
        save_report(report)

    if not args.skip_playlist:
        if not scan_ok:
            report["steps"]["favorite_playlist"] = {"skipped": "scan_failed"}
            rc = 1
            log("扫描没有成功完成，跳过收藏歌单同步")
        else:
            cmd = [sys.executable, str(HERE / "sync_fav_playlist.py"), "--name", "收藏"]
            if args.dry_run:
                cmd.append("--dry-run")
            log("开始同步 Navidrome 收藏歌单")
            try:
                p = subprocess.run(cmd, cwd=str(HERE), timeout=2 * 3600)
                playlist_rc = p.returncode
            except subprocess.TimeoutExpired:
                playlist_rc = 124
                log("收藏歌单同步超过 2 小时，终止")
            except Exception as e:                          # noqa: BLE001
                playlist_rc = 1
                log(f"收藏歌单同步启动失败: {type(e).__name__}: {e}")
            report["steps"]["favorite_playlist"] = {"returncode": playlist_rc}
            if playlist_rc != 0:
                rc = 1
                log(f"收藏歌单同步失败，returncode={playlist_rc}")
            else:
                log("Navidrome 收藏歌单同步完成")
        save_report(report)

    report["elapsed_s"] = int(time.time() - t0)
    report["finished_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    save_report(report)
    log(f"凌晨维护完成，用时 {report['elapsed_s']} 秒")
    return rc


if __name__ == "__main__":
    sys.exit(main())
