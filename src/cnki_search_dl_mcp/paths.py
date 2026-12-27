"""Single source of truth for CNKI home, profile resolution, output dir, and upstream config sync."""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

_PROFILE_NAME_RE = re.compile(r"^[a-zA-Z0-9_-]+$")
DEFAULT_CNKI_HOME_DIRNAME = ".cnki-search-dl-mcp"


def get_cnki_home(cnki_home: Path | None = None) -> Path:
    """Return the isolated CNKI profile root directory dynamically (respects CNKI_MCP_HOME).

    Defaults to `~/.cnki-search-dl-mcp` so it does not collide with legacy `cnki-mcp`
    (`~/.cnki-mcp/profiles/default`).
    """
    if cnki_home is not None:
        return cnki_home
    return Path(os.environ.get("CNKI_MCP_HOME") or (Path.home() / DEFAULT_CNKI_HOME_DIRNAME))


def get_default_out_dir() -> Path:
    """Return the default download output directory dynamically (respects CNKI_DL_OUT)."""
    return Path(os.environ.get("CNKI_DL_OUT") or (Path.home() / "Downloads" / "知网文献"))


def sync_upstream_cnki_config(cnki_home: Path | None = None) -> Path:
    """Sync `cnki_mcp.core.config` path constants with `CNKI_MCP_HOME` at runtime.

    Upstream `cnki_mcp.core.config` hardcodes `Path.home() / '.cnki-mcp'` at import time.
    Calling this ensures `auth.require_profile()`, `auth.list_profiles()`, and `Runtime`
    always use the exact same directory as our downloader and diagnostics.
    """
    home_dir = get_cnki_home(cnki_home)
    try:
        from cnki_mcp.core import config as upstream_config

        profiles_dir = home_dir / "profiles"
        upstream_config.BASE_DIR = home_dir
        upstream_config.PROFILES_DIR = profiles_dir
        upstream_config.PROFILE_CONFIG_PATH = profiles_dir / "config.json"
        upstream_config.DOWNLOADS_DIR = home_dir / "downloads"
    except Exception:  # noqa: BLE001
        pass
    return home_dir


def resolve_default_profile_name(
    cnki_home: Path | None = None,
    fallback: str = "default",
) -> str:
    """Resolve the active default profile name from `profiles/config.json` or existing directories."""
    home_dir = get_cnki_home(cnki_home)
    profiles_dir = home_dir / "profiles"
    cfg_path = profiles_dir / "config.json"

    if cfg_path.is_file():
        try:
            data = json.loads(cfg_path.read_text(encoding="utf-8"))
            configured = data.get("default_profile")
            if isinstance(configured, str) and _PROFILE_NAME_RE.match(configured):
                return configured
        except (OSError, json.JSONDecodeError):
            pass

    if profiles_dir.is_dir():
        dirs = sorted(
            p.name for p in profiles_dir.iterdir() if p.is_dir() and _PROFILE_NAME_RE.match(p.name)
        )
        if fallback in dirs:
            return fallback
        if dirs:
            return dirs[0]

    return fallback


def get_profile_dir(
    profile: str | None = None,
    cnki_home: Path | None = None,
) -> Path:
    """Return the resolved profile directory path (respects `CNKI_MCP_HOME` and `config.json`)."""
    home_dir = get_cnki_home(cnki_home)
    name = (profile or "").strip() or resolve_default_profile_name(home_dir)
    if not _PROFILE_NAME_RE.match(name):
        raise ValueError(f"illegal profile name: {name!r}")
    return home_dir / "profiles" / name


def is_profile_in_use(profile_dir: Path | None = None) -> bool:
    """Detect whether a Chromium profile directory is currently locked by a running browser."""
    target = profile_dir or get_profile_dir()
    singleton_unix = target / "SingletonLock"
    if sys.platform != "win32" and (singleton_unix.is_symlink() or singleton_unix.exists()):
        return True

    for rel in ("lockfile", "Default/Network/Cookies"):
        probe = target / rel
        if probe.exists():
            try:
                with open(probe, "r+b"):
                    pass
            except OSError:
                return True
    return False


def ensure_cnki_default_profile(
    cnki_home: Path | None = None,
    profile_name: str = "default",
) -> tuple[str, Path]:
    """Ensure `<cnki_home>/profiles/<default>` and `config.json` exist and sync upstream config.

    Returns `(status, path)` where status is `"existing"`, `"repaired_config"`, or `"created"`.
    """
    home_dir = sync_upstream_cnki_config(cnki_home)
    profiles_dir = home_dir / "profiles"
    cfg_path = profiles_dir / "config.json"

    if profiles_dir.is_dir():
        existing_dirs = [p for p in profiles_dir.iterdir() if p.is_dir()]
        if existing_dirs:
            if not cfg_path.is_file():
                default_name = (
                    profile_name
                    if (profiles_dir / profile_name).is_dir()
                    else min(p.name for p in existing_dirs)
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
