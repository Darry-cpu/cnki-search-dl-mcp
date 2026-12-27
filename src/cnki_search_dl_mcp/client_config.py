"""Auto-detect AI client MCP configs and safely merge the `cnki-search-dl` server entry."""
from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any

SERVER_NAME = "cnki-search-dl"
LEGACY_SERVER_NAMES = frozenset({"cnki-mcp", "cnki-dl"})


def _is_legacy_cnki_entry(name: str, spec: Any) -> bool:
    """Detect legacy `cnki-mcp` / `cnki-dl` entries so client config keeps only one CNKI server."""
    if name == SERVER_NAME:
        return False
    lower_name = name.strip().lower()
    if lower_name in LEGACY_SERVER_NAMES:
        return True
    if not isinstance(spec, dict):
        return False
    cmd_val = str(spec.get("command") or "").strip()
    cmd_base = Path(cmd_val).name.lower() if cmd_val else ""
    if cmd_base in {"cnki-mcp", "cnki-mcp.exe", "cnki-dl", "cnki-dl.exe"}:
        return True
    raw_args = spec.get("args")
    if isinstance(raw_args, list):
        joined = " ".join(str(a) for a in raw_args).lower()
        if "cnki_search_dl_mcp" not in joined and "cnki-search-dl-mcp" not in joined:
            if "cnki_mcp" in joined or "cnki-mcp" in joined or "cnki_downloader" in joined:
                return True
    return False


def _backup_once(path: Path) -> Path:
    bak = path.with_suffix(path.suffix + ".bak")
    if not bak.exists():
        shutil.copy2(path, bak)
    return bak


def strip_jsonc_comments(text: str) -> str:
    """Strip // and /* */ comments from JSONC without touching string literals."""
    out: list[str] = []
    i = 0
    n = len(text)
    in_str = False
    quote = ""
    while i < n:
        ch = text[i]
        if in_str:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if ch == quote:
                in_str = False
            i += 1
            continue
        if ch == '"':
            in_str = True
            quote = ch
            out.append(ch)
            i += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "/":
            while i < n and text[i] != "\n":
                i += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "*":
            i += 2
            while i + 1 < n and not (text[i] == "*" and text[i + 1] == "/"):
                i += 1
            i += 2
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _detect_top_key(data: dict[str, Any]) -> str:
    for key in ("mcpServers", "mcp"):
        if isinstance(data.get(key), dict):
            return key
    return ""


def _resolve_installed_cli() -> str | None:
    """Prefer the console script next to `sys.executable` (works in unactivated venvs) before PATH."""
    exe_dir = Path(sys.executable).resolve().parent
    names = ("cnki-search-dl-mcp.exe", "cnki-search-dl-mcp") if sys.platform == "win32" else ("cnki-search-dl-mcp",)
    for name in names:
        cand = exe_dir / name
        if cand.is_file():
            return str(cand)
    return shutil.which("cnki-search-dl-mcp")


def build_server_config(
    *,
    command: str | None = None,
    browser_channel: str = "auto",
    playwright_browsers_path: Path | None = None,
    cdp_url: str | None = None,
) -> dict[str, dict[str, Any]]:
    """Build standard MCP server config entry for `cnki-search-dl`."""
    resolved_cmd = command or _resolve_installed_cli()
    if resolved_cmd:
        cmd_str = resolved_cmd
        args = ["serve", "--transport", "stdio"]
    else:
        cmd_str = sys.executable
        args = ["-m", "cnki_search_dl_mcp", "serve", "--transport", "stdio"]

    env: dict[str, str] = {"PYTHONUTF8": "1"}
    if browser_channel and browser_channel != "auto":
        env["CNKI_BROWSER_CHANNEL"] = browser_channel
        env["CNKI_DL_BROWSER"] = browser_channel
    if playwright_browsers_path is not None:
        env["PLAYWRIGHT_BROWSERS_PATH"] = str(playwright_browsers_path)
    if cdp_url:
        env["CNKI_CDP_URL"] = cdp_url

    return {
        SERVER_NAME: {
            "command": cmd_str,
            "args": args,
            "env": env,
        }
    }


def build_codex_toml_snippet(server_spec: dict[str, Any]) -> str:
    cmd = json.dumps(str(server_spec["command"]))
    args_str = ", ".join(json.dumps(a) for a in server_spec.get("args", []))
    lines = [
        "",
        f"[mcp_servers.{SERVER_NAME}]",
        f"command = {cmd}",
        f"args = [{args_str}]",
    ]
    env = server_spec.get("env") or {}
    if env:
        lines.append(f"[mcp_servers.{SERVER_NAME}.env]")
        for k, v in env.items():
            lines.append(f"{k} = {json.dumps(str(v))}")
    return "\n".join(lines) + "\n"


def detect_client_mcp_configs(home: Path | None = None) -> list[tuple[str, Path]]:
    """Detect existing global MCP config files for common AI clients."""
    h = home or Path.home()
    appdata = Path(os.environ.get("APPDATA", str(h / "AppData" / "Roaming")))
    found: list[tuple[str, Path]] = []

    def add(name: str, path: Path) -> None:
        if path.is_file() and all(p != path for _, p in found):
            found.append((name, path))

    mimo_dir = h / ".config" / "mimocode"
    for cand in ("mimocode.jsonc", "mimocode.json", "mcp.json"):
        if (mimo_dir / cand).is_file():
            add("MiMo Desktop/MiMoCode", mimo_dir / cand)
            break
    add("MiMoCode", h / ".mimocode" / "mcp.json")
    add("Claude Code", h / ".claude.json")
    add("Claude Desktop", appdata / "Claude" / "claude_desktop_config.json")
    add("Claude Desktop", h / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json")
    add("Codex", h / ".codex" / "config.toml")
    add("Gemini CLI", h / ".gemini" / "settings.json")
    add("Antigravity", h / ".gemini" / "config" / "mcp_config.json")
    add("WorkBuddy", h / ".workbuddy" / "mcp_config.json")
    add("WorkBuddy", h / ".workbuddy" / "mcp.json")
    add("Cursor", h / ".cursor" / "mcp.json")
    add("Windsurf", h / ".codeium" / "windsurf" / "mcp_config.json")
    add(
        "Cline (VS Code)",
        appdata / "Code" / "User" / "globalStorage" / "saoudrizwan.claude-dev" / "settings" / "cline_mcp_settings.json",
    )
    add(
        "Cline (VS Code)",
        h / "Library" / "Application Support" / "Code" / "User" / "globalStorage" / "saoudrizwan.claude-dev" / "settings" / "cline_mcp_settings.json",
    )
    if home is None:
        add("Project .mcp.json", Path.cwd() / ".mcp.json")
    return found


def merge_mcp_config(
    config_path: Path,
    servers: dict[str, dict[str, Any]],
    *,
    overwrite: bool = False,
) -> tuple[str, list[str]]:
    """Safely merge MCP server entries into a client JSON config (backs up `.bak`, preserves others)."""
    if config_path.suffix.lower() == ".toml":
        return "manual", [
            f"{config_path} 为 TOML 格式（Codex），请手工追加下方 TOML 片段。"
        ]

    existed = config_path.is_file()
    if existed:
        raw = config_path.read_text(encoding="utf-8", errors="replace").strip()
        if raw:
            try:
                data = json.loads(raw)
            except json.JSONDecodeError as exc:
                try:
                    json.loads(strip_jsonc_comments(raw))
                except json.JSONDecodeError:
                    return "error", [f"JSON 格式无效，已跳过防损毁：{config_path}（{exc}）"]
                return "manual", [
                    f"{config_path} 含注释（JSONC），自动写回会丢失注释，请手工合并下方 JSON 片段。"
                ]
        else:
            data = {}
        if not isinstance(data, dict):
            return "error", [f"顶层非 JSON 对象，已跳过：{config_path}"]
    else:
        data = {}

    top_key = _detect_top_key(data) or "mcpServers"
    mcp_servers = data.get(top_key)
    if mcp_servers is None:
        mcp_servers = {}
        data[top_key] = mcp_servers
    elif not isinstance(mcp_servers, dict):
        return "error", [f"{top_key} 字段非对象类型，已跳过：{config_path}"]

    removed_legacy: list[str] = []
    for existing_name in list(mcp_servers.keys()):
        if _is_legacy_cnki_entry(existing_name, mcp_servers.get(existing_name)):
            del mcp_servers[existing_name]
            removed_legacy.append(existing_name)

    added: list[str] = []
    skipped: list[str] = []
    for name, spec in servers.items():
        if name in mcp_servers and not overwrite:
            skipped.append(name)
            continue
        if top_key == "mcp":
            mimo_spec = dict(spec)
            mimo_spec.setdefault("enabled", True)
            mcp_servers[name] = mimo_spec
        else:
            mcp_servers[name] = spec
        added.append(name)

    if not added and not removed_legacy:
        return "skipped", [f"已存在 {', '.join(skipped)}，保留原配置（加 --force-overwrite 可替换）"]

    config_path.parent.mkdir(parents=True, exist_ok=True)
    if existed:
        _backup_once(config_path)
    config_path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    notes: list[str] = []
    if added:
        notes.append(f"已写入 {top_key}：{', '.join(added)}")
    if skipped:
        notes.append(f"已保留原有：{', '.join(skipped)}")
    if removed_legacy:
        notes.append(f"已移除旧版冲突条目（客户端仅保留一个知网入口）：{', '.join(removed_legacy)}")
    return "updated", notes


def print_config_snippets(servers: dict[str, dict[str, Any]]) -> None:
    """Print copy-pasteable config snippets for all major MCP clients."""
    mimo = {k: {**v, "enabled": True} for k, v in servers.items()}
    print("\n== 通用 JSON 片段（Claude Desktop / Claude Code / Cursor / Windsurf / Antigravity / Gemini CLI / Cline）==")
    print("（提示：若原有配置中含旧版 cnki-mcp 或 cnki-dl 条目，请一并删除，客户端中只保留 cnki-search-dl 一个条目）")
    print(json.dumps({"mcpServers": servers}, indent=2, ensure_ascii=False))
    print('\n== MiMo Desktop / MiMoCode 片段（并入 "mcp" 键下）==')
    print(json.dumps({"mcp": mimo}, indent=2, ensure_ascii=False))
    if SERVER_NAME in servers:
        print("\n== Codex 片段（追加到 ~/.codex/config.toml，并删除旧的 [mcp_servers.cnki-mcp]）==")
        print(build_codex_toml_snippet(servers[SERVER_NAME]))
