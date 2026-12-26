from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

from cnki_search_dl_mcp import downloader as dl


def test_is_valid_cnki_url():
    assert dl.is_valid_cnki_url(
        "https://kns.cnki.net/kcms2/article/abstract?v=abc123&uniplatform=NZKPT"
    )
    assert dl.is_valid_cnki_url(
        "https://kns.cnki.net/kcms2/article/abstract?uniplatform=NZKPT&v=abc123"
    )
    assert dl.is_valid_cnki_url(
        "https://chn.oversea.cnki.net/kcms2/article/abstract?v=xyz"
    )
    assert not dl.is_valid_cnki_url("https://kns.cnki.net/kcms2/article/abstract?uniplatform=NZKPT")
    assert not dl.is_valid_cnki_url("https://kns.cnki.net/kcms2/article/abstract?v=")
    assert not dl.is_valid_cnki_url("https://evil.example.com/kcms2/article/abstract?v=1")
    assert not dl.is_valid_cnki_url("https://fake-cnki.net/kcms2/article/abstract?v=1")
    assert not dl.is_valid_cnki_url("https://kns.cnki.net/other/path")
    assert not dl.is_valid_cnki_url("ftp://kns.cnki.net/kcms2/article/abstract?v=1")


def test_build_browser_plan_auto_and_preferences():
    desktop = {"msedge": Path("/bin/msedge"), "chrome": Path("/bin/chrome")}

    plan_auto = dl.build_browser_plan("auto", desktop_browsers=desktop, has_playwright_chromium=True)
    assert [e["kind"] for e in plan_auto] == ["playwright", "channel", "channel"]
    assert plan_auto[1]["value"] == "msedge"
    assert plan_auto[2]["value"] == "chrome"

    plan_edge = dl.build_browser_plan("msedge", desktop_browsers=desktop, has_playwright_chromium=False)
    assert [(e["kind"], e["value"]) for e in plan_edge] == [
        ("channel", "msedge"),
        ("channel", "chrome"),
    ]

    plan_sys = dl.build_browser_plan("system", desktop_browsers=desktop, has_playwright_chromium=True)
    assert len(plan_sys) == 1 and plan_sys[0]["kind"] == "system"

    plan_exe = dl.build_browser_plan(
        "auto", browser_exe="/custom/browser", desktop_browsers=desktop, has_playwright_chromium=True
    )
    assert len(plan_exe) == 1 and plan_exe[0]["kind"] == "exe"

    plan_cdp = dl.build_browser_plan(
        "auto",
        desktop_browsers=desktop,
        has_playwright_chromium=True,
        cdp_url="http://127.0.0.1:9222",
    )
    assert len(plan_cdp) == 1 and plan_cdp[0]["kind"] == "cdp"
    assert plan_cdp[0]["value"] == "http://127.0.0.1:9222"


def test_safe_filename():
    assert dl._safe_filename('a<b>c:d/e\\f|g?h*i.pdf') == "a_b_c_d_e_f_g_h_i.pdf"
    assert dl._safe_filename("   ") == "未命名"


def test_validate_downloaded_file_checks_magic_and_cleans_fake_pdf(tmp_path: Path):
    good = tmp_path / "good.pdf"
    good.write_bytes(b"%PDF-1.7\ncontent")
    dl.validate_downloaded_file(good)
    assert good.is_file()

    fake = tmp_path / "fake.pdf"
    fake.write_text("<html><body>安全验证</body></html>", encoding="utf-8")
    with pytest.raises(dl.RiskControlError):
        dl.validate_downloaded_file(fake)
    assert not fake.exists()

    empty = tmp_path / "empty.pdf"
    empty.write_bytes(b"")
    with pytest.raises(dl.RiskControlError):
        dl.validate_downloaded_file(empty)
    assert not empty.exists()


def test_multi_engine_retry_preserves_permanent_failures(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("CNKI_MCP_HOME", str(tmp_path))
    u1 = "https://kns.cnki.net/kcms2/article/abstract?v=cajonly"
    u2 = "https://kns.cnki.net/kcms2/article/abstract?v=riskthenok"
    out_dir = tmp_path / "out"
    saved_pdf = out_dir / "ok.pdf"

    def fake_try(engine, urls, out_dir, profile, delay, file_format="pdf", **kwargs):
        if engine["kind"] == "playwright":
            return [
                dl.DownloadRecord(url=u1, status="caj_only", engine=engine["name"], error="仅提供 CAJ", retryable=False),
                dl.DownloadRecord(url=u2, status="captcha_blocked", engine=engine["name"], error="命中风控", retryable=True),
            ]
        saved_pdf.write_bytes(b"%PDF-1.7\nok")
        return [
            dl.DownloadRecord(
                url=u2,
                status="success",
                path=str(saved_pdf),
                size_bytes=saved_pdf.stat().st_size,
                engine=engine["name"],
            )
        ]

    with (
        patch("cnki_search_dl_mcp.downloader.detect_desktop_browsers", return_value={"msedge": Path("/edge")}),
        patch("cnki_search_dl_mcp.downloader.ensure_browser_path", return_value=tmp_path),
        patch("cnki_search_dl_mcp.downloader.is_profile_in_use", return_value=False),
        patch("cnki_search_dl_mcp.downloader._try_download_batch_with_engine", side_effect=fake_try),
    ):
        rc = dl.main([u1, u2, u2, "--out", str(out_dir), "--delay", "0"])

    # u2 succeeded, u1 permanently failed -> partial success (rc=1), manifest + failed_urls.txt written!
    assert rc == 1
    assert (out_dir / "download_manifest.json").is_file()
    failed_txt = (out_dir / "failed_urls.txt").read_text(encoding="utf-8")
    assert u1 in failed_txt and u2 not in failed_txt


def test_ensure_browser_path_returns_none_on_revision_mismatch(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("PLAYWRIGHT_BROWSERS_PATH", raising=False)
    (tmp_path / "chromium-1259").mkdir()
    with (
        patch("cnki_search_dl_mcp.downloader._expected_chromium_revision", return_value="1260"),
        patch("cnki_search_dl_mcp.downloader._browser_dir_candidates", return_value=[tmp_path]),
    ):
        assert dl.ensure_browser_path() is None

    (tmp_path / "chromium-1260").mkdir()
    with (
        patch("cnki_search_dl_mcp.downloader._expected_chromium_revision", return_value="1260"),
        patch("cnki_search_dl_mcp.downloader._browser_dir_candidates", return_value=[tmp_path]),
    ):
        assert dl.ensure_browser_path() == tmp_path
