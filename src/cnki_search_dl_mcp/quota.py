"""Local CNKI download safety brakes (batch/daily hard limits) and global shared rate limiter.

Defaults:
- Single-batch hard limit: `DEFAULT_BATCH_LIMIT` (500), configurable via `CNKI_BATCH_LIMIT` / `--batch-limit`.
- Daily hard limit: `DEFAULT_DAILY_LIMIT` (3000), configurable via `CNKI_DAILY_LIMIT` / `--daily-limit`.
- Soft warning threshold: `DEFAULT_WARNING_THRESHOLD` (100), configurable via `CNKI_DAILY_WARN`.
- Global shared rate limiter: `DEFAULT_RATE_LIMIT_RPS` (1.0 req/s), configurable via `CNKI_RATE_LIMIT_RPS`,
  shared across all calls in the process and patched into upstream `cnki_mcp.core.ratelimit.RateLimiter`
  so consecutive requests are genuinely throttled instead of instantiating a fresh limiter each time.
"""
from __future__ import annotations

import datetime
import json
import os
import threading
import time
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .paths import get_cnki_home

DEFAULT_WARNING_THRESHOLD = 100
DEFAULT_BATCH_LIMIT = 500
DEFAULT_DAILY_LIMIT = 3000
DEFAULT_RATE_LIMIT_RPS = 1.0
QUOTA_SCHEMA = "cnki-search-dl.quota.v1"
_LOCK_TIMEOUT_SECONDS = 3.0
_STALE_LOCK_SECONDS = 30.0


@dataclass(frozen=True)
class QuotaDecision:
    allowed: bool
    date: str
    used: int
    warning_threshold: int | None
    daily_limit: int
    warning_reached: bool
    remaining: int
    reason: str = ""


class GlobalRateLimiter:
    """Process-wide thread-safe rate limiter enforcing a minimum interval between requests."""

    def __init__(
        self,
        requests_per_second: float = DEFAULT_RATE_LIMIT_RPS,
        *,
        clock: Callable[[], float] | None = None,
        sleeper: Callable[[float], None] | None = None,
    ) -> None:
        if requests_per_second <= 0:
            raise ValueError(f"requests_per_second must be > 0, got {requests_per_second}")
        self._min_interval = 1.0 / float(requests_per_second)
        self._clock = clock or time.monotonic
        self._sleeper = sleeper or time.sleep
        self._lock = threading.Lock()
        self._last_request_time: float | None = None

    @property
    def min_interval(self) -> float:
        return self._min_interval

    def configure(
        self,
        requests_per_second: float | None = None,
        *,
        clock: Callable[[], float] | None = None,
        sleeper: Callable[[float], None] | None = None,
    ) -> None:
        with self._lock:
            if requests_per_second is not None:
                if requests_per_second <= 0:
                    raise ValueError(f"requests_per_second must be > 0, got {requests_per_second}")
                self._min_interval = 1.0 / float(requests_per_second)
            if clock is not None:
                self._clock = clock
            if sleeper is not None:
                self._sleeper = sleeper

    def reset(self) -> None:
        with self._lock:
            self._last_request_time = None

    def acquire(self) -> float:
        """Block until the next request is allowed; returns seconds slept."""
        with self._lock:
            now = self._clock()
            slept = 0.0
            if self._last_request_time is not None:
                elapsed = now - self._last_request_time
                if elapsed < self._min_interval:
                    wait_s = self._min_interval - elapsed
                    self._sleeper(wait_s)
                    slept = wait_s
                    now = self._clock()
            self._last_request_time = now
            return slept


def _resolve_rate_limit_rps() -> float:
    raw = (os.environ.get("CNKI_RATE_LIMIT_RPS") or "").strip()
    if not raw:
        return DEFAULT_RATE_LIMIT_RPS
    try:
        val = float(raw)
        if val <= 0:
            return DEFAULT_RATE_LIMIT_RPS
        return val
    except ValueError:
        return DEFAULT_RATE_LIMIT_RPS


_GLOBAL_RATE_LIMITER = GlobalRateLimiter(_resolve_rate_limit_rps())


def get_global_rate_limiter() -> GlobalRateLimiter:
    """Return the process-wide shared rate limiter singleton."""
    return _GLOBAL_RATE_LIMITER


def acquire_rate_limit() -> float:
    """Acquire one slot from the process-wide shared rate limiter."""
    return _GLOBAL_RATE_LIMITER.acquire()


class _SharedUpstreamRateLimiter:
    """Drop-in replacement for upstream `cnki_mcp.core.ratelimit.RateLimiter`.

    Upstream `@rate_limited` constructs a brand-new `RateLimiter()` on every single call,
    which resets `_last_request_time` to `None` and defeats throttling. Routing every
    instance through `_GLOBAL_RATE_LIMITER` enforces a real process-wide rate limit.
    """

    def __init__(self, requests_per_second: float | None = None) -> None:
        self._requests_per_second = requests_per_second

    def acquire(self) -> float:
        return _GLOBAL_RATE_LIMITER.acquire()


def install_upstream_rate_limiter() -> None:
    """Patch upstream `cnki_mcp.core.ratelimit.RateLimiter` in memory to share `_GLOBAL_RATE_LIMITER`."""
    try:
        from cnki_mcp.core import ratelimit as upstream_ratelimit

        upstream_ratelimit.RateLimiter = _SharedUpstreamRateLimiter  # type: ignore[misc, assignment]
    except Exception:  # noqa: BLE001
        pass


def get_quota_path(cnki_home: Path | None = None) -> Path:
    return get_cnki_home(cnki_home) / "download_quota.json"


def _today_str() -> str:
    return datetime.date.today().isoformat()


def _parse_positive_int_env(name: str, default: int) -> int:
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return default
    try:
        val = int(raw)
        if val <= 0:
            return default
        return val
    except ValueError:
        return default


def resolve_warning_threshold(override: int | None = None) -> int:
    if override is not None:
        if override <= 0:
            raise ValueError(f"warning_threshold must be >= 1, got {override}")
        return override
    return _parse_positive_int_env("CNKI_DAILY_WARN", DEFAULT_WARNING_THRESHOLD)


def resolve_batch_limit(override: int | None = None) -> int:
    """Resolve the single-batch hard download limit (default 500)."""
    if override is not None:
        if override <= 0:
            raise ValueError(f"batch_limit must be >= 1, got {override}")
        return override
    return _parse_positive_int_env("CNKI_BATCH_LIMIT", DEFAULT_BATCH_LIMIT)


def resolve_daily_limit(override: int | None = None) -> int:
    """Resolve the daily hard download limit (default 3000)."""
    if override is not None:
        if override <= 0:
            raise ValueError(f"daily_limit must be >= 1, got {override}")
        return override
    return _parse_positive_int_env("CNKI_DAILY_LIMIT", DEFAULT_DAILY_LIMIT)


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
) -> QuotaDecision:
    """Check daily hard limit (default 3000) and atomically record 1 download attempt if allowed."""
    today = _today_str()
    path = get_quota_path(cnki_home)
    eff_limit = resolve_daily_limit(daily_limit)
    eff_warn = resolve_warning_threshold(warning_threshold)

    with _quota_lock(path):
        data = _load_quota_data(path)
        days = data.setdefault("days", {})
        entry = days.get(today)
        used = int(entry.get("attempts", 0)) if isinstance(entry, dict) else 0

        if used >= eff_limit:
            return QuotaDecision(
                allowed=False,
                date=today,
                used=used,
                warning_threshold=eff_warn,
                daily_limit=eff_limit,
                warning_reached=(used >= eff_warn),
                remaining=0,
                reason=(
                    f"已达到本地单日下载硬上限（{used}/{eff_limit}），"
                    "为避免触发知网会员协议风控/账号冻结已自动停止。"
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
            return QuotaDecision(
                allowed=False,
                date=today,
                used=used,
                warning_threshold=eff_warn,
                daily_limit=eff_limit,
                warning_reached=False,
                remaining=0,
                reason=f"无法写入本地下载计数账本（{path}），按硬上限保护策略已安全中止。",
            )

    remaining = max(0, eff_limit - new_used)
    return QuotaDecision(
        allowed=True,
        date=today,
        used=new_used,
        warning_threshold=eff_warn,
        daily_limit=eff_limit,
        warning_reached=(new_used >= eff_warn),
        remaining=remaining,
    )
