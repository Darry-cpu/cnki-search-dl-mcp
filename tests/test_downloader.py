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


def test_engine_fallback_only_on_launch_error(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("CNKI_MCP_HOME", str(tmp_path))
    u1 = "https://kns.cnki.net/kcms2/article/abstract?v=cajonly"
    u2 = "https://kns.cnki.net/kcms2/article/abstract?v=okpaper"
    out_dir = tmp_path / "out"
    saved_pdf = out_dir / "ok.pdf"
    called_engines: list[str] = []

    def fake_try(engine, urls, out_dir, profile, delay, file_format="pdf", **kwargs):
        called_engines.append(engine["kind"])
        if engine["kind"] == "playwright":
            raise RuntimeError("Playwright Chromium executable missing")
        saved_pdf.write_bytes(b"%PDF-1.7\nok")
        return [
            dl.DownloadRecord(url=u1, status="caj_only", engine=engine["name"], error="仅提供 CAJ", retryable=False),
            dl.DownloadRecord(
                url=u2,
                status="success",
                path=str(saved_pdf),
                size_bytes=saved_pdf.stat().st_size,
                engine=engine["name"],
            ),
        ]

    with (
        patch(
            "cnki_search_dl_mcp.downloader.detect_desktop_browsers",
            return_value={"msedge": Path("/edge"), "chrome": Path("/chrome")},
        ),
        patch("cnki_search_dl_mcp.downloader.ensure_browser_path", return_value=tmp_path),
        patch("cnki_search_dl_mcp.downloader.is_profile_in_use", return_value=False),
        patch("cnki_search_dl_mcp.downloader._try_download_batch_with_engine", side_effect=fake_try),
    ):
        rc = dl.main([u1, u2, u2, "--out", str(out_dir), "--delay", "0"])

    # Playwright failed to launch -> fell back to msedge -> never retried on chrome
    assert called_engines == ["playwright", "channel"]
    assert rc == 1
    assert (out_dir / "download_manifest.json").is_file()
    failed_txt = (out_dir / "failed_urls.txt").read_text(encoding="utf-8")
    assert u1 in failed_txt and u2 not in failed_txt


def test_stop_batch_immediately_on_first_captcha_no_retry_no_desktop_open(tmp_path: Path, monkeypatch):
    """回归测试 1（撞码即停）：首篇遇验证码/频控/未登录即整批停止，不继续请求、不切浏览器重试、默认不开桌面标签页。"""
    import json
    from unittest.mock import MagicMock

    monkeypatch.setenv("CNKI_MCP_HOME", str(tmp_path))
    u1 = "https://kns.cnki.net/kcms2/article/abstract?v=p1"
    u2 = "https://kns.cnki.net/kcms2/article/abstract?v=p2"
    u3 = "https://kns.cnki.net/kcms2/article/abstract?v=p3"
    u4 = "https://kns.cnki.net/kcms2/article/abstract?v=p4"
    out_dir = tmp_path / "out"
    out_dir.mkdir(parents=True)
    pdf1 = out_dir / "p1.pdf"
    pdf1.write_bytes(b"%PDF-1.7\np1")

    attempted_urls: list[str] = []
    engine_calls: list[str] = []

    def fake_download_one(page, url, out_d, *, file_format="pdf"):
        attempted_urls.append(url)
        if url == u1:
            return pdf1
        if url == u2:
            raise dl.RiskControlError("检测到腾讯滑块验证码")
        raise AssertionError(f"Should never request {url} after captcha!")

    def fake_try(engine, urls, out_dir, profile, delay, file_format="pdf", **kwargs):
        engine_calls.append(engine["name"])
        return dl._download_urls_on_page(
            MagicMock(),
            engine["name"],
            urls,
            out_dir,
            delay=0,
            file_format=file_format,
            batch_limit=kwargs.get("batch_limit"),
            daily_limit=kwargs.get("daily_limit"),
        )

    with (
        patch(
            "cnki_search_dl_mcp.downloader.detect_desktop_browsers",
            return_value={"msedge": Path("/edge"), "chrome": Path("/chrome")},
        ),
        patch("cnki_search_dl_mcp.downloader.ensure_browser_path", return_value=tmp_path),
        patch("cnki_search_dl_mcp.downloader.is_profile_in_use", return_value=False),
        patch("cnki_search_dl_mcp.downloader.acquire_rate_limit", return_value=0.0),
        patch("cnki_search_dl_mcp.downloader.download_one", side_effect=fake_download_one),
        patch("cnki_search_dl_mcp.downloader._try_download_batch_with_engine", side_effect=fake_try),
        patch("cnki_search_dl_mcp.downloader.open_urls_in_desktop_browser") as mock_open_desktop,
    ):
        rc = dl.main([u1, u2, u3, u4, "--out", str(out_dir), "--delay", "0"])

    # 1) 仅请求了 u1 和 u2，u3/u4 绝未发起请求
    assert attempted_urls == [u1, u2]
    # 2) 仅启动了一个浏览器引擎，绝未切 Edge/Chrome 重试
    assert len(engine_calls) == 1
    # 3) 默认不自动打开桌面浏览器标签页
    mock_open_desktop.assert_not_called()
    assert rc == 1

    manifest = json.loads((out_dir / "download_manifest.json").read_text(encoding="utf-8"))
    statuses = [item["status"] for item in manifest["items"]]
    assert statuses == ["success", "captcha_blocked", "skipped_after_block", "skipped_after_block"]
    failed_txt = (out_dir / "failed_urls.txt").read_text(encoding="utf-8")
    assert u1 not in failed_txt and u2 in failed_txt and u3 in failed_txt and u4 in failed_txt


def test_permission_denied_and_no_download_button_classified_separately(tmp_path: Path, monkeypatch):
    """权限不足和无下载按钮单独分类，不误记为 captcha_blocked，且不阻断其他正常篇目。"""
    from unittest.mock import MagicMock

    monkeypatch.setenv("CNKI_MCP_HOME", str(tmp_path))
    u1 = "https://kns.cnki.net/kcms2/article/abstract?v=noperm"
    u2 = "https://kns.cnki.net/kcms2/article/abstract?v=nobtn"
    u3 = "https://kns.cnki.net/kcms2/article/abstract?v=ok"
    pdf3 = tmp_path / "ok.pdf"
    pdf3.write_bytes(b"%PDF-1.7\nok")

    def fake_dl(page, url, out_d, *, file_format="pdf"):
        if url == u1:
            raise dl.PermissionDeniedError("机构未订购该库")
        if url == u2:
            raise dl.NoDownloadButtonError("未找到 PDF 下载按钮")
        return pdf3

    with (
        patch("cnki_search_dl_mcp.downloader.acquire_rate_limit", return_value=0.0),
        patch("cnki_search_dl_mcp.downloader.download_one", side_effect=fake_dl),
    ):
        recs = dl._download_urls_on_page(
            MagicMock(), "桌面 msedge", [u1, u2, u3], tmp_path, delay=0, file_format="pdf"
        )

    assert [r.status for r in recs] == ["permission_denied", "no_download_button", "success"]
    assert all(not r.retryable for r in recs)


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


def test_unified_visual_viewport_and_opacity_visibility_checks():
    """回归测试（T1/T2/T3）：腾讯滑块与验证文案统一使用视口相交+祖先 opacity 判据，绝不再用未判视口的 is_visible()。"""
    from unittest.mock import MagicMock

    assert "安全验证" not in dl.VISIBLE_CAPTCHA_MARKERS
    assert "opacity" in dl._JS_IS_VISUALLY_ON_SCREEN
    assert "r.bottom <= 0" in dl._JS_IS_VISUALLY_ON_SCREEN
    assert "r.top < -5000" in dl._JS_IS_VISUALLY_ON_SCREEN

    page = MagicMock()
    page.evaluate.return_value = False
    assert dl.has_visible_tencent_captcha(page) is False
    assert dl.has_visible_captcha_text(page) is False
    assert dl.has_visible_verification_text(page) is False
    # 确认文本检测改走 page.evaluate 统一视口/opacity 判据，不再调用 locator.is_visible()
    page.get_by_text.assert_not_called()
    scripts = [call.args[0] for call in page.evaluate.call_args_list]
    assert all("isVisuallyOnScreen" in s for s in scripts)


def test_diagnose_playwright_browsers_detects_cache_revision_mismatch(tmp_path: Path, monkeypatch):
    """回归测试（T11/T16）：准确检出多缓存 Playwright 修订号错位。"""
    cache_default = tmp_path / "default_cache"
    cache_d = tmp_path / "d_cache"
    (cache_default / "chromium-1259").mkdir(parents=True)
    (cache_d / "chromium-1248").mkdir(parents=True)
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(cache_default))

    with (
        patch("cnki_search_dl_mcp.downloader._expected_chromium_revision", return_value="1248"),
        patch("cnki_search_dl_mcp.downloader._browser_dir_candidates", return_value=[cache_default, cache_d]),
    ):
        diag = dl.diagnose_playwright_browsers()
        assert diag["expected_revision"] == "1248"
        assert diag["matched_dir"] == cache_d
        assert any(p == cache_default and "chromium-1259" in revs for p, revs in diag["mismatched_caches"])


def test_incremental_manifest_tracks_running_then_completed(tmp_path: Path, monkeypatch):
    """回归测试（T6）：批量下载期间逐篇实时写入 state=running 清单，结束后切为 state=completed。"""
    import json
    from unittest.mock import MagicMock

    monkeypatch.setenv("CNKI_MCP_HOME", str(tmp_path))
    u1 = "https://kns.cnki.net/kcms2/article/abstract?v=inc1"
    u2 = "https://kns.cnki.net/kcms2/article/abstract?v=inc2"
    pdf = tmp_path / "inc.pdf"
    pdf.write_bytes(b"%PDF-1.7\ninc")
    seen_states: list[tuple[str, int]] = []

    def fake_dl(page, url, out_d, *, file_format="pdf"):
        mf = json.loads((out_d / "download_manifest.json").read_text(encoding="utf-8"))
        seen_states.append((mf["state"], mf["summary"]["processed"]))
        return pdf

    with (
        patch("cnki_search_dl_mcp.downloader.acquire_rate_limit", return_value=0.0),
        patch("cnki_search_dl_mcp.downloader.download_one", side_effect=fake_dl),
    ):
        recs = dl._download_urls_on_page(
            MagicMock(), "桌面 msedge", [u1, u2], tmp_path, delay=0, file_format="pdf"
        )

    assert seen_states == [("running", 0), ("running", 1)]
    assert len(recs) == 2
    dl.write_download_manifest(tmp_path, recs, file_format="pdf", browser_chain=["桌面 msedge"], state="completed")
    final_mf = json.loads((tmp_path / "download_manifest.json").read_text(encoding="utf-8"))
    assert final_mf["state"] == "completed" and final_mf["summary"]["succeeded"] == 2
