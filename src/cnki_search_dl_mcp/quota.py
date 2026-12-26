"""Lightweight local daily CNKI download counter with soft warning and optional hard limit.

Defaults:
- Records daily download attempt count in `<CNKI_MCP_HOME>/download_quota.json` (local calendar day).
- Uses an atomic lockfile + temp-file replace to stay safe across concurrent processes.
- Prints a conservative soft warning once daily attempts reach `DEFAULT_WARNING_THRESHOLD` (100).
- Does NOT enforce a hard daily block unless the user explicitly sets `CNKI_DAILY_LIMIT` or `--daily-limit`.
"""
from __future__ import annotations

import datetime
import json
import os
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .paths import get_cnki_home

DEFAULT_WARNING_THRESHOLD = 100
QUOTA_SCHEMA = "cnki-search-dl.quota.v1"
_LOCK_TIMEOUT_SECONDS = 3.0
_STALE_LOCK_SECONDS = 30.0


@dataclass(frozen=True)
class QuotaDecision:
    allowed: bool
    date: str
    used: int
    warning_threshold: int | None
    daily_limit: int | None
    warning_reached: bool
    remaining: int | None
    reason: str = ""


def get_quota_path(cnki_home: Path | None = None) -> Path:
    return get_cnki_home(cnki_home) / "download_quota.json"


def _today_str() -> str:
    return datetime.date.today().isoformat()


def _parse_positive_int_env(name: str, default: int | None) -> int | None:
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return default
    try:
        val = int(raw)
        if val <= 0:
            raise ValueError(f"{name} must be a positive integer, got {val}")
        return val
    except ValueError:
        return default


def resolve_warning_threshold(override: int | None = None) -> int | None:
    if override is not None:
        if override <= 0:
            raise ValueError(f"warning_threshold must be >= 1, got {override}")
        return override
    return _parse_positive_int_env("CNKI_DAILY_WARN", DEFAULT_WARNING_THRESHOLD)


def resolve_daily_limit(
    override: int | None = None,
    *,
    disable_limit: bool = False,
) -> int | None:
    if disable_limit:
        return None
    if override is not None:
        if override <= 0:
            raise ValueError(f"daily_limit must be >= 1, got {override}")
        return override
    return _parse_positive_int_env("CNKI_DAILY_LIMIT", None)


@contextmanager
def _quota_lock(quota_path: Path):
    lock_path = quota_path.with_suffix(".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + _LOCK_TIMEOUT_SECONDS
    acquired = False
    try:
        while True:
            try:
                fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                try:
                    os.write(fd, f"{os.getpid()}\n".encode("ascii"))
                finally:
                    os.close(fd)
                acquired = True
                break
            except FileExistsError:
                try:
                    age = time.time() - lock_path.stat().st_mtime
                    if age > _STALE_LOCK_SECONDS:
                        lock_path.unlink(missing_ok=True)
                        continue
                except OSError:
                    pass
                if time.monotonic() >= deadline:
                    break
                time.sleep(0.02)
            except OSError:
                break
        yield acquired
    finally:
        if acquired:
            lock_path.unlink(missing_ok=True)


def _load_quota_data(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {"schema": QUOTA_SCHEMA, "days": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("days"), dict):
            return data
    except (OSError, json.JSONDecodeError):
        pass
    return {"schema": QUOTA_SCHEMA, "days": {}}


def _save_quota_data(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    days = data.get("days")
    if isinstance(days, dict) and len(days) > 30:
        keep_keys = sorted(days.keys())[-30:]
        data = {"schema": QUOTA_SCHEMA, "days": {k: days[k] for k in keep_keys}}

    tmp = path.with_name(f"{path.name}.tmp-{os.getpid()}-{threading.get_ident()}")
    try:
        with tmp.open("w", encoding="utf-8", newline="\n") as handle:
            json.dump(data, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def get_today_usage(cnki_home: Path | None = None) -> tuple[str, int]:
    """Return `(YYYY-MM-DD, attempts_today)` without mutating state."""
    today = _today_str()
    data = _load_quota_data(get_quota_path(cnki_home))
    day_entry = data.get("days", {}).get(today)
    if isinstance(day_entry, dict):
        count = day_entry.get("attempts", 0)
        return today, int(count) if isinstance(count, int) and count >= 0 else 0
    return today, 0


def check_and_record_attempt(
    *,
    cnki_home: Path | None = None,
    daily_limit: int | None = None,
    warning_threshold: int | None = None,
    disable_limit: bool = False,
) -> QuotaDecision:
    """Check optional daily limit and atomically record 1 download attempt if allowed."""
    today = _today_str()
    path = get_quota_path(cnki_home)
    eff_limit = resolve_daily_limit(daily_limit, disable_limit=disable_limit)
    eff_warn = resolve_warning_threshold(warning_threshold)

    with _quota_lock(path):
        data = _load_quota_data(path)
        days = data.setdefault("days", {})
        entry = days.get(today)
        used = int(entry.get("attempts", 0)) if isinstance(entry, dict) else 0

        if eff_limit is not None and used >= eff_limit:
            return QuotaDecision(
                allowed=False,
                date=today,
                used=used,
                warning_threshold=eff_warn,
                daily_limit=eff_limit,
                warning_reached=(eff_warn is not None and used >= eff_warn),
                remaining=0,
                reason=(
                    f"已达到配置的本地单日下载上限（{used}/{eff_limit}），"
                    "已按安全策略停止；可传 --no-daily-limit 临时放行。"
                ),
            )

        new_used = used + 1
        days[today] = {
            "attempts": new_used,
            "updated_at": datetime.datetime.now().isoformat(timespec="seconds"),
        }
        try:
            _save_quota_data(path, data)
        except OSError:
            if eff_limit is not None:
                return QuotaDecision(
                    allowed=False,
                    date=today,
                    used=used,
                    warning_threshold=eff_warn,
                    daily_limit=eff_limit,
                    warning_reached=False,
                    remaining=0,
                    reason=f"无法写入本地下载计数账本（{path}），在启用硬上限模式下已安全中止。",
                )

    remaining = (eff_limit - new_used) if eff_limit is not None else None
    return QuotaDecision(
        allowed=True,
        date=today,
        used=new_used,
        warning_threshold=eff_warn,
        daily_limit=eff_limit,
        warning_reached=(eff_warn is not None and new_used >= eff_warn),
        remaining=remaining,
    )
