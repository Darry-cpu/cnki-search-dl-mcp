from __future__ import annotations

from pathlib import Path

from cnki_search_dl_mcp import downloader as dl


def test_is_valid_cnki_url():
    assert dl.is_valid_cnki_url(
        "https://kns.cnki.net/kcms2/article/abstract?v=abc123&uniplatform=NZKPT"
    )
    assert dl.is_valid_cnki_url(
        "https://chn.oversea.cnki.net/kcms2/article/abstract?v=xyz"
    )
    assert not dl.is_valid_cnki_url("https://evil.example.com/kcms2/article/abstract?v=1")
    assert not dl.is_valid_cnki_url("https://fake-cnki.net/kcms2/article/abstract?v=1")
    assert not dl.is_valid_cnki_url("https://kns.cnki.net/other/path")
    assert not dl.is_valid_cnki_url("ftp://kns.cnki.net/kcms2/article/abstract?v=1")


def test_build_browser_plan_auto_and_preferences():
    desktop = {"msedge": Path("/bin/msedge"), "chrome": Path("/bin/chrome")}

    plan_auto = dl.build_browser_plan("auto", desktop_browsers=desktop, has_playwright_chromium=True)
    assert [e["kind"] for e in plan_auto] == ["playwright", "channel", "channel"]
    assert plan_auto[1]["value"] == "msedge"
    assert plan_auto[2]["value"] == "chrome"

    plan_edge = dl.build_browser_plan("msedge", desktop_browsers=desktop, has_playwright_chromium=False)
    assert [(e["kind"], e["value"]) for e in plan_edge] == [
        ("channel", "msedge"),
        ("channel", "chrome"),
    ]

    plan_sys = dl.build_browser_plan("system", desktop_browsers=desktop, has_playwright_chromium=True)
    assert len(plan_sys) == 1 and plan_sys[0]["kind"] == "system"

    plan_exe = dl.build_browser_plan(
        "auto", browser_exe="/custom/browser", desktop_browsers=desktop, has_playwright_chromium=True
    )
    assert len(plan_exe) == 1 and plan_exe[0]["kind"] == "exe"

    plan_cdp = dl.build_browser_plan(
        "auto",
        desktop_browsers=desktop,
        has_playwright_chromium=True,
        cdp_url="http://127.0.0.1:9222",
    )
    assert len(plan_cdp) == 1 and plan_cdp[0]["kind"] == "cdp"
    assert plan_cdp[0]["value"] == "http://127.0.0.1:9222"


def test_safe_filename():
    assert dl._safe_filename('a<b>c:d/e\\f|g?h*i.pdf') == "a_b_c_d_e_f_g_h_i.pdf"
    assert dl._safe_filename("   ") == "未命名"
