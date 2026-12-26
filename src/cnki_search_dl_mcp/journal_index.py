"""CNKI journal indexing & impact-factor query (北大核心 / CSSCI / CSCD / SCI / EI / 复合与综合影响因子)."""
from __future__ import annotations

import re
import unicodedata
from typing import Any
from urllib.parse import urlencode, urlparse

from .downloader import has_visible_tencent_captcha, has_visible_verification_text

JOURNAL_SEARCH_URL = "https://navi.cnki.net/knavi/journals/search"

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

_ASCII_TAG_PATTERNS: dict[str, re.Pattern[str]] = {
    tag: re.compile(rf"(?<![A-Za-z0-9]){re.escape(tag)}(?![A-Za-z0-9])")
    for tag in KNOWN_INDEX_TAGS
    if tag.isascii()
}

ISSN_RE = re.compile(r"^\d{4}-\d{3}[\dXx]$")
CN_RE = re.compile(r"^\d{2}-\d{4}")


def _norm_journal_name(value: str) -> str:
    """Normalize punctuation and spaces (handles full-width vs half-width parentheses)."""
    normalized = unicodedata.normalize("NFKC", value or "").casefold()
    return "".join(
        ch
        for ch in normalized
        if not ch.isspace() and not unicodedata.category(ch).startswith("P")
    )


def build_journal_search_url(query: str) -> str:
    """Build the direct CNKI journal search URL for journal title, ISSN, or CN number."""
    q = (query or "").strip()
    if ISSN_RE.match(q):
        field = "ISSN"
        term = q.upper()
    elif CN_RE.match(q):
        field = "CN"
        term = q.upper()
    else:
        field = "TI"
        term = _norm_journal_name(q) or q
    return f"{JOURNAL_SEARCH_URL}?{urlencode({'q': term, 'field': field})}"


def is_valid_cnki_journal_url(url: str) -> bool:
    """Strictly verify that a URL belongs to CNKI's official journal detail host and path."""
    try:
        parsed = urlparse((url or "").strip())
    except ValueError:
        return False
    if parsed.scheme not in ("http", "https"):
        return False
    host = (parsed.hostname or "").lower().rstrip(".")
    return host == "navi.cnki.net" and parsed.path.startswith("/knavi/detail")


def _extract_index_scope(body: str, *, name_cn: str = "", badge_text: str = "") -> str:
    """Extract only the journal badge and database-inclusion sections (avoiding global page nav/text)."""
    scopes: list[str] = []
    if badge_text:
        scopes.append(badge_text)

    m_header = re.search(r"Chinese.*?\n\s*\n([\s\S]*?)\n\s*\n基本信息", body)
    if not m_header and name_cn:
        m_header = re.search(re.escape(name_cn) + r"[\s\S]*?\n\s*\n([\s\S]*?)\n\s*\n基本信息", body)
    if m_header:
        scopes.append(m_header.group(1))

    m_db = re.search(r"该刊被以下数据库收录[：:\s]*([\s\S]{0,800}?)(?=\n收起|\n论文\n|期刊荣誉|\Z)", body)
    if m_db:
        scopes.append(m_db.group(1))

    return "\n".join(scopes)


def _tag_matches(tag: str, scope_text: str) -> bool:
    if not scope_text:
        return False
    if tag in _ASCII_TAG_PATTERNS:
        return bool(_ASCII_TAG_PATTERNS[tag].search(scope_text))
    return tag in scope_text


def parse_journal_detail_text(
    body_text: str,
    *,
    name_cn: str = "",
    name_en: str = "",
    url: str = "",
    badge_text: str = "",
) -> dict[str, Any]:
    """Parse CNKI journal detail page text (`navi.cnki.net/knavi/detail`) into structured metrics."""
    body = body_text or ""
    scope = _extract_index_scope(body, name_cn=name_cn, badge_text=badge_text)
    indexed_in = [tag for tag in KNOWN_INDEX_TAGS if _tag_matches(tag, scope)]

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
    if has_visible_tencent_captcha(page) or has_visible_verification_text(page):
        return {
            "error": "captcha",
            "message": "知网正显示腾讯滑块或安全验证，请在浏览器窗口中手动完成验证后重试。",
        }

    # Expand "更多介绍" so ISSN, CN, and full database-inclusion records become visible.
    try:
        clicked_more = page.evaluate(
            """() => {
                const btn = Array.from(document.querySelectorAll('a'))
                    .find(a => (a.innerText || '').includes('更多介绍'));
                if (btn) {
                    btn.click();
                    return true;
                }
                return false;
            }"""
        )
        if clicked_more:
            page.wait_for_timeout(600)
    except Exception:  # noqa: BLE001
        pass

    extracted: dict[str, str] = page.evaluate(
        """() => {
            const el = document.querySelector('h3.titbox, h3.titbox1');
            const titleText = el ? el.innerText.trim() : '';
            const badges = Array.from(
                document.querySelectorAll('.journalType span, .journalType a, p.journalType, .titbox ~ p')
            ).map(n => (n.innerText || '').trim()).filter(Boolean).join(' ');
            const bodyText = document.body ? document.body.innerText : '';
            return { titleText, badgeText: badges, bodyText };
        }"""
    )
    parts = [p.strip() for p in (extracted.get("titleText") or "").splitlines() if p.strip()]
    name_cn = parts[0] if parts else ""
    name_en = parts[1] if len(parts) > 1 else ""

    return parse_journal_detail_text(
        extracted.get("bodyText") or "",
        name_cn=name_cn,
        name_en=name_en,
        url=getattr(page, "url", "") or "",
        badge_text=extracted.get("badgeText") or "",
    )


def query_journal_index_on_page(page: Any, query: str) -> dict[str, Any]:
    """Query a journal's indexing status and impact factors by journal name, ISSN, CN, or detail URL."""
    q = (query or "").strip()
    if not q:
        return {"error": "empty_query", "message": "请提供期刊名称、ISSN、CN 号或知网期刊详情页 URL。"}

    if q.lower().startswith(("http://", "https://")):
        if not is_valid_cnki_journal_url(q):
            return {
                "error": "invalid_url",
                "message": "仅允许访问知网官方期刊详情页（https://navi.cnki.net/knavi/detail...）。",
            }
        page.goto(q, wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(2000)
        return _extract_detail_page(page)

    search_url = build_journal_search_url(q)
    page.goto(search_url, wait_until="domcontentloaded", timeout=30000)
    try:
        page.wait_for_selector('a[href*="/knavi/detail"]', state="attached", timeout=15000)
    except Exception:  # noqa: BLE001
        if has_visible_tencent_captcha(page) or has_visible_verification_text(page):
            return {
                "error": "captcha",
                "message": "知网出版物检索页正显示安全验证或腾讯滑块验证码，请在浏览器中手动完成验证后重试。",
            }
        return {
            "error": "not_found",
            "query": q,
            "message": f"未在知网出版物导航中找到匹配期刊：{q}",
        }

    candidates: list[dict[str, str]] = page.evaluate(
        """() => {
            const out = [];
            for (const link of document.querySelectorAll('a[href*="/knavi/detail"]')) {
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

    q_norm = _norm_journal_name(q)
    exact = next((c for c in candidates if _norm_journal_name(c["name"]) == q_norm), None)
    picked = exact or candidates[0]

    if not is_valid_cnki_journal_url(picked["url"]):
        return {"error": "invalid_url", "message": f"检索返回的详情链接非知网官方期刊地址：{picked['url']}"}

    page.goto(picked["url"], wait_until="domcontentloaded", timeout=30000)
    page.wait_for_timeout(2000)
    result = _extract_detail_page(page)
    result["query"] = q
    result["matched_candidates"] = len(candidates)
    return result
