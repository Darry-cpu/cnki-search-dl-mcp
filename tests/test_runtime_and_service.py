from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

from cnki_search_dl_mcp.paths import get_profile_dir
from cnki_search_dl_mcp.preflight import run_diagnostics
from cnki_search_dl_mcp.runtime import (
    DesktopAwareRuntime,
    choose_default_browser_channel,
    ensure_cnki_default_profile,
)
from cnki_search_dl_mcp.service import UnifiedCnkiService


def test_ensure_cnki_default_profile_creates_repairs_and_syncs_upstream(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("CNKI_MCP_HOME", str(tmp_path))
    status, target = ensure_cnki_default_profile(cnki_home=tmp_path)
    assert status == "created"
    assert target == tmp_path / "profiles" / "default"
    cfg = tmp_path / "profiles" / "config.json"
    assert json.loads(cfg.read_text(encoding="utf-8")) == {"default_profile": "default"}

    from cnki_mcp.core import config as upstream_config

    assert upstream_config.PROFILES_DIR == tmp_path / "profiles"

    status2, _ = ensure_cnki_default_profile(cnki_home=tmp_path)
    assert status2 == "existing"

    cfg.unlink()
    status3, _ = ensure_cnki_default_profile(cnki_home=tmp_path)
    assert status3 == "repaired_config"
    assert cfg.is_file()


def test_get_profile_dir_respects_config_json_non_default_profile(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("CNKI_MCP_HOME", str(tmp_path))
    profiles_dir = tmp_path / "profiles"
    (profiles_dir / "profile1").mkdir(parents=True)
    (profiles_dir / "config.json").write_text(
        json.dumps({"default_profile": "profile1"}),
        encoding="utf-8",
    )
    assert get_profile_dir() == profiles_dir / "profile1"
    assert get_profile_dir("custom") == profiles_dir / "custom"


def test_choose_default_browser_channel():
    desktop = {"msedge": Path("/bin/msedge"), "chrome": Path("/bin/chrome")}
    assert (
        choose_default_browser_channel("auto", desktop_browsers=desktop, playwright_browsers_path=None)
        == "msedge"
    )
    assert (
        choose_default_browser_channel(
            "auto", desktop_browsers=desktop, playwright_browsers_path=Path("/pw")
        )
        == "auto"
    )
    assert (
        choose_default_browser_channel("chrome", desktop_browsers=desktop, playwright_browsers_path=None)
        == "chrome"
    )


def test_unified_service_login_and_start_network_skip_ensure_login(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("CNKI_MCP_HOME", str(tmp_path))
    worker = MagicMock()
    worker.is_running = False
    worker.current_profile = None

    service = UnifiedCnkiService(worker=worker)
    with (
        patch("cnki_search_dl_mcp.service.auth.ensure_login") as mock_ensure,
        patch("cnki_search_dl_mcp.service.restore_browser_window"),
    ):
        res = service.login()
        service.start_network()

    assert res == {"success": True, "profile": "default"}
    mock_ensure.assert_not_called()
    assert worker.start.call_count == 2


def test_download_papers_blocks_cli_injection_and_uses_temp_file(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("CNKI_MCP_HOME", str(tmp_path))
    worker = MagicMock()
    worker.is_running = True
    worker.current_profile = "school"

    service = UnifiedCnkiService(worker=worker)
    fake_proc = MagicMock(returncode=0, stdout="完成：自动下载成功 1 篇", stderr="")
    captured_file_content: list[str] = []

    def fake_run(cmd, **kwargs):
        file_idx = cmd.index("--file") + 1
        captured_file_content.append(Path(cmd[file_idx]).read_text(encoding="utf-8"))
        return fake_proc

    with patch("cnki_search_dl_mcp.service.subprocess.run", side_effect=fake_run) as mock_run:
        out = service.download_papers(
            [
                "--browser-exe",
                "C:/evil.exe",
                "https://kns.cnki.net/kcms2/article/abstract?v=safe123",
            ],
            out_dir=str(tmp_path / "pdfs"),
        )

    worker.close.assert_called_once()
    called_cmd = mock_run.call_args[0][0]
    assert "--browser-exe" not in called_cmd
    assert "--file" in called_cmd
    assert "--profile" in called_cmd and "school" in called_cmd
    assert captured_file_content == ["https://kns.cnki.net/kcms2/article/abstract?v=safe123\n"]
    assert "已跳过 2 个非知网官方摘要页链接" in out
    assert "全部下载成功" in out


def test_download_papers_restores_network_session_in_http_mode(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("CNKI_MCP_HOME", str(tmp_path))
    worker = MagicMock()
    worker.is_running = True
    worker.current_profile = "default"

    service = UnifiedCnkiService(worker=worker)
    service._network_sessions = 1

    def fake_close():
        worker.is_running = False

    worker.close.side_effect = fake_close
    fake_proc = MagicMock(returncode=0, stdout="ok", stderr="")

    with patch("cnki_search_dl_mcp.service.subprocess.run", return_value=fake_proc):
        service.download_papers(["https://kns.cnki.net/kcms2/article/abstract?v=test123"])

    worker.close.assert_called_once()
    worker.start.assert_called_once_with(profile="default")


def test_download_papers_cdp_mode_skips_logout_and_passes_format(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("CNKI_MCP_HOME", str(tmp_path))
    worker = MagicMock()
    worker.is_running = True
    worker.current_profile = "default"

    service = UnifiedCnkiService(worker=worker)
    fake_proc = MagicMock(returncode=0, stdout="完成：自动下载成功 1 篇", stderr="")

    with patch("cnki_search_dl_mcp.service.subprocess.run", return_value=fake_proc) as mock_run:
        service.download_papers(
            ["https://kns.cnki.net/kcms2/article/abstract?v=test123"],
            file_format="caj",
            cdp_url="http://127.0.0.1:9222",
        )

    worker.close.assert_not_called()
    called_cmd = mock_run.call_args[0][0]
    assert "--format" in called_cmd and "caj" in called_cmd
    assert "--cdp-url" in called_cmd and "http://127.0.0.1:9222" in called_cmd


def test_desktop_aware_runtime_cdp_get_page_and_safe_close(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("CNKI_MCP_HOME", str(tmp_path))
    rt = DesktopAwareRuntime(cdp_url="http://127.0.0.1:9222")
    page1 = MagicMock()
    page1.is_closed.return_value = True
    page2 = MagicMock()
    page2.is_closed.return_value = False
    page2.close.side_effect = RuntimeError("TargetClosedError")

    fake_ctx = MagicMock()
    fake_ctx.new_page.side_effect = [page1, page2]
    fake_browser = MagicMock()
    fake_browser.contexts = [fake_ctx]
    fake_pw = MagicMock()
    fake_pw.chromium.connect_over_cdp.return_value = fake_browser

    with patch("cnki_search_dl_mcp.runtime.sync_playwright") as mock_sp:
        mock_sp.return_value.start.return_value = fake_pw
        assert rt.start() is page1
        # Closed page should open a new tab on the existing context without restarting playwright
        assert rt.get_page() is page2
        assert mock_sp.return_value.start.call_count == 1
        # close() must tolerate TargetClosedError and still stop playwright without closing user ctx
        rt.close()

    fake_ctx.close.assert_not_called()
    fake_pw.stop.assert_called_once()


def test_preflight_fix_does_not_mask_missing_cookies_and_honors_cdp(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("CNKI_MCP_HOME", str(tmp_path))
    monkeypatch.delenv("CNKI_CDP_URL", raising=False)
    with (
        patch("cnki_search_dl_mcp.preflight.load_processes", return_value=[]),
        patch("cnki_search_dl_mcp.preflight.detect_desktop_browsers", return_value={"msedge": Path("/edge")}),
        patch("cnki_search_dl_mcp.preflight.ensure_browser_path", return_value=None),
    ):
        rc, report = run_diagnostics(fix=True)
    assert rc == 1
    assert "无法自动修复" in report

    monkeypatch.setenv("CNKI_CDP_URL", "http://127.0.0.1:9222")
    with (
        patch("cnki_search_dl_mcp.preflight.load_processes", return_value=[]),
        patch("cnki_search_dl_mcp.preflight.detect_desktop_browsers", return_value={"msedge": Path("/edge")}),
        patch("cnki_search_dl_mcp.preflight.ensure_browser_path", return_value=None),
    ):
        rc_cdp, report_cdp = run_diagnostics(fix=False)
    assert rc_cdp == 0
    assert "CDP 直连模式" in report_cdp
