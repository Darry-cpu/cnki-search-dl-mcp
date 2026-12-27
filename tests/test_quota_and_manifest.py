from __future__ import annotations

import json
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from cnki_search_dl_mcp import downloader as dl
from cnki_search_dl_mcp.quota import (
    DEFAULT_BATCH_LIMIT,
    DEFAULT_DAILY_LIMIT,
    check_and_record_attempt,
    get_global_rate_limiter,
    get_today_usage,
    install_upstream_rate_limiter,
    resolve_batch_limit,
    resolve_daily_limit,
)


def test_is_auth_redirect_url_classification():
    assert dl.is_auth_redirect_url("https://fsso.cnki.net/?returnurl=...")
    assert dl.is_auth_redirect_url("https://login.cnki.net/TopLogin/api/login")
    assert dl.is_auth_redirect_url("https://ds.carsi.edu.cn/ds/index.html")
    assert dl.is_auth_redirect_url("https://ids.example.edu.cn/idp/profile/SAML2/Redirect/SSO")
    assert not dl.is_auth_redirect_url("https://kns.cnki.net/kcms2/article/abstract?v=abc123")


def test_quota_default_hard_limits_and_soft_warning(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("CNKI_MCP_HOME", str(tmp_path))
    monkeypatch.delenv("CNKI_BATCH_LIMIT", raising=False)
    monkeypatch.delenv("CNKI_DAILY_LIMIT", raising=False)
    monkeypatch.delenv("CNKI_DAILY_WARN", raising=False)

    assert resolve_batch_limit() == DEFAULT_BATCH_LIMIT == 500
    assert resolve_daily_limit() == DEFAULT_DAILY_LIMIT == 3000

    d1 = check_and_record_attempt(cnki_home=tmp_path, daily_limit=3, warning_threshold=2)
    assert d1.allowed and d1.used == 1 and not d1.warning_reached and d1.remaining == 2

    # Reaching soft warning threshold warns while still below daily hard limit
    d2 = check_and_record_attempt(cnki_home=tmp_path, daily_limit=3, warning_threshold=2)
    assert d2.allowed and d2.used == 2 and d2.warning_reached and d2.remaining == 1

    d3 = check_and_record_attempt(cnki_home=tmp_path, daily_limit=3, warning_threshold=2)
    assert d3.allowed and d3.used == 3 and d3.remaining == 0

    # Hitting daily hard limit stops immediately
    d4 = check_and_record_attempt(cnki_home=tmp_path, daily_limit=3, warning_threshold=2)
    assert not d4.allowed and d4.used == 3 and d4.remaining == 0

    _, count = get_today_usage(cnki_home=tmp_path)
    assert count == 3

    with pytest.raises(ValueError):
        resolve_daily_limit(0)
    with pytest.raises(ValueError):
        resolve_batch_limit(-5)


def test_manifest_and_failed_urls_lifecycle(tmp_path: Path):
    u1 = "https://kns.cnki.net/kcms2/article/abstract?v=ok"
    u2 = "https://kns.cnki.net/kcms2/article/abstract?v=needlogin"

    manifest_path, failed_path = dl.write_download_manifest(
        tmp_path,
        [
            dl.DownloadRecord(url=u1, status="success", path=str(tmp_path / "a.pdf"), size_bytes=1024, engine="桌面 msedge"),
            dl.DownloadRecord(url=u2, status="auth_required", engine="桌面 msedge", error="需登录"),
        ],
        file_format="pdf",
        browser_chain=["桌面 msedge"],
    )
    assert manifest_path.is_file()
    assert failed_path is not None and failed_path.is_file()
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert data["summary"]["succeeded"] == 1
    assert data["summary"]["failed"] == 1
    assert data["summary"]["status_counts"] == {"success": 1, "auth_required": 1}
    assert u2 in failed_path.read_text(encoding="utf-8")

    # Subsequent all-success run removes stale failed_urls.txt
    _, failed_path2 = dl.write_download_manifest(
        tmp_path,
        [dl.DownloadRecord(url=u2, status="success", path=str(tmp_path / "b.pdf"), size_bytes=2048, engine="桌面 msedge")],
        file_format="pdf",
        browser_chain=["桌面 msedge"],
    )
    assert failed_path2 is None
    assert not (tmp_path / "failed_urls.txt").exists()


def test_download_urls_on_page_stops_at_daily_limit(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("CNKI_MCP_HOME", str(tmp_path))
    u1 = "https://kns.cnki.net/kcms2/article/abstract?v=one"
    u2 = "https://kns.cnki.net/kcms2/article/abstract?v=two"
    pdf1 = tmp_path / "one.pdf"
    pdf1.write_bytes(b"%PDF-1.7\none")

    with (
        patch("cnki_search_dl_mcp.downloader.acquire_rate_limit", return_value=0.0),
        patch("cnki_search_dl_mcp.downloader.download_one", return_value=pdf1) as mock_dl,
    ):
        recs = dl._download_urls_on_page(
            MagicMock(),
            "桌面 msedge",
            [u1, u2],
            tmp_path,
            delay=0,
            file_format="pdf",
            daily_limit=1,
        )

    assert mock_dl.call_count == 1
    assert [r.status for r in recs] == ["success", "daily_limit_reached"]


def test_batch_and_daily_hard_limits_stop_immediately_and_shared_rate_limiter(tmp_path: Path, monkeypatch):
    """回归测试 2（到上限即停 + 全局共享限速器）：单批与单日默认硬上限到线即停，全局限速器跨实例真正限频。"""
    monkeypatch.setenv("CNKI_MCP_HOME", str(tmp_path))
    monkeypatch.delenv("CNKI_BATCH_LIMIT", raising=False)
    monkeypatch.delenv("CNKI_DAILY_LIMIT", raising=False)

    # 1) 默认硬上限校验：单批 500、单日 3000
    assert resolve_batch_limit() == 500
    assert resolve_daily_limit() == 3000

    # 2) 单批硬上限到线即停
    urls = [f"https://kns.cnki.net/kcms2/article/abstract?v=b{i}" for i in range(4)]
    pdf = tmp_path / "ok.pdf"
    pdf.write_bytes(b"%PDF-1.7\nok")

    with (
        patch("cnki_search_dl_mcp.downloader.acquire_rate_limit", return_value=0.0),
        patch("cnki_search_dl_mcp.downloader.download_one", return_value=pdf) as mock_dl,
    ):
        recs = dl._download_urls_on_page(
            MagicMock(),
            "桌面 msedge",
            urls,
            tmp_path,
            delay=0,
            file_format="pdf",
            batch_limit=2,
            daily_limit=10,
        )
    assert mock_dl.call_count == 2
    assert [r.status for r in recs] == [
        "success",
        "success",
        "batch_limit_reached",
        "batch_limit_reached",
    ]

    # 3) 全局限速器跨独立 RateLimiter 实例共享状态（修复上游每次新建 RateLimiter() 无效的问题）
    install_upstream_rate_limiter()
    from cnki_mcp.core import ratelimit as upstream_rl

    limiter = get_global_rate_limiter()
    now = [100.0]
    slept: list[float] = []

    def fake_clock() -> float:
        return now[0]

    def fake_sleep(sec: float) -> None:
        slept.append(sec)
        now[0] += sec

    limiter.configure(requests_per_second=1.0, clock=fake_clock, sleeper=fake_sleep)
    limiter.reset()
    try:
        # 模拟上游 @rate_limited 每次调用都新建一个 RateLimiter()
        upstream_rl.RateLimiter().acquire()
        now[0] += 0.2
        upstream_rl.RateLimiter().acquire()
        assert len(slept) == 1
        assert slept[0] == pytest.approx(0.8, abs=1e-6)
    finally:
        limiter.configure(requests_per_second=1.0, clock=time.monotonic, sleeper=time.sleep)
        limiter.reset()
