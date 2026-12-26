from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import MagicMock

from cnki_search_dl_mcp.server import create_unified_server
from cnki_search_dl_mcp.service import UnifiedCnkiService


def test_unified_server_registers_all_search_and_download_tools(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("CNKI_MCP_HOME", str(tmp_path))
    service = UnifiedCnkiService(worker=MagicMock())
    server = create_unified_server(transport="stdio", service=service)

    tools = asyncio.run(server.list_tools())
    tool_names = {t.name for t in tools}

    expected = {
        "easy-search",
        "advanced-search",
        "get-info-from-url",
        "get-info-by-detail",
        "list-journal",
        "search-issn",
        "check-journal-index",
        "login",
        "logout",
        "download-papers",
        "check-status",
    }
    assert expected.issubset(tool_names)
