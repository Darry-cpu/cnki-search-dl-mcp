"""Browser runtime helpers: multi-browser desktop fallback, optional CDP attach, profile auto-init, and window restore.

Applies all stability improvements cleanly at runtime without mutating installed
`cnki-mcp` site-packages files on disk:
1. Auto-initializes `~/.cnki-mcp/profiles/default` and `config.json` on fresh machines;
2. Supports desktop Edge / Chrome channel fallback via `CNKI_BROWSER_CHANNEL` (avoiding
   mandatory 139 MB Playwright Chromium downloads when a desktop browser is present);
3. Supports optional `CNKI_CDP_URL` (e.g. `http://127.0.0.1:9222`) to attach directly
   to the user's already-running Chrome debugging session without closing it on exit;
4. Restores and focuses the browser window on Windows across Chrome for Testing, Edge, and Chrome.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

from cnki_mcp.core.exceptions import CnkiMcpError
from cnki_mcp.core.runtime import Runtime
from playwright.sync_api import Page, sync_playwright

from .downloader import detect_desktop_browsers, ensure_browser_path


def get_cnki_home(cnki_home: Path | None = None) -> Path:
    """Return the CNKI profile root directory (respects CNKI_MCP_HOME)."""
    if cnki_home is not None:
        return cnki_home
    return Path(os.environ.get("CNKI_MCP_HOME") or (Path.home() / ".cnki-mcp"))


def ensure_cnki_default_profile(
    cnki_home: Path | None = None,
    profile_name: str = "default",
) -> tuple[str, Path]:
    """Ensure `~/.cnki-mcp/profiles/<default>` and `config.json` exist.

    Prevents `cnki-mcp` from failing on fresh machines when no profile has been initialized yet.
    Returns `(status, path)` where status is `"existing"`, `"repaired_config"`, or `"created"`.
    """
    home_dir = get_cnki_home(cnki_home)
    profiles_dir = home_dir / "profiles"
    cfg_path = profiles_dir / "config.json"

    if profiles_dir.is_dir():
        existing_dirs = [p for p in profiles_dir.iterdir() if p.is_dir()]
        if existing_dirs:
            if not cfg_path.is_file():
                default_name = (
                    profile_name
                    if (profiles_dir / profile_name).is_dir()
                    else sorted(p.name for p in existing_dirs)[0]
                )
                cfg_path.write_text(
                    json.dumps({"default_profile": default_name}, indent=2, ensure_ascii=False),
                    encoding="utf-8",
                )
                return "repaired_config", profiles_dir / default_name
            return "existing", profiles_dir

    target = profiles_dir / profile_name
    target.mkdir(parents=True, exist_ok=True)
    cfg_path.write_text(
        json.dumps({"default_profile": profile_name}, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return "created", target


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
    """Runtime subclass with desktop Edge/Chrome fallback and optional CDP attach."""

    def __init__(
        self,
        profile: str | None = None,
        headless: bool = False,
        cdp_url: str | None = None,
    ) -> None:
        ensure_cnki_default_profile()
        super().__init__(profile=profile, headless=headless)
        self._cdp_url = (cdp_url or os.environ.get("CNKI_CDP_URL") or "").strip() or None
        self._attached_cdp = False

    def start(self) -> Page:
        """Start a persistent context or attach to an existing Chrome via CDP."""
        try:
            self._playwright = sync_playwright().start()
            if self._cdp_url:
                browser = self._playwright.chromium.connect_over_cdp(self._cdp_url)
                self._context = (
                    browser.contexts[0] if browser.contexts else browser.new_context()
                )
                self._page = self._context.new_page()
                self._attached_cdp = True
                return self._page

            self._context = launch_cnki_context(
                self._playwright.chromium,
                user_data_dir=str(self._profile_path),
                headless=self._headless,
                viewport={"width": 1280, "height": 720},
            )
            self._page = self._context.new_page()
            self._attached_cdp = False
            return self._page
        except Exception as exc:
            self.close()
            raise CnkiMcpError(f"failed to start browser context: {exc}") from exc

    def close(self) -> None:
        """Close resources safely without terminating the user's browser when attached over CDP."""
        if self._page is not None and not self._page.is_closed():
            self._page.close()
        if self._context is not None and not self._attached_cdp:
            self._context.close()
        if self._playwright is not None:
            self._playwright.stop()
        self._page = None
        self._context = None
        self._playwright = None
        self._attached_cdp = False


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
