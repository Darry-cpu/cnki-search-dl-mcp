"""CNKI journal indexing & impact-factor query (strict matching + year-qualified indexing tags)."""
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

# Aliases used inside CNKI's "该刊被以下数据库收录" block that map to canonical index tags.
_TAG_ALIASES: dict[str, tuple[str, ...]] = {
    "北大核心": ("北大核心", "中文核心期刊要目总览", "中文核心"),
    "CSSCI": ("CSSCI", "中文社会科学引文索引"),
    "CSCD": ("CSCD", "中国科学引文数据库"),
    "SCI": ("SCI", "Science Citation Index"),
    "EI": ("EI", "工程索引"),
    "CAS": ("CAS", "化学文摘"),
    "JST": ("JST", "日本科学技术振兴机构"),
    "WJCI": ("WJCI", "科技期刊世界影响力指数"),
    "AMI": ("AMI", "人文社会科学期刊AMI"),
    "Scopus": ("Scopus",),
    "卓越期刊": ("卓越期刊", "中国科技期刊卓越行动计划"),
    "网络首发": ("网络首发",),
}

_REGEX_TAG_PATTERNS: dict[str, re.Pattern[str]] = {
    # Match "科学引文索引" for SCI only when NOT part of "社会科学引文索引" (CSSCI)
    "SCI": re.compile(r"(?<!社会)科学引文索引"),
}

_ASCII_TOKEN_PATTERNS: dict[str, re.Pattern[str]] = {
    tok: re.compile(rf"(?<![A-Za-z0-9]){re.escape(tok)}(?![A-Za-z0-9])")
    for aliases in _TAG_ALIASES.values()
    for tok in aliases
    if tok.isascii()
}

_YEAR_SPAN_RE = re.compile(
    r"(?<!\d)((?:19|20)\d{2}(?:\s*[-–—~、,/]\s*(?:19|20)\d{2})*(?:年版|年度|版)?)"
)

ISSN_RE = re.compile(r"^\d{4}-\d{3}[\dXx]$")
CN_RE = re.compile(r"^\d{2}-\d{4}")
MAX_FUZZY_CANDIDATES = 20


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


def _extract_badge_scope(body: str, *, name_cn: str = "", badge_text: str = "") -> str:
    """Extract only the header/badge section (avoiding global page nav/text)."""
    scopes: list[str] = []
    if badge_text:
        scopes.append(badge_text)

    m_header = re.search(r"Chinese.*?\n\s*\n([\s\S]*?)\n\s*\n基本信息", body)
    if not m_header and name_cn:
        m_header = re.search(re.escape(name_cn) + r"[\s\S]*?\n\s*\n([\s\S]*?)\n\s*\n基本信息", body)
    if m_header:
        scopes.append(m_header.group(1))
    return "\n".join(scopes)


def _extract_db_inclusion_block(body: str) -> str:
    """Extract the `该刊被以下数据库收录` section which carries edition/year qualifiers."""
    m_db = re.search(
        r"该刊被以下数据库收录[：:\s]*([\s\S]{0,1500}?)(?=\n收起|\n论文\n|期刊荣誉|\Z)",
        body,
    )
    return m_db.group(1).strip() if m_db else ""


def _token_matches(token: str, text: str) -> bool:
    if not text:
        return False
    pat = _ASCII_TOKEN_PATTERNS.get(token)
    if pat is not None:
        return bool(pat.search(text))
    return token in text


def _tag_matches_text(tag: str, text: str) -> bool:
    if any(_token_matches(tok, text) for tok in _TAG_ALIASES.get(tag, (tag,))):
        return True
    extra = _REGEX_TAG_PATTERNS.get(tag)
    return bool(extra and text and extra.search(text))


def _extract_years_from_clause(clause: str) -> str:
    """Extract normalized year/edition qualifiers (and optional 扩展版/来源期刊 qualifier) from a clause."""
    matches = _YEAR_SPAN_RE.findall(clause or "")
    if not matches:
        return ""
    cleaned = list(dict.fromkeys(re.sub(r"\s+", "", m) for m in matches))
    years_str = "、".join(cleaned)
    if "扩展版" in clause and "含扩展版" not in clause:
        years_str += " 扩展版"
    elif "含扩展版" in clause:
        years_str += " 含扩展版"
    return years_str


def _extract_tag_year_in_inline_text(tag: str, text: str) -> str:
    """Extract a year qualifier immediately following a tag in badge/header text, e.g. `北大核心(2023)`."""
    if not text:
        return ""
    for tok in _TAG_ALIASES.get(tag, (tag,)):
        if tok.isascii():
            pat = re.compile(
                rf"(?<![A-Za-z0-9]){re.escape(tok)}(?![A-Za-z0-9])[^\n；;]{{0,24}}?[（(]([^）)]+)[）)]"
            )
        else:
            pat = re.compile(rf"{re.escape(tok)}[^\n；;]{{0,24}}?[（(]([^）)]+)[）)]")
        m = pat.search(text)
        if m:
            yrs = _extract_years_from_clause(m.group(1))
            if yrs:
                return yrs
    return ""


def _extract_indexed_details(
    body: str,
    *,
    name_cn: str = "",
    badge_text: str = "",
) -> tuple[list[dict[str, str]], str]:
    """Return `(indexed_details, index_year_note)` where every tag carries its year/edition scope."""
    db_block = _extract_db_inclusion_block(body)
    badge_scope = _extract_badge_scope(body, name_cn=name_cn, badge_text=badge_text)

    # Split database inclusion records into individual clauses so one database's year never bleeds into another.
    clauses = [
        c.strip()
        for c in re.split(r"[\n；;]+", db_block)
        if c.strip()
    ]

    details: list[dict[str, str]] = []
    undated_count = 0
    for tag in KNOWN_INDEX_TAGS:
        matched_clauses = [c for c in clauses if _tag_matches_text(tag, c)]
        in_badge = _tag_matches_text(tag, badge_scope)
        if not matched_clauses and not in_badge:
            continue

        years_list: list[str] = []
        raw_parts: list[str] = []
        for clause in matched_clauses:
            raw_parts.append(clause)
            yr = _extract_years_from_clause(clause)
            if yr and yr not in years_list:
                years_list.append(yr)

        source = "该刊被以下数据库收录" if matched_clauses else "页面徽章"
        if not years_list and in_badge:
            badge_yr = _extract_tag_year_in_inline_text(tag, badge_scope)
            if badge_yr:
                years_list.append(badge_yr)
                if not matched_clauses:
                    source = "页面徽章"

        if years_list:
            years = " / ".join(years_list)
        else:
            years = "未标明年份"
            undated_count += 1
            if not matched_clauses:
                source = "页面徽章（未标明年份）"

        details.append(
            {
                "tag": tag,
                "years": years,
                "label": f"{tag}（{years}）",
                "source": source,
                "raw": "；".join(raw_parts),
            }
        )

    if not details:
        note = "页面未检出已知核心数据库收录标签。"
    elif undated_count == 0:
        note = "收录标签年份口径均取自知网期刊详情页标明版本/年份，请注意核对是否为最新一轮目录。"
    elif undated_count == len(details):
        note = "知网当前页面仅展示无年份徽章（未标明具体收录年份/届次），请以目标数据库最新目录核实。"
    else:
        note = "部分收录标签取自「该刊被以下数据库收录」并附带年份，其余标注「未标明年份」者仅来自页面徽章，请以最新目录核实。"
    return details, note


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
    indexed_details, index_year_note = _extract_indexed_details(
        body,
        name_cn=name_cn,
        badge_text=badge_text,
    )
    indexed_in = [item["label"] for item in indexed_details]

    def _match(pattern: str) -> str:
        m = re.search(pattern, body)
        return m.group(1).strip() if m else ""

    return {
        "name_cn": name_cn,
        "name_en": name_en,
        "url": url,
        "indexed_in": indexed_in,
        "indexed_details": indexed_details,
        "index_year_note": index_year_note,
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

    # Expand "更多介绍" so ISSN, CN, and full database-inclusion year records become visible.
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


def _dedupe_valid_candidates(candidates: list[dict[str, str]]) -> list[dict[str, str]]:
    seen: set[str] = set()
    out: list[dict[str, str]] = []
    for c in candidates:
        name = (c.get("name") or "").strip()
        url = (c.get("url") or "").strip()
        if not name or not is_valid_cnki_journal_url(url):
            continue
        if url in seen:
            continue
        seen.add(url)
        out.append({"name": name, "url": url})
    return out


def _fuzzy_candidates_response(
    query: str,
    candidates: list[dict[str, str]],
    *,
    match_type: str = "fuzzy",
    match_label: str = "非精确匹配",
    message: str | None = None,
) -> dict[str, Any]:
    shown = candidates[:MAX_FUZZY_CANDIDATES]
    default_msg = (
        f"未找到与「{query}」完全匹配的期刊（{match_label}），不自动猜测第一条结果；"
        f"共返回 {len(candidates)} 个候选期刊，请确认后传入精确刊名或对应详情页 URL 重新查询。"
    )
    return {
        "exact_match": False,
        "match_type": match_type,
        "match_label": match_label,
        "query": query,
        "message": message or default_msg,
        "candidates": shown,
        "matched_candidates": len(candidates),
    }


def query_journal_index_on_page(page: Any, query: str) -> dict[str, Any]:
    """Query a journal's indexing status and impact factors by journal name, ISSN, CN, or detail URL.

    Never silently falls back to the first search result when no exact match exists;
    returns a clearly labeled non-exact candidate list (`非精确匹配`) instead.
    """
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
        res = _extract_detail_page(page)
        if "error" not in res:
            res["exact_match"] = True
            res["match_type"] = "url"
            res["match_label"] = "精确匹配（详情页 URL）"
            res["query"] = q
        return res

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

    raw_candidates: list[dict[str, str]] = page.evaluate(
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
    valid_candidates = _dedupe_valid_candidates(raw_candidates)
    if not valid_candidates:
        return {
            "error": "not_found",
            "query": q,
            "message": f"未在知网出版物导航中找到匹配期刊：{q}",
        }

    is_issn = bool(ISSN_RE.match(q))
    is_cn = bool(CN_RE.match(q))
    if is_issn or is_cn:
        if len(valid_candidates) != 1:
            return _fuzzy_candidates_response(q, valid_candidates)
        picked = valid_candidates[0]
        page.goto(picked["url"], wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(2000)
        result = _extract_detail_page(page)
        if "error" in result:
            return result
        target_val = (result.get("issn") if is_issn else result.get("cn")) or ""
        if target_val.strip().upper() != q.upper():
            return _fuzzy_candidates_response(
                q,
                valid_candidates,
                message=(
                    f"检索返回期刊「{result.get('name_cn') or picked['name']}」的"
                    f"{'ISSN' if is_issn else 'CN'}（{target_val or '空'}）与查询「{q}」不完全一致（非精确匹配），"
                    "请核对候选列表后确认。"
                ),
            )
        result["exact_match"] = True
        result["match_type"] = "exact"
        result["match_label"] = "精确匹配"
        result["query"] = q
        result["matched_candidates"] = len(valid_candidates)
        return result

    q_norm = _norm_journal_name(q)
    exact_matches = [c for c in valid_candidates if _norm_journal_name(c["name"]) == q_norm]
    if not exact_matches:
        return _fuzzy_candidates_response(q, valid_candidates)
    if len(exact_matches) > 1:
        return _fuzzy_candidates_response(
            q,
            exact_matches,
            match_type="ambiguous",
            match_label="非精确匹配（存在多个同名候选）",
            message=(
                f"找到 {len(exact_matches)} 个与「{q}」同名的候选期刊（非精确匹配），"
                "请从 candidates 中选择目标详情页 URL 重新查询。"
            ),
        )

    picked = exact_matches[0]
    page.goto(picked["url"], wait_until="domcontentloaded", timeout=30000)
    page.wait_for_timeout(2000)
    result = _extract_detail_page(page)
    if "error" not in result:
        result["exact_match"] = True
        result["match_type"] = "exact"
        result["match_label"] = "精确匹配"
        result["query"] = q
        result["matched_candidates"] = len(valid_candidates)
    return result
