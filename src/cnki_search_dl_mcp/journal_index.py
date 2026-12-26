"""CNKI journal indexing & impact-factor query (北大核心 / CSSCI / CSCD / SCI / EI / 复合与综合影响因子)."""
from __future__ import annotations

import re
from typing import Any

from .downloader import has_visible_tencent_captcha

KNOWN_INDEX_TAGS = (
    "北大核心",
    "CSSCI",
    "CSCD",
    "SCI",
    "EI",
    "CAS",
    "JST",
    "WJCI",
    "AMI",
    "Scopus",
    "卓越期刊",
    "网络首发",
)

ISSN_RE = re.compile(r"^\d{4}-\d{3}[\dXx]$")
CN_RE = re.compile(r"^\d{2}-\d{4}")


def parse_journal_detail_text(
    body_text: str,
    *,
    name_cn: str = "",
    name_en: str = "",
    url: str = "",
) -> dict[str, Any]:
    """Parse CNKI journal detail page text (`navi.cnki.net/knavi/detail`) into structured metrics."""
    body = body_text or ""

    tag_section = ""
    m_tag = re.search(r"Chinese.*?\n\n([\s\S]*?)\n\n基本信息", body)
    if not m_tag and name_cn:
        m_tag = re.search(re.escape(name_cn) + r"[\s\S]*?\n\n([\s\S]*?)\n\n基本信息", body)
    if m_tag:
        tag_section = m_tag.group(1)

    indexed_in = [
        tag for tag in KNOWN_INDEX_TAGS if (tag in tag_section) or (tag in body)
    ]

    def _match(pattern: str) -> str:
        m = re.search(pattern, body)
        return m.group(1).strip() if m else ""

    return {
        "name_cn": name_cn,
        "name_en": name_en,
        "url": url,
        "indexed_in": indexed_in,
        "issn": _match(r"ISSN[：:]\s*(\S+)"),
        "cn": _match(r"CN[：:]\s*(\S+)"),
        "sponsor": _match(r"主办单位[：:]\s*(.+?)(?=\n|$)"),
        "frequency": _match(r"出版周期[：:]\s*(\S+)"),
        "collection": _match(r"专辑名称[：:]\s*(.+?)(?=\n|$)"),
        "paper_count": _match(r"出版文献量[：:]\s*(.+?)(?=\n|$)"),
        "impact_composite": _match(r"复合影响因子[：:]\s*([\d.]+)"),
        "impact_comprehensive": _match(r"综合影响因子[：:]\s*([\d.]+)"),
    }


def _extract_detail_page(page: Any) -> dict[str, Any]:
    if has_visible_tencent_captcha(page):
        return {
            "error": "captcha",
            "message": "知网正显示腾讯滑块验证码，请在浏览器窗口中手动完成验证后重试。",
        }

    title_text = page.evaluate(
        """() => {
            const el = document.querySelector('h3.titbox, h3.titbox1');
            return el ? el.innerText.trim() : '';
        }"""
    )
    parts = [p.strip() for p in (title_text or "").splitlines() if p.strip()]
    name_cn = parts[0] if parts else ""
    name_en = parts[1] if len(parts) > 1 else ""
    body_text = page.evaluate("() => document.body ? document.body.innerText : ''") or ""

    return parse_journal_detail_text(
        body_text,
        name_cn=name_cn,
        name_en=name_en,
        url=getattr(page, "url", "") or "",
    )


def query_journal_index_on_page(page: Any, query: str) -> dict[str, Any]:
    """Query a journal's indexing status and impact factors by journal name, ISSN, CN, or detail URL."""
    q = (query or "").strip()
    if not q:
        return {"error": "empty_query", "message": "请提供期刊名称、ISSN、CN 号或知网期刊详情页 URL。"}

    if "navi.cnki.net/knavi/detail" in q:
        page.goto(q, wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(2000)
        return _extract_detail_page(page)

    page.goto("https://navi.cnki.net/knavi", wait_until="domcontentloaded", timeout=30000)
    page.wait_for_selector("input.researchbtn", timeout=15000)

    if has_visible_tencent_captcha(page):
        return {
            "error": "captcha",
            "message": "知网出版物检索页正显示腾讯滑块验证码，请在浏览器中手动完成验证后重试。",
        }

    search_type = "ISSN" if ISSN_RE.match(q) else ("CN" if CN_RE.match(q) else "")
    page.evaluate(
        """([q, searchType]) => {
            const select = document.querySelector('select');
            if (select && searchType) {
                select.value = searchType;
                select.dispatchEvent(new Event('change', { bubbles: true }));
            }
            const input = document.querySelector('input[placeholder*="检索词"]');
            if (input) {
                input.value = q;
                input.dispatchEvent(new Event('input', { bubbles: true }));
            }
            const btn = document.querySelector('input.researchbtn');
            if (btn) btn.click();
        }""",
        [q, search_type],
    )

    page.wait_for_function(
        "() => document.body && document.body.innerText.includes('条结果')",
        timeout=15000,
    )

    # Filter to 期刊 tab when present
    page.evaluate(
        """() => {
            for (const a of document.querySelectorAll('li a')) {
                if ((a.innerText || '').trim() === '期刊') {
                    a.click();
                    break;
                }
            }
        }"""
    )
    page.wait_for_timeout(1500)

    candidates: list[dict[str, str]] = page.evaluate(
        """() => {
            const out = [];
            for (const link of document.querySelectorAll('a[href*="knavi/detail"]')) {
                const name = ((link.innerText || '').trim().split('\\n')[0] || '').trim();
                if (name && name.length >= 2 && link.href) {
                    out.push({ name, url: link.href });
                }
            }
            return out;
        }"""
    )

    if not candidates:
        return {
            "error": "not_found",
            "query": q,
            "message": f"未在知网出版物导航中找到匹配期刊：{q}",
        }

    # Prefer exact journal name match; otherwise take the top result
    exact = next((c for c in candidates if c["name"] == q), None)
    picked = exact or candidates[0]

    page.goto(picked["url"], wait_until="domcontentloaded", timeout=30000)
    page.wait_for_timeout(2000)
    result = _extract_detail_page(page)
    result["query"] = q
    result["matched_candidates"] = len(candidates)
    return result
