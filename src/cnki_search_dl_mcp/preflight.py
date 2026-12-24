"""知网 MCP 工具链体检与僵尸进程/临时目录复位（支持 CLI 与 MCP 工具调用）。"""
from __future__ import annotations

import datetime
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from .downloader import detect_desktop_browsers, ensure_browser_path, get_mcp_profile

TEMP_PREFIX = "cnki_dl_"

PS_LIST = (
    "Get-CimInstance Win32_Process | "
    "Where-Object { $_.Name -match 'chrome|msedge|python|node|cnki-mcp|cnki-search-dl-mcp' } | "
    "Select-Object ProcessId,ParentProcessId,Name,CreationDate,CommandLine | ConvertTo-Json -Compress"
)


def format_wmi_date(val: str) -> str:
    """将 PowerShell ConvertTo-Json 的 /Date(...)/ 转为可读本地时间。"""
    if not val:
        return "未知"
    m = re.search(r"/Date\((\d+)\)/", str(val))
    if m:
        ts = int(m.group(1)) / 1000.0
        return datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")
    return str(val)


def wmi_sort_key(val: str) -> int:
    m = re.search(r"/Date\((\d+)\)/", str(val or ""))
    return int(m.group(1)) if m else 0


def load_processes() -> list[dict[str, Any]]:
    if sys.platform != "win32":
        return []
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", PS_LIST],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=90,
        )
        raw = (out.stdout or "").strip()
        if not raw:
            return []
        data = json.loads(raw)
        return [data] if isinstance(data, dict) else data
    except Exception:  # noqa: BLE001
        return []


def classify_processes(procs: list[dict[str, Any]], *, current_pid: int | None = None) -> dict[str, Any]:
    by_pid = {int(p["ProcessId"]): p for p in procs if p.get("ProcessId")}

    def cmd(p: dict[str, Any]) -> str:
        return (p.get("CommandLine") or "").lower()

    servers = {
        pid
        for pid, p in by_pid.items()
        if ("cnki-mcp" in cmd(p) or "cnki-search-dl-mcp" in cmd(p) or "cnki_search_dl_mcp" in cmd(p))
        and "serve" in cmd(p)
    }
    drivers = {pid for pid, p in by_pid.items() if "node.exe" in cmd(p) and "run-driver" in cmd(p)}
    chrome_main = {
        pid
        for pid, p in by_pid.items()
        if ("chrome.exe" in cmd(p) or "msedge.exe" in cmd(p))
        and ".cnki-mcp" in cmd(p)
        and "--type=" not in cmd(p)
    }

    def belongs_to_live_chain(pid: int) -> bool:
        seen: set[int] = set()
        cur = pid
        while cur and cur not in seen:
            seen.add(cur)
            if cur in servers or cur in drivers:
                return True
            parent = by_pid.get(cur, {}).get("ParentProcessId")
            cur = int(parent) if parent else 0
        return False

    orphans = [pid for pid in chrome_main if not belongs_to_live_chain(pid)]
    live_chrome = [pid for pid in chrome_main if belongs_to_live_chain(pid)]

    def root_of(pid: int) -> int:
        cur = pid
        seen: set[int] = set()
        while cur and cur not in seen:
            seen.add(cur)
            parent = by_pid.get(cur, {}).get("ParentProcessId")
            parent = int(parent) if parent else 0
            if parent in servers:
                cur = parent
                continue
            break
        return cur

    roots: dict[int, list[int]] = {}
    for pid in servers:
        roots.setdefault(root_of(pid), []).append(pid)
    inst = [
        {
            "root": r,
            "members": sorted(m),
            "created_raw": str(by_pid[r].get("CreationDate") or ""),
            "created": format_wmi_date(str(by_pid[r].get("CreationDate") or "")),
        }
        for r, m in roots.items()
    ]
    inst.sort(key=lambda d: wmi_sort_key(d["created_raw"]))
    mcp_dup = [
        d["root"]
        for d in (inst[:-1] if len(inst) > 1 else [])
        if current_pid is None or current_pid not in d["members"]
    ]

    return {
        "servers": sorted(servers),
        "drivers": sorted(drivers),
        "chrome_main": sorted(chrome_main),
        "live_chrome": sorted(live_chrome),
        "orphans": sorted(orphans),
        "instances": inst,
        "mcp_dup": mcp_dup,
    }


def is_lockfile_held(profile_dir: Path | None = None) -> bool:
    target = profile_dir or get_mcp_profile()
    lockfile = target / "lockfile"
    if not lockfile.exists():
        singleton = target / "SingletonLock"
        if sys.platform != "win32" and (singleton.is_symlink() or singleton.exists()):
            return True
        return False
    try:
        with open(lockfile, "r+b"):
            return False
    except OSError:
        return True


def kill_pid(pid: int) -> bool:
    try:
        if sys.platform == "win32":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(pid)],
                capture_output=True,
                text=True,
                timeout=30,
            )
            return True
        os.kill(pid, 15)
        return True
    except Exception:  # noqa: BLE001
        return False


def temp_residue() -> list[Path]:
    try:
        return [p for p in Path(tempfile.gettempdir()).glob(TEMP_PREFIX + "*") if p.is_dir()]
    except OSError:
        return []


def run_diagnostics(*, fix: bool = False, current_pid: int | None = None) -> tuple[int, str]:
    """Run CNKI toolchain diagnostics and optional safe zombie cleanup.

    Returns `(exit_code, formatted_report)`.
    """
    profile_dir = get_mcp_profile()
    cookies = profile_dir / "Default" / "Network" / "Cookies"
    info = classify_processes(load_processes(), current_pid=current_pid)
    desktop_b = detect_desktop_browsers()
    pw_dir = ensure_browser_path()
    res = temp_residue()

    lines: list[str] = []
    issues = 0

    lines.append("== 1. 档案与单例锁 ==")
    if profile_dir.exists():
        lines.append(f"  档案目录：{profile_dir}")
    else:
        lines.append(f"  ✗ 缺失：{profile_dir}（尚未执行过首次 login）")
        issues += 1

    if cookies.exists():
        mt = datetime.datetime.fromtimestamp(cookies.stat().st_mtime)
        lines.append(f"  Cookies 最后写入：{mt:%Y-%m-%d %H:%M:%S}")
    else:
        lines.append("  ✗ Cookies 未找到，登录态可能缺失（运行 cnki-search-dl-mcp login 或调用 login 工具完成一次机构登录）")
        issues += 1

    locked = is_lockfile_held(profile_dir)
    lines.append(
        f"  Chromium 档案锁（lockfile）：{'占用中（浏览器运行中）' if locked else '空闲（可直接原档案下载）'}"
    )

    lines.append("== 2. 服务实例与浏览器进程 ==")
    if info["servers"]:
        insts = info["instances"]
        lines.append(f"  服务实例 {len(insts)} 个；Playwright 驱动：{info['drivers'] or '无'}")
        for d in insts:
            lines.append(f"    root={d['root']} 进程={d['members']} 启动时间={d['created']}")
        if len(insts) > 1:
            issues += 1
            lines.append(f"  ⚠ 存在 {len(insts)} 个并存实例（多余 {len(info['mcp_dup'])} 个），可能导致争抢档案锁")
        if info["live_chrome"]:
            lines.append(f"  活链浏览器主进程：{info['live_chrome']}（--fix 不会误杀）")
        else:
            lines.append("  ℹ 当前无活跃检索浏览器（待命或已 logout 释放档案）")
    else:
        lines.append("  ℹ 当前未检测到运行中的服务进程")

    lines.append("== 3. 孤儿浏览器 ==")
    if not info["orphans"]:
        lines.append("  无")
    else:
        issues += 1
        lines.append(f"  ⚠ {len(info['orphans'])} 个：{info['orphans']}（可由 --fix 清理）")

    lines.append("== 4. 可用浏览器通道 ==")
    has_desk_chromium = ("msedge" in desktop_b) or ("chrome" in desktop_b)
    if pw_dir:
        lines.append(f"  ✓ Playwright 内置：{pw_dir}")
    if desktop_b:
        lines.append(f"  ✓ 桌面现有浏览器：{', '.join(desktop_b)}")
    if not pw_dir and not has_desk_chromium:
        lines.append("  ✗ 未找到 Playwright Chromium 或桌面 Edge/Chrome，请安装浏览器或运行 playwright install chromium")
        issues += 1

    lines.append("== 5. 下载临时目录 ==")
    lines.append(
        f"  {'无残留' if not res else f'ℹ 检测到 {len(res)} 个历史临时目录（可由 --fix 清理）'}"
    )

    if fix:
        lines.append("\n== 执行清理 ==")
        targets = info["orphans"] + info["mcp_dup"]
        killed = sum(1 for pid in targets if kill_pid(pid))
        lines.append(f"  已清僵尸进程 {killed} 个（孤儿浏览器 / 多余服务实例）")

        def _force_rm(func, fpath, _exc):
            try:
                os.chmod(fpath, stat.S_IWRITE)
                func(fpath)
            except OSError:
                pass

        removed_dirs = 0
        for p in res:
            shutil.rmtree(p, onerror=_force_rm)
            if not p.exists():
                removed_dirs += 1
        if res:
            lines.append(f"  已清临时目录 {removed_dirs}/{len(res)} 个")
        issues = 0

    lines.append("")
    if issues == 0:
        lines.append("结论：链路正常。")
    else:
        lines.append("结论：发现上述可清理项或缺失项。可运行 `cnki-search-dl-mcp doctor --fix` 清理僵尸进程与临时目录。")
    return (0 if issues == 0 else 1), "\n".join(lines)
