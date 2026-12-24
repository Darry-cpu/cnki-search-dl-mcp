from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

from cnki_search_dl_mcp.runtime import choose_default_browser_channel, ensure_cnki_default_profile
from cnki_search_dl_mcp.service import UnifiedCnkiService


def test_ensure_cnki_default_profile_creates_and_repairs(tmp_path: Path):
    status, target = ensure_cnki_default_profile(cnki_home=tmp_path)
    assert status == "created"
    assert target == tmp_path / "profiles" / "default"
    cfg = tmp_path / "profiles" / "config.json"
    assert json.loads(cfg.read_text(encoding="utf-8")) == {"default_profile": "default"}

    # Second call should detect existing
    status2, _ = ensure_cnki_default_profile(cnki_home=tmp_path)
    assert status2 == "existing"

    # Removing config.json should trigger repair
    cfg.unlink()
    status3, _ = ensure_cnki_default_profile(cnki_home=tmp_path)
    assert status3 == "repaired_config"
    assert cfg.is_file()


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


def test_unified_service_login_skips_ensure_login(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("CNKI_MCP_HOME", str(tmp_path))
    worker = MagicMock()
    worker.is_running = False
    worker.current_profile = None

    service = UnifiedCnkiService(worker=worker)
    with patch("cnki_search_dl_mcp.service.auth.ensure_login") as mock_ensure:
        with patch("cnki_search_dl_mcp.service.restore_browser_window"):
            res = service.login()

    assert res == {"success": True, "profile": "default"}
    mock_ensure.assert_not_called()
    worker.start.assert_called_once_with(profile="default")


def test_download_papers_auto_releases_search_lock(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("CNKI_MCP_HOME", str(tmp_path))
    worker = MagicMock()
    worker.is_running = True
    worker.current_profile = "default"

    service = UnifiedCnkiService(worker=worker)
    fake_proc = MagicMock(returncode=0, stdout="完成：自动下载成功 1 篇", stderr="")

    with patch("cnki_search_dl_mcp.service.subprocess.run", return_value=fake_proc) as mock_run:
        out = service.download_papers(
            ["https://kns.cnki.net/kcms2/article/abstract?v=test123"],
            out_dir=str(tmp_path / "pdfs"),
        )

    worker.close.assert_called_once()
    mock_run.assert_called_once()
    assert "已自动关闭检索浏览器并释放档案锁" in out
    assert "全部下载成功" in out
