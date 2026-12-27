"""Unified CNKI service combining search, journal indexing, anti-deadlock login, PDF/CAJ download, and diagnostics."""
from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from cnki_mcp.core import auth
from cnki_mcp.core.browser_worker import BrowserWorker
from cnki_mcp.server.search_cache import SearchResultCache
from cnki_mcp.server.tool_registry import McpToolService

from .downloader import ensure_browser_path, is_valid_cnki_url
from .journal_index import query_journal_index_on_page
from .paths import ensure_cnki_default_profile, get_default_out_dir, sync_upstream_cnki_config
from .preflight import run_diagnostics
from .quota import acquire_rate_limit, install_upstream_rate_limiter
from .runtime import DesktopAwareRuntime, restore_browser_window

DOWNLOAD_TIMEOUT_SECONDS = 3600
SEARCH_CACHE_TTL_SECONDS = 3600.0
_CJK_MULTIWORD_SPACE_RE = re.compile(r"[\u4e00-\u9fff]\s+[\u4e00-\u9fff]")


def _validate_advanced_search_field(field_name: str, value: str | None) -> None:
    """Reject space-joined multi-word Chinese queries that cause CNKI to silently recall irrelevant papers."""
    if not value:
        return
    if _CJK_MULTIWORD_SPACE_RE.search(value.strip()):
        raise ValueError(
            f"参数 {field_name}={value!r} 中包含以空格拼接的多个中文词。"
            "知网专业检索会将其拼成字面短语导致静默召回无关高被引文献而不报错！"
            "请拆分到不同字段（如 subject='旅游合同解除', abstract='必要费用'）或改用 easy-search。"
        )


class UnifiedCnkiService(McpToolService):
    """McpToolService with desktop/CDP fallback, anti-deadlock login, journal index query, and PDF/CAJ download."""

    def __init__(
        self,
        *,
        worker: BrowserWorker | None = None,
        cache: SearchResultCache | None = None,
    ) -> None:
        install_upstream_rate_limiter()
        if os.environ.get("CNKI_CDP_URL"):
            sync_upstream_cnki_config()
        else:
            ensure_cnki_default_profile()
        resolved_worker = (
            worker
            if worker is not None
            else BrowserWorker(runtime_factory=DesktopAwareRuntime)
        )
        resolved_cache = (
            cache
            if cache is not None
            else SearchResultCache(ttl_seconds=SEARCH_CACHE_TTL_SECONDS)
        )
        super().__init__(worker=resolved_worker, cache=resolved_cache)

    def start_network(self) -> None:
        """Start the shared browser for HTTP/SSE transports without headless ensure_login deadlock."""
        with self._network_lock:
            ensure_cnki_default_profile()
            profile = auth.require_profile()
            if self._network_sessions > 0:
                if not self.worker.is_running or self.worker.current_profile != profile:
                    raise RuntimeError("network browser lease state is inconsistent")
                self._network_sessions += 1
                return
            self.worker.start(profile=profile)
            self._network_sessions = 1

    def login(self, profile: str | None = None) -> dict[str, Any]:
        """Log in or select a profile and start its persistent browser without headless lock contention."""
        ensure_cnki_default_profile()
        resolved_profile = auth.require_profile(profile)
        if self.worker.is_running and self.worker.current_profile == resolved_profile:
            return {"success": True, "profile": resolved_profile}

        # Skip upstream auth.ensure_login() which spawns a separate headless persistent context
        # against the same profile directory and can deadlock on Chromium's singleton lockfile.
        self.worker.start(profile=resolved_profile)
        self.worker.call(
            lambda page: page.goto(
                "https://www.cnki.net/",
                wait_until="domcontentloaded",
                timeout=30 * 1000,
            )
        )
        self.worker.call(lambda page: page.bring_to_front())
        restore_browser_window()
        return {"success": True, "profile": resolved_profile}

    def advanced_search(
        self,
        title: str | None = None,
        author: str | None = None,
        year_from: int | None = None,
        year_to: int | None = None,
        journal: str | None = None,
        keywords: str | None = None,
        subject: str | None = None,
        abstract: str | None = None,
        institution: str | None = None,
        fund: str | None = None,
        doi: str | None = None,
        document_type: str | None = None,
        source_types: list[str] | None = None,
        sort_by: str | None = None,
        limit: int = 10,
    ) -> list[dict[str, Any]]:
        """知网结构化专业检索（严格区分 subject 与 keywords 语义，拦截中文多词空格拼接防静默失真）。

        重要字段语义说明：
        - `subject`（SU=主题：覆盖篇名+关键词+摘要）：**法学与社科主题检索默认首选**。
        - `keywords`（KY=作者标引关键词）：极窄口径，切勿替代 `subject`；误用或填入多词空格拼接会静默召回无关高被引文献。
        - 严禁在同一个中文检索字段（`subject` / `keywords`）中用空格拼接多个词；多概念请拆分到不同字段（如 `subject` + `abstract` / `title`）或改用 `easy-search`。
        - 检索返回的知网 `v=` 链接具有时效性（通常约 10–30 分钟），拿到 URL 后建议尽快下载。
        """
        _validate_advanced_search_field("subject", subject)
        _validate_advanced_search_field("keywords", keywords)
        return super().advanced_search(
            title=title,
            author=author,
            year_from=year_from,
            year_to=year_to,
            journal=journal,
            keywords=keywords,
            subject=subject,
            abstract=abstract,
            institution=institution,
            fund=fund,
            doi=doi,
            document_type=document_type,
            source_types=source_types,
            sort_by=sort_by,
            limit=limit,
        )

    def list_journal(
        self,
        issn: str,
        year: int,
        vol: int | str,
    ) -> dict[str, Any]:
        """List complete metadata for one journal issue (throttled by the global shared rate limiter)."""
        acquire_rate_limit()
        return super().list_journal(issn=issn, year=year, vol=vol)

    def search_issn(self, journal: str) -> dict[str, str]:
        """Resolve an exact journal name to its canonical name and ISSN (globally rate-limited)."""
        acquire_rate_limit()
        return super().search_issn(journal=journal)

    def check_journal_index(self, query: str) -> dict[str, Any]:
        """Query a journal's CNKI indexing databases (with year scopes) and impact factors.

        Returns a clearly labeled candidate list (`非精确匹配`) instead of guessing when no exact match exists.

        Args:
            query: Journal name (e.g. "法学研究"), ISSN, CN number, or `navi.cnki.net/knavi/detail` URL.
        """
        acquire_rate_limit()
        return self.worker.call(lambda page: query_journal_index_on_page(page, query))

    def download_papers(
        self,
        urls: list[str],
        out_dir: str | None = None,
        file_format: str = "pdf",
        browser: str | None = None,
        cdp_url: str | None = None,
        delay: float = 4.0,
        batch_limit: int | None = None,
        daily_limit: int | None = None,
        open_in_desktop_on_block: bool = False,
        headless: bool = False,
        background: bool = False,
        auto_release_lock: bool = True,
    ) -> str:
        """Download CNKI article PDF/CAJ files with stop-on-first-block safety, hard limits, and live manifest tracking.

        Args:
            urls: List of official CNKI article abstract URLs (kns.cnki.net / *.cnki.net).
            out_dir: Output directory for downloaded files (defaults to ~/Downloads/知网文献).
            file_format: Desired format: "pdf" (default), "caj", or "auto" (PDF preferred, fallback to CAJ).
            browser: Preferred browser (auto / msedge / chrome / playwright / system).
            cdp_url: Optional CDP endpoint (e.g. http://127.0.0.1:9222) to reuse an already-open Chrome.
            delay: Delay in seconds between downloads (default 4.0).
            batch_limit: Single-batch hard limit (default 500; also via CNKI_BATCH_LIMIT).
            daily_limit: Local daily attempt hard limit (default 3000; also via CNKI_DAILY_LIMIT; soft warn at 100).
            open_in_desktop_on_block: Explicitly open blocked URLs in desktop browser (default False; capped at 5 tabs).
            headless: Run browser headless (default False; headless may trigger CNKI captcha more easily).
            background: Spawn downloader in background and return immediately (<1s) with manifest/log paths to avoid 30s MCP client timeouts on multi-paper batches.
            auto_release_lock: Automatically close the active search browser before downloading (ignored in CDP mode).
        """
        if not urls:
            return "请提供至少一个知网文章摘要页 URL。"

        if batch_limit is not None and batch_limit < 1:
            return "参数 batch_limit 必须为正整数（>= 1）。"
        if daily_limit is not None and daily_limit < 1:
            return "参数 daily_limit 必须为正整数（>= 1）。"
        safe_delay = max(0.0, float(delay))

        valid_urls: list[str] = []
        rejected_urls: list[str] = []
        for raw_u in urls:
            u = (raw_u or "").strip()
            if not u:
                continue
            if is_valid_cnki_url(u):
                valid_urls.append(u)
            else:
                rejected_urls.append(u)
        valid_urls = list(dict.fromkeys(valid_urls))

        if not valid_urls:
            return (
                "未发现合法的知网官方摘要页 URL（仅放行 kns.cnki.net / *.cnki.net 下的 "
                "kcms2/article/abstract?v=... 链接）。"
            )

        effective_cdp = (cdp_url or os.environ.get("CNKI_CDP_URL") or "").strip() or None
        active_profile = self.worker.current_profile
        was_network_session = False
        released_note = ""

        if not effective_cdp and auto_release_lock and self.worker.is_running:
            with self._network_lock:
                was_network_session = self._network_sessions > 0
            self.logout()
            released_note = "[已自动关闭检索浏览器并释放档案锁，下载器将直接复用机构登录态]\n"

        effective_browser = (
            browser
            or os.environ.get("CNKI_DL_BROWSER")
            or os.environ.get("CNKI_BROWSER_CHANNEL")
            or "auto"
        ).strip()
        effective_format = (file_format or "pdf").strip().lower()
        if effective_format not in ("pdf", "caj", "auto"):
            effective_format = "pdf"

        # Pass URLs via a temporary UTF-8 file to prevent CLI argument injection and Windows
        # command-line length overflow on large batches with long CNKI `v=` tokens.
        # Redirect subprocess stdout/stderr to a regular temp file (and stdin to DEVNULL) so
        # lingering browser helper processes on Windows can never hold open an anonymous pipe
        # and stall subprocess.run() after downloader exits.
        tmp_urls_path: Path | None = None
        tmp_log_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                prefix="cnki_urls_",
                suffix=".txt",
                delete=False,
            ) as f:
                f.write("\n".join(valid_urls) + "\n")
                tmp_urls_path = Path(f.name)

            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                prefix="cnki_dl_log_",
                suffix=".txt",
                delete=False,
            ) as lf:
                tmp_log_path = Path(lf.name)

            cmd = [
                sys.executable,
                "-m",
                "cnki_search_dl_mcp.downloader",
                "--file",
                str(tmp_urls_path),
                "--format",
                effective_format,
                "--browser",
                effective_browser,
                "--delay",
                str(safe_delay),
            ]
            if active_profile:
                cmd += ["--profile", active_profile]
            if out_dir:
                cmd += ["--out", out_dir]
            if effective_cdp:
                cmd += ["--cdp-url", effective_cdp]
            if batch_limit is not None:
                cmd += ["--batch-limit", str(batch_limit)]
            if daily_limit is not None:
                cmd += ["--daily-limit", str(daily_limit)]
            if open_in_desktop_on_block:
                cmd += ["--open-in-desktop"]
            if headless:
                cmd += ["--headless"]

            env = os.environ.copy()
            browser_dir = ensure_browser_path()
            if browser_dir is not None:
                env["PLAYWRIGHT_BROWSERS_PATH"] = str(browser_dir)
            env.setdefault("PYTHONIOENCODING", "utf-8")
            env.setdefault("PYTHONUTF8", "1")

            if background:
                resolved_out = Path(out_dir) if out_dir else get_default_out_dir()
                resolved_out.mkdir(parents=True, exist_ok=True)
                bg_urls = resolved_out / ".cnki_bg_urls.txt"
                bg_log = resolved_out / "download_run.log"
                bg_urls.write_text("\n".join(valid_urls) + "\n", encoding="utf-8")
                bg_cmd = list(cmd)
                bg_cmd[bg_cmd.index("--file") + 1] = str(bg_urls)
                with bg_log.open("w", encoding="utf-8", errors="replace") as log_handle:
                    bg_proc = subprocess.Popen(
                        bg_cmd,
                        stdin=subprocess.DEVNULL,
                        stdout=log_handle,
                        stderr=subprocess.STDOUT,
                        env=env,
                        start_new_session=(sys.platform != "win32"),
                    )
                rejected_note = (
                    f"[已跳过 {len(rejected_urls)} 个非知网官方摘要页链接]\n" if rejected_urls else ""
                )
                return (
                    f"{released_note}{rejected_note}"
                    f"已转入后台启动下载（PID={bg_proc.pid}，共 {len(valid_urls)} 篇），避免 MCP 客户端 30 秒超时。\n"
                    f"实时进度清单：{resolved_out / 'download_manifest.json'}（state='running' 表示进行中，'completed' 表示已结束）\n"
                    f"运行日志：{bg_log}\n"
                    "请稍后检查该目录与 download_manifest.json，切勿在运行期间重复提交同一批次。"
                )

            try:
                with tmp_log_path.open("w", encoding="utf-8", errors="replace") as log_handle:
                    proc = subprocess.run(
                        cmd,
                        stdin=subprocess.DEVNULL,
                        stdout=log_handle,
                        stderr=subprocess.STDOUT,
                        env=env,
                        timeout=DOWNLOAD_TIMEOUT_SECONDS,
                    )
            except subprocess.TimeoutExpired:
                return (
                    f"{released_note}下载超时（超过 {DOWNLOAD_TIMEOUT_SECONDS} 秒），"
                    "请减少单批数量、传 background=True 或改用命令行 `cnki-search-dl-mcp download --file urls.txt`。"
                )

            report = tmp_log_path.read_text(encoding="utf-8", errors="replace").strip()
            if not report:
                report = ((getattr(proc, "stdout", None) or "") + (getattr(proc, "stderr", None) or "")).strip()
        finally:
            if tmp_urls_path is not None:
                tmp_urls_path.unlink(missing_ok=True)
            if tmp_log_path is not None:
                tmp_log_path.unlink(missing_ok=True)
            # In HTTP/SSE mode there is no `login` tool, so restore the network browser lease.
            if was_network_session:
                with self._network_lock:
                    if not self.worker.is_running:
                        self.worker.start(profile=active_profile)

        rejected_note = ""
        if rejected_urls:
            rejected_note = (
                f"[已跳过 {len(rejected_urls)} 个非知网官方摘要页链接]\n"
            )

        if proc.returncode == 0:
            prefix = "全部下载成功。"
        elif proc.returncode == 1:
            prefix = "部分下载成功（其余已按安全策略中止或标记，请查看清单与 failed_urls.txt）。"
        else:
            prefix = "下载未自动完成（遇到验证码、频控、未登录或上限已立即停止，请查看下方状态详情）。"
        body = f"{prefix}\n{report}" if report else prefix
        return f"{released_note}{rejected_note}{body}"

    def check_status(self, fix: bool = False) -> str:
        """Check CNKI profile, cookies, lockfile, browser channels, and orphan processes."""
        _, report = run_diagnostics(fix=fix, current_pid=os.getpid())
        return report
