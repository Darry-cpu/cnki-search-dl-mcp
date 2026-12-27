from __future__ import annotations

import json
from pathlib import Path

from cnki_search_dl_mcp.client_config import (
    SERVER_NAME,
    build_codex_toml_snippet,
    build_server_config,
    merge_mcp_config,
)


def test_merge_mcp_config_json_and_backup(tmp_path: Path):
    cfg = tmp_path / "mcp_config.json"
    cfg.write_text(
        json.dumps({"mcpServers": {"other": {"command": "echo"}}}, indent=2),
        encoding="utf-8",
    )
    servers = build_server_config(command="cnki-search-dl-mcp", browser_channel="msedge")

    status, _ = merge_mcp_config(cfg, servers)
    assert status == "updated"
    assert cfg.with_suffix(".json.bak").is_file()

    data = json.loads(cfg.read_text(encoding="utf-8"))
    assert "other" in data["mcpServers"]
    assert SERVER_NAME in data["mcpServers"]
    assert data["mcpServers"][SERVER_NAME]["env"]["CNKI_BROWSER_CHANNEL"] == "msedge"

    # Second merge without overwrite skips
    status2, _ = merge_mcp_config(cfg, servers)
    assert status2 == "skipped"


def test_merge_mcp_config_respects_mimo_key_and_jsonc_safety(tmp_path: Path):
    mimo_json = tmp_path / "mimocode.json"
    mimo_json.write_text(json.dumps({"mcp": {}}, indent=2), encoding="utf-8")
    servers = build_server_config(command="cnki-search-dl-mcp")
    status, _ = merge_mcp_config(mimo_json, servers)
    assert status == "updated"
    data = json.loads(mimo_json.read_text(encoding="utf-8"))
    assert data["mcp"][SERVER_NAME]["enabled"] is True

    jsonc = tmp_path / "mimocode.jsonc"
    jsonc.write_text('// comment\n{"mcp": {}}\n', encoding="utf-8")
    status_c, _ = merge_mcp_config(jsonc, servers)
    assert status_c == "manual"


def test_build_codex_toml_snippet():
    servers = build_server_config(command="cnki-search-dl-mcp", browser_channel="chrome")
    toml_txt = build_codex_toml_snippet(servers[SERVER_NAME])
    assert f"[mcp_servers.{SERVER_NAME}]" in toml_txt
    assert 'CNKI_BROWSER_CHANNEL = "chrome"' in toml_txt


def test_merge_mcp_config_removes_legacy_cnki_entries_keeps_single_entry(tmp_path: Path):
    cfg = tmp_path / "mcp_config.json"
    cfg.write_text(
        json.dumps(
            {
                "mcpServers": {
                    "cnki-mcp": {"command": "cnki-mcp", "args": ["serve"]},
                    "cnki-dl": {"command": "python", "args": ["-m", "cnki_downloader.server"]},
                    "other": {"command": "echo"},
                }
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    servers = build_server_config(command="cnki-search-dl-mcp")
    status, notes = merge_mcp_config(cfg, servers)
    assert status == "updated"
    assert any("已移除旧版冲突条目" in n for n in notes)

    data = json.loads(cfg.read_text(encoding="utf-8"))
    assert set(data["mcpServers"].keys()) == {"other", SERVER_NAME}
