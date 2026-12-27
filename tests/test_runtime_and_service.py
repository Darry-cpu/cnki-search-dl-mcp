from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

from cnki_search_dl_mcp.paths import DEFAULT_CNKI_HOME_DIRNAME, get_cnki_home, get_profile_dir
from cnki_search_dl_mcp.preflight import classify_processes, run_diagnostics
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
    assert "--open-in-desktop" not in called_cmd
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


def test_preflight_fix_never_kills_legacy_cnki_mcp_or_its_browser(tmp_path: Path, monkeypatch):
    """回归测试 3（fix 不动旧服务）：新旧档案隔离；doctor --fix / check-status(fix=true) 绝不杀旧版 cnki-mcp 及其浏览器。"""
    monkeypatch.delenv("CNKI_MCP_HOME", raising=False)
    assert get_cnki_home().name == DEFAULT_CNKI_HOME_DIRNAME == ".cnki-search-dl-mcp"

    own_home = tmp_path / ".cnki-search-dl-mcp"
    legacy_home = tmp_path / ".cnki-mcp"
    monkeypatch.setenv("CNKI_MCP_HOME", str(own_home))
    (own_home / "profiles" / "default" / "Default" / "Network").mkdir(parents=True)
    (own_home / "profiles" / "default" / "Default" / "Network" / "Cookies").write_bytes(b"ok")

    fake_procs = [
        # 旧版 cnki-mcp 服务及其活链浏览器（绝对不可被杀）
        {
            "ProcessId": 1001,
            "ParentProcessId": 10,
            "Name": "cnki-mcp.exe",
            "CreationDate": "/Date(1700000000000)/",
            "CommandLine": "cnki-mcp serve --transport stdio",
        },
        {
            "ProcessId": 1002,
            "ParentProcessId": 1001,
            "Name": "msedge.exe",
            "CreationDate": "/Date(1700000001000)/",
            "CommandLine": f'msedge.exe --user-data-dir="{legacy_home / "profiles" / "default"}"',
        },
        # 新版 cnki-search-dl-mcp 的旧重复实例（应被清理）与当前实例（应保留）
        {
            "ProcessId": 2001,
            "ParentProcessId": 10,
            "Name": "cnki-search-dl-mcp.exe",
            "CreationDate": "/Date(1700000002000)/",
            "CommandLine": "cnki-search-dl-mcp serve --transport stdio",
        },
        {
            "ProcessId": 2002,
            "ParentProcessId": 10,
            "Name": "cnki-search-dl-mcp.exe",
            "CreationDate": "/Date(1700000003000)/",
            "CommandLine": "cnki-search-dl-mcp serve --transport stdio",
        },
        # 指向新版独立档案的孤儿浏览器（应被清理）
        {
            "ProcessId": 3001,
            "ParentProcessId": 99999,
            "Name": "msedge.exe",
            "CreationDate": "/Date(1700000004000)/",
            "CommandLine": f'msedge.exe --user-data-dir="{own_home / "profiles" / "default"}"',
        },
    ]

    killed_pids: list[int] = []

    def fake_kill(pid: int) -> bool:
        killed_pids.append(pid)
        return True

    with (
        patch("cnki_search_dl_mcp.preflight.load_processes", return_value=fake_procs),
        patch("cnki_search_dl_mcp.preflight.detect_desktop_browsers", return_value={"msedge": Path("/edge")}),
        patch("cnki_search_dl_mcp.preflight.ensure_browser_path", return_value=None),
        patch("cnki_search_dl_mcp.preflight.kill_pid", side_effect=fake_kill),
    ):
        rc, report = run_diagnostics(fix=True, current_pid=2002)

    assert rc == 0
    assert sorted(killed_pids) == [2001, 3001]
    assert 1001 not in killed_pids
    assert 1002 not in killed_pids
    assert "不会终止旧版服务" in report

    # 即使显式把 CNKI_MCP_HOME 指回旧目录，classify_processes 仍保护旧版 cnki-mcp 及其子浏览器
    info_shared = classify_processes(fake_procs, current_pid=2002, cnki_home=legacy_home)
    assert 1001 in info_shared["legacy_servers"]
    assert 1001 not in info_shared["mcp_dup"]
    assert 1002 not in info_shared["orphans"]


def test_advanced_search_blocks_cjk_space_concatenation(tmp_path: Path, monkeypatch):
    """回归测试（T5）：advanced-search 拦截中文多词空格拼接，防止静默召回无关高被引文献。"""
    import pytest

    monkeypatch.setenv("CNKI_MCP_HOME", str(tmp_path))
    worker = MagicMock()
    service = UnifiedCnkiService(worker=worker)

    with pytest.raises(ValueError, match="静默召回无关"):
        service.advanced_search(keywords="旅游合同解除 必要费用 退还 举证")
    with pytest.raises(ValueError, match="静默召回无关"):
        service.advanced_search(subject="行政犯 轻罪治理")
    worker.call.assert_not_called()

    # 单个中文词与英文多词短语应正常放行
    worker.call.return_value = []
    assert service.advanced_search(subject="旅游合同解除", abstract="必要费用") == []
    assert service.advanced_search(subject="machine learning") == []
    assert worker.call.call_count == 2


def test_runtime_start_fails_fast_when_profile_lock_held(tmp_path: Path, monkeypatch):
    """回归测试（T9）：档案锁被占用时立即报错指明锁占用，不再卡满 30 秒变成超时。"""
    import pytest
    from cnki_mcp.core.exceptions import CnkiMcpError

    monkeypatch.setenv("CNKI_MCP_HOME", str(tmp_path))
    monkeypatch.delenv("CNKI_CDP_URL", raising=False)
    rt = DesktopAwareRuntime()

    with (
        patch("cnki_search_dl_mcp.runtime.is_profile_in_use", return_value=True),
        patch("cnki_search_dl_mcp.runtime.sync_playwright") as mock_sp,
    ):
        with pytest.raises(CnkiMcpError, match="档案锁被占用"):
            rt.start()
        mock_sp.assert_not_called()


def test_download_papers_background_and_headless_options(tmp_path: Path, monkeypatch):
    """回归测试（T6/T8）：支持 background=True 秒级返回防 30s 超时，以及可选 headless=True。"""
    monkeypatch.setenv("CNKI_MCP_HOME", str(tmp_path))
    worker = MagicMock()
    worker.is_running = False
    worker.current_profile = "default"
    service = UnifiedCnkiService(worker=worker)

    fake_bg = MagicMock(pid=42424)
    out_dir = tmp_path / "bg_out"
    with patch("cnki_search_dl_mcp.service.subprocess.Popen", return_value=fake_bg) as mock_popen:
        res = service.download_papers(
            ["https://kns.cnki.net/kcms2/article/abstract?v=bg1"],
            out_dir=str(out_dir),
            headless=True,
            background=True,
        )

    assert "PID=42424" in res
    assert "download_manifest.json" in res
    cmd = mock_popen.call_args[0][0]
    assert "--headless" in cmd
    assert (out_dir / ".cnki_bg_urls.txt").is_file()
