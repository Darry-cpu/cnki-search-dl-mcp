"""Build the unified FastMCP server exposing both CNKI search and PDF download tools."""
from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from mcp.server.fastmcp import FastMCP

from .service import UnifiedCnkiService

NETWORK_TRANSPORTS = {"http", "sse"}
SUPPORTED_TRANSPORTS = NETWORK_TRANSPORTS | {"stdio"}


def create_unified_server(
    transport: str = "stdio",
    *,
    host: str = "127.0.0.1",
    port: int = 7788,
    service: UnifiedCnkiService | None = None,
) -> FastMCP[Any]:
    """Create one unified MCP server for CNKI search, metadata, PDF download, and diagnostics."""
    if transport not in SUPPORTED_TRANSPORTS:
        supported = ", ".join(sorted(SUPPORTED_TRANSPORTS))
        raise ValueError(f"unsupported transport {transport!r}; supported: {supported}")

    tool_service = service or UnifiedCnkiService()

    @asynccontextmanager
    async def lifespan(_: FastMCP[Any]) -> AsyncIterator[None]:
        if transport in NETWORK_TRANSPORTS:
            await asyncio.to_thread(tool_service.start_network)
        try:
            yield
        finally:
            close_service = (
                tool_service.close_network
                if transport in NETWORK_TRANSPORTS
                else tool_service.close
            )
            await asyncio.to_thread(close_service)

    server = FastMCP(
        name="cnki-search-dl",
        instructions=(
            "Unified CNKI MCP server for academic literature search, metadata retrieval, "
            "journal indexing/impact-factor queries (`check-journal-index`, with strict exact-match "
            "and year-qualified tags), PDF/CAJ downloading (`download-papers`), and read-only "
            "environment diagnostics (`check-status`). Uses isolated profile `~/.cnki-search-dl-mcp` "
            "by default so it does not conflict with legacy `cnki-mcp`. Call `login` once to open "
            "the persistent browser (or set `CNKI_CDP_URL` to attach to an already-open Chrome). "
            "`download-papers` enforces default hard limits (500/batch, 3000/day) and global rate "
            "limiting, and stops the entire batch immediately upon hitting captcha, rate limit, "
            "or unauthenticated state without multi-browser retries or auto-opening desktop tabs."
        ),
        host=host,
        port=port,
        lifespan=lifespan,
    )
    if host not in {"127.0.0.1", "localhost", "::1"}:
        server.settings.transport_security = None

    # Search & metadata tools (from cnki-mcp + journal indexing)
    server.tool(name="easy-search")(tool_service.easy_search)
    server.tool(name="advanced-search")(tool_service.advanced_search)
    server.tool(name="get-info-from-url")(tool_service.get_info_from_url)
    server.tool(name="get-info-by-detail")(tool_service.get_info_by_detail)
    server.tool(name="list-journal")(tool_service.list_journal)
    server.tool(name="search-issn")(tool_service.search_issn)
    server.tool(name="check-journal-index")(tool_service.check_journal_index)

    # PDF download & diagnostics tools
    server.tool(name="download-papers")(tool_service.download_papers)
    server.tool(name="check-status")(tool_service.check_status)

    if transport == "stdio":
        server.tool(name="login")(tool_service.login)
        server.tool(name="logout")(tool_service.logout)
        server.resource(
            "profile://list",
            name="list-profiles",
            description="List CNKI browser profiles available for the login tool.",
        )(tool_service.list_profiles)

    return server


__all__ = ["SUPPORTED_TRANSPORTS", "create_unified_server"]
