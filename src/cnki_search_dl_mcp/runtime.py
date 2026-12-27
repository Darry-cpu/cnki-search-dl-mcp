"""Browser runtime helpers: multi-browser desktop fallback, optional CDP attach, fail-fast lock check, and window restore.

Applies all stability improvements cleanly at runtime without mutating installed
`cnki-mcp` site-packages files on disk:
1. Auto-initializes `<CNKI_MCP_HOME>/profiles/default` and syncs `cnki_mcp.core.config`;
2. Supports desktop Edge / Chrome channel fallback via `CNKI_BROWSER_CHANNEL`;
3. Supports optional `CNKI_CDP_URL` (e.g. `http://127.0.0.1:9222`) to attach directly
   to the user's already-running Chrome debugging session without closing it on exit;
4. Fails fast with an explicit lock-held message if the profile lockfile is already in use,
   instead of hanging into an opaque 30-second client timeout;
5. Recovers cleanly if the user closes a tab (`get_page`) or window (`close`);
6. Restores and focuses the browser window on Windows across Chrome for Testing, Edge, and Chrome.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

from cnki_mcp.core.exceptions import CnkiMcpError
from cnki_mcp.core.runtime import Runtime
from playwright.sync_api import Page, sync_playwright

from .downloader import detect_desktop_browsers, ensure_browser_path
from .paths import (
    ensure_cnki_default_profile,
    get_cnki_home,
    is_profile_in_use,
    sync_upstream_cnki_config,
)
from .quota import install_upstream_rate_limiter


def choose_default_browser_channel(
    preferred: str = "auto",
    *,
    desktop_browsers: dict[str, Path] | None = None,
    playwright_browsers_path: Path | None = None,
) -> str:
    """Choose a consistent browser channel for both search and download to share Cookies."""
    pref = (preferred or "auto").strip().lower()
    if pref in ("msedge", "edge"):
        return "msedge"
    if pref in ("chrome", "playwright"):
        return pref

    desktop = desktop_browsers if desktop_browsers is not None else detect_desktop_browsers()
    if playwright_browsers_path is not None:
        return "auto"
    if "msedge" in desktop:
        return "msedge"
    if "chrome" in desktop:
        return "chrome"
    return "auto"


def launch_cnki_context(chromium_type: Any, **kwargs: Any) -> Any:
    """Launch a persistent Playwright Chromium context with desktop Edge/Chrome fallback."""
    ensure_browser_path()
    pref = (os.environ.get("CNKI_BROWSER_CHANNEL") or "auto").strip().lower()
    if pref == "edge":
        pref = "msedge"

    if pref in ("msedge", "chrome"):
        try:
            return chromium_type.launch_persistent_context(channel=pref, **kwargs)
        except Exception:  # noqa: BLE001
            return chromium_type.launch_persistent_context(**kwargs)

    if pref == "playwright":
        return chromium_type.launch_persistent_context(**kwargs)

    exe = getattr(chromium_type, "executable_path", "") or ""
    if exe and Path(exe).is_file():
        return chromium_type.launch_persistent_context(**kwargs)

    last_exc: Exception | None = None
    for ch in ("msedge", "chrome"):
        try:
            return chromium_type.launch_persistent_context(channel=ch, **kwargs)
        except Exception as exc:  # noqa: BLE001
            last_exc = exc

    try:
        return chromium_type.launch_persistent_context(**kwargs)
    except Exception:
        if last_exc is not None:
            raise last_exc
        raise


def restore_browser_window() -> None:
    """Restore and focus the persistent Chromium/Edge/Chrome window on Windows."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        found: list[int] = []
        keywords = (
            "Google Chrome for Testing",
            "中国知网",
            "CNKI",
            "Microsoft Edge",
            "Google Chrome",
        )

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def _enum(hwnd: int, _lparam: int) -> bool:
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            if any(k in buf.value for k in keywords):
                found.append(hwnd)
                return False
            return True

        user32.EnumWindows(_enum, 0)
        if not found:
            return
        hwnd = found[0]
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        foreground = user32.GetForegroundWindow()
        tid_fg = user32.GetWindowThreadProcessId(foreground, None) if foreground else 0
        tid_cur = kernel32.GetCurrentThreadId()
        attached = bool(tid_fg) and bool(user32.AttachThreadInput(tid_cur, tid_fg, True))
        try:
            user32.BringWindowToTop(hwnd)
            user32.SetForegroundWindow(hwnd)
        finally:
            if attached:
                user32.AttachThreadInput(tid_cur, tid_fg, False)
    except Exception:  # noqa: BLE001
        pass


class DesktopAwareRuntime(Runtime):
    """Runtime subclass with desktop Edge/Chrome fallback, optional CDP attach, and fail-fast lock check."""

    def __init__(
        self,
        profile: str | None = None,
        headless: bool = False,
        cdp_url: str | None = None,
    ) -> None:
        self._cdp_url = (cdp_url or os.environ.get("CNKI_CDP_URL") or "").strip() or None
        self._owns_context = True
        install_upstream_rate_limiter()
        if self._cdp_url:
            sync_upstream_cnki_config()
        else:
            ensure_cnki_default_profile()
        super().__init__(profile=profile, headless=headless)

    def start(self) -> Page:
        """Start a persistent context or attach to an existing Chrome via CDP."""
        # Ensure any previous partially-open resources are released before (re)starting.
        if self._playwright is not None or self._context is not None:
            self.close()

        if not self._cdp_url and is_profile_in_use(self._profile_path):
            raise CnkiMcpError(
                f"知网浏览器档案锁被占用（{self._profile_path}），可能存在重复服务实例、孤儿浏览器或正在运行的下载器。"
                "请先运行 check-status() 或 `cnki-search-dl-mcp doctor` 排查，确认后再清理，切勿反复重载。"
            )

        try:
            self._playwright = sync_playwright().start()
            if self._cdp_url:
                browser = self._playwright.chromium.connect_over_cdp(self._cdp_url)
                if browser.contexts:
                    self._context = browser.contexts[0]
                    self._owns_context = False
                else:
                    self._context = browser.new_context(locale="zh-CN")
                    self._owns_context = True
                self._page = self._context.new_page()
                return self._page

            self._context = launch_cnki_context(
                self._playwright.chromium,
                user_data_dir=str(self._profile_path),
                headless=self._headless,
                viewport={"width": 1280, "height": 720},
                locale="zh-CN",
            )
            self._owns_context = True
            self._page = self._context.new_page()
            return self._page
        except Exception as exc:
            self.close()
            raise CnkiMcpError(f"failed to start browser context: {exc}") from exc

    def get_page(self) -> Page:
        """Return the active page, recreating a tab on the live context before full restart."""
        if self._page is not None:
            try:
                if not self._page.is_closed():
                    return self._page
            except Exception:  # noqa: BLE001
                pass

        if self._context is not None:
            try:
                self._page = self._context.new_page()
                return self._page
            except Exception:  # noqa: BLE001
                self.close()

        return self.start()

    def close(self) -> None:
        """Close resources safely even if the user already closed the browser window."""
        try:
            if self._page is not None:
                try:
                    if not self._page.is_closed():
                        self._page.close()
                except Exception:  # noqa: BLE001
                    pass
            if self._context is not None and self._owns_context:
                try:
                    self._context.close()
                except Exception:  # noqa: BLE001
                    pass
            if self._playwright is not None:
                try:
                    self._playwright.stop()
                except Exception:  # noqa: BLE001
                    pass
        finally:
            self._page = None
            self._context = None
            self._playwright = None
            self._owns_context = True


def interactive_login(profile: str | None = None, browser_channel: str | None = None) -> int:
    """Open a visible browser window bound to the CNKI profile for one-time institutional login."""
    ensure_cnki_default_profile()
    if browser_channel and browser_channel != "auto":
        os.environ["CNKI_BROWSER_CHANNEL"] = browser_channel

    runtime = DesktopAwareRuntime(profile=profile, headless=False)
    try:
        page = runtime.start()
        page.goto("https://www.cnki.net/", wait_until="domcontentloaded", timeout=60000)
        page.bring_to_front()
        restore_browser_window()
        print("知网浏览器窗口已打开。请在窗口中完成学校/机构登录。")
        print("登录完成后，直接关闭浏览器窗口或回到终端按 Enter 保存会话并退出...")
        try:
            input()
        except EOFError:
            pass
        return 0
    finally:
        runtime.close()


__all__ = [
    "DesktopAwareRuntime",
    "choose_default_browser_channel",
    "ensure_cnki_default_profile",
    "get_cnki_home",
    "interactive_login",
    "launch_cnki_context",
    "restore_browser_window",
    "sync_upstream_cnki_config",
]
