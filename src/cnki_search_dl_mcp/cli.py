"""Unified CLI entrypoint for `cnki-search-dl-mcp`."""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from . import __version__
from .client_config import (
    build_server_config,
    detect_client_mcp_configs,
    merge_mcp_config,
    print_config_snippets,
)
from .downloader import detect_desktop_browsers, ensure_browser_path
from .downloader import main as downloader_main
from .preflight import run_diagnostics
from .runtime import (
    choose_default_browser_channel,
    ensure_cnki_default_profile,
    interactive_login,
)
from .server import create_unified_server


def _cmd_serve(args: argparse.Namespace) -> int:
    if args.browser and args.browser != "auto":
        os.environ["CNKI_BROWSER_CHANNEL"] = args.browser
        os.environ["CNKI_DL_BROWSER"] = args.browser
    if args.cdp_url:
        os.environ["CNKI_CDP_URL"] = args.cdp_url
    if not os.environ.get("CNKI_CDP_URL"):
        ensure_cnki_default_profile()
    server = create_unified_server(
        transport=args.transport,
        host=args.host,
        port=args.port,
    )
    if args.transport == "stdio":
        server.run(transport="stdio")
    elif args.transport == "sse":
        server.run(transport="sse")
    else:
        server.run(transport="streamable-http")
    return 0


def _cmd_login(args: argparse.Namespace) -> int:
    desktop = detect_desktop_browsers()
    pw_dir = ensure_browser_path()
    channel = choose_default_browser_channel(
        args.browser,
        desktop_browsers=desktop,
        playwright_browsers_path=pw_dir,
    )
    return interactive_login(profile=args.profile, browser_channel=channel)


def _cmd_doctor(args: argparse.Namespace) -> int:
    rc, report = run_diagnostics(fix=args.fix)
    print(report)
    return rc


def _cmd_setup(args: argparse.Namespace) -> int:
    prof_status, prof_path = ensure_cnki_default_profile()
    print(f"[档案] {prof_status} -> {prof_path}")

    desktop = detect_desktop_browsers()
    pw_dir = ensure_browser_path()
    channel = choose_default_browser_channel(
        args.browser,
        desktop_browsers=desktop,
        playwright_browsers_path=pw_dir,
    )
    print(f"[浏览器] 桌面浏览器：{', '.join(desktop) if desktop else '无'} | 推荐通道：{channel}")

    servers = build_server_config(
        browser_channel=channel,
        playwright_browsers_path=pw_dir,
        cdp_url=args.cdp_url,
    )

    if args.register_mcp or args.config_file:
        print("\n== 写入 AI 客户端 MCP 配置 ==")
        if args.config_file:
            st, notes = merge_mcp_config(
                args.config_file, servers, overwrite=args.force_overwrite
            )
            print(f"  [{st}] {args.config_file} -> {'; '.join(notes)}")
        else:
            clients = detect_client_mcp_configs()
            if not clients:
                print("  ℹ 未探测到常见客户端配置，请复制下方片段手工添加。")
                args.print_config = True
            for cname, cpath in clients:
                st, notes = merge_mcp_config(
                    cpath, servers, overwrite=args.force_overwrite
                )
                print(f"  [{st}] {cname} ({cpath}) -> {'; '.join(notes)}")

    if args.print_config or not (args.register_mcp or args.config_file):
        print_config_snippets(servers)

    print("\n== 下一步 ==")
    print("  1. 重启或重载你的 AI 客户端使 `cnki-search-dl` 生效；")
    print("  2. 运行 `cnki-search-dl-mcp login`（或在对话中调用 `login` 工具）完成一次学校/机构登录即可持久化保存。")
    return 0


def main(argv: list[str] | None = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)

    # Delegate `download` directly to downloader_main so all its flags work verbatim
    if raw_argv and raw_argv[0] == "download":
        return downloader_main(raw_argv[1:], prog="cnki-search-dl-mcp download")

    parser = argparse.ArgumentParser(
        prog="cnki-search-dl-mcp",
        description="知网检索 + 多浏览器 PDF 下载一体化 MCP 服务器与命令行工具",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command")

    p_serve = sub.add_parser("serve", help="启动一体化 MCP 服务器（检索 + 下载 + 体检）")
    p_serve.add_argument(
        "--transport",
        choices=["stdio", "http", "sse"],
        default="stdio",
        help="MCP 传输协议（默认 stdio）",
    )
    p_serve.add_argument("--host", default="127.0.0.1", help="HTTP/SSE 监听地址")
    p_serve.add_argument("--port", type=int, default=7788, help="HTTP/SSE 监听端口")
    p_serve.add_argument(
        "--browser",
        choices=["auto", "msedge", "chrome", "playwright"],
        default="auto",
        help="首选浏览器通道（默认 auto）",
    )
    p_serve.add_argument(
        "--cdp-url",
        default=None,
        help="可选：通过 CDP 直连已启动调试端口的现有浏览器（如 http://127.0.0.1:9222）",
    )

    p_login = sub.add_parser("login", help="打开知网浏览器完成一次性学校/机构登录")
    p_login.add_argument("--profile", default=None, help="档案名（默认 default）")
    p_login.add_argument(
        "--browser",
        choices=["auto", "msedge", "chrome", "playwright"],
        default="auto",
        help="首选浏览器通道（默认 auto）",
    )

    sub.add_parser("download", help="命令行批量下载知网 PDF（传 --help 查看全部参数）")

    p_doctor = sub.add_parser("doctor", help="体检档案、Cookies、锁状态与孤儿浏览器进程")
    p_doctor.add_argument("--fix", action="store_true", help="安全清理孤儿浏览器、多余实例与临时目录")

    p_setup = sub.add_parser("setup", help="初始化档案并自动注册到本机 AI 客户端 MCP 配置")
    p_setup.add_argument("--register-mcp", action="store_true", help="自动写入探测到的 AI 客户端配置")
    p_setup.add_argument("--config-file", type=Path, default=None, help="指定要写入的 MCP 配置文件路径")
    p_setup.add_argument("--force-overwrite", action="store_true", help="覆盖已有的 cnki-search-dl 条目")
    p_setup.add_argument("--print-config", action="store_true", help="打印可粘贴的 JSON / TOML 配置片段")
    p_setup.add_argument(
        "--browser",
        choices=["auto", "msedge", "chrome", "playwright"],
        default="auto",
        help="首选浏览器通道（默认 auto）",
    )
    p_setup.add_argument(
        "--cdp-url",
        default=None,
        help="可选：在生成的 MCP 配置中写入 CNKI_CDP_URL（如 http://127.0.0.1:9222）",
    )

    args = parser.parse_args(raw_argv)
    if args.command == "serve":
        return _cmd_serve(args)
    if args.command == "login":
        return _cmd_login(args)
    if args.command == "doctor":
        return _cmd_doctor(args)
    if args.command == "setup":
        return _cmd_setup(args)

    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
