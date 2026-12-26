from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from cnki_search_dl_mcp import downloader as dl
from cnki_search_dl_mcp.quota import check_and_record_attempt, get_today_usage, resolve_daily_limit


def test_is_auth_redirect_url_classification():
    assert dl.is_auth_redirect_url("https://fsso.cnki.net/?returnurl=...")
    assert dl.is_auth_redirect_url("https://login.cnki.net/TopLogin/api/login")
    assert dl.is_auth_redirect_url("https://ds.carsi.edu.cn/ds/index.html")
    assert dl.is_auth_redirect_url("https://ids.example.edu.cn/idp/profile/SAML2/Redirect/SSO")
    assert not dl.is_auth_redirect_url("https://kns.cnki.net/kcms2/article/abstract?v=abc123")


def test_quota_soft_warning_and_optional_hard_limit(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("CNKI_MCP_HOME", str(tmp_path))
    monkeypatch.delenv("CNKI_DAILY_LIMIT", raising=False)
    monkeypatch.delenv("CNKI_DAILY_WARN", raising=False)

    d1 = check_and_record_attempt(cnki_home=tmp_path, warning_threshold=2)
    assert d1.allowed and d1.used == 1 and not d1.warning_reached

    # Reaching soft warning threshold warns but still allows when no hard limit is set
    d2 = check_and_record_attempt(cnki_home=tmp_path, warning_threshold=2)
    assert d2.allowed and d2.used == 2 and d2.warning_reached

    # Setting hard limit=2 blocks the 3rd attempt
    d3 = check_and_record_attempt(cnki_home=tmp_path, daily_limit=2, warning_threshold=2)
    assert not d3.allowed and d3.used == 2 and d3.remaining == 0

    # disable_limit=True allows while still recording
    d4 = check_and_record_attempt(cnki_home=tmp_path, daily_limit=2, disable_limit=True)
    assert d4.allowed and d4.used == 3

    _, count = get_today_usage(cnki_home=tmp_path)
    assert count == 3

    with pytest.raises(ValueError):
        resolve_daily_limit(0)
    with pytest.raises(ValueError):
        resolve_daily_limit(-5)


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

    with patch("cnki_search_dl_mcp.downloader.download_one", return_value=pdf1) as mock_dl:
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
