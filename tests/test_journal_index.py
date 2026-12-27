from __future__ import annotations

from unittest.mock import MagicMock

from cnki_search_dl_mcp.journal_index import (
    build_journal_search_url,
    is_valid_cnki_journal_url,
    parse_journal_detail_text,
    query_journal_index_on_page,
)


def test_build_journal_search_url_detects_field_and_normalizes_title():
    assert "field=ISSN" in build_journal_search_url("1671-7023")
    assert "field=CN" in build_journal_search_url("42-1673/C")
    url = build_journal_search_url("华中科技大学学报(社会科学版)")
    assert url.startswith("https://navi.cnki.net/knavi/journals/search?")
    assert "field=TI" in url


def test_is_valid_cnki_journal_url_rejects_spoofed_hosts():
    assert is_valid_cnki_journal_url("https://navi.cnki.net/knavi/detail?p=abc123")
    assert not is_valid_cnki_journal_url("https://evil.com/?r=navi.cnki.net/knavi/detail")
    assert not is_valid_cnki_journal_url("https://navi.cnki.net.evil.com/knavi/detail?p=1")
    assert not is_valid_cnki_journal_url("https://navi.cnki.net/other")
    assert not is_valid_cnki_journal_url("javascript:alert(1)")


def test_parse_journal_detail_text_extracts_year_qualified_tags_and_avoids_false_positives():
    # Includes "CSSCI", "CASS" (should NOT trigger SCI or CAS), "EXAMINE" (should NOT trigger AMI),
    # and "网络首发" only in global navigation bar above the title (should NOT trigger badge tag).
    sample = """
首页 | 网络首发 | 出版物检索

法学研究
Chinese Journal of Law

北大核心 CSSCI

基本信息
主办单位：中国社会科学院法学研究所 (CASS Law Institute)
出版周期：双月
ISSN：1002-896X
CN：11-1162/D
专辑名称：社会科学Ⅰ辑 (EXAMINE Science)
出版文献量：4520 篇
复合影响因子：9.876
综合影响因子：6.543

该刊被以下数据库收录：
中文核心期刊要目总览(2023年版)
CSSCI 中文社会科学引文索引(2023-2024)来源期刊
收起
"""
    res = parse_journal_detail_text(
        sample,
        name_cn="法学研究",
        name_en="Chinese Journal of Law",
        url="https://navi.cnki.net/knavi/detail?p=test",
    )
    assert res["name_cn"] == "法学研究"
    assert res["name_en"] == "Chinese Journal of Law"
    assert res["indexed_in"] == ["北大核心（2023年版）", "CSSCI（2023-2024）"]
    assert res["indexed_details"][0]["tag"] == "北大核心"
    assert res["indexed_details"][0]["years"] == "2023年版"
    assert res["indexed_details"][1]["tag"] == "CSSCI"
    assert res["indexed_details"][1]["years"] == "2023-2024"
    tags_only = [d["tag"] for d in res["indexed_details"]]
    assert tags_only == ["北大核心", "CSSCI"]
    assert "SCI" not in tags_only
    assert "CAS" not in tags_only
    assert "AMI" not in tags_only
    assert "网络首发" not in tags_only
    assert res["issn"] == "1002-896X"
    assert res["cn"] == "11-1162/D"
    assert res["frequency"] == "双月"
    assert res["impact_composite"] == "9.876"
    assert res["impact_comprehensive"] == "6.543"

    # 若页面仅展示无年份徽章，必须显式标注“未标明年份”
    undated = parse_journal_detail_text(
        "测试刊\nTest Journal\n\n北大核心\n\n基本信息\nISSN：1234-5678\n",
        name_cn="测试刊",
        badge_text="北大核心",
    )
    assert undated["indexed_in"] == ["北大核心（未标明年份）"]
    assert "未标明" in undated["index_year_note"]


def test_query_journal_index_fuzzy_match_returns_candidates_without_guessing():
    """回归测试 4（模糊匹配返回候选）：非精确匹配不猜第一条，返回标注“非精确匹配”的候选列表；精确匹配带年份口径。"""
    page = MagicMock()
    page.evaluate.return_value = [
        {"name": "法学研究", "url": "https://navi.cnki.net/knavi/detail?p=fxyj"},
        {"name": "中国法学", "url": "https://navi.cnki.net/knavi/detail?p=zgfx"},
    ]

    res = query_journal_index_on_page(page, "法学")
    assert res["exact_match"] is False
    assert res["match_type"] == "fuzzy"
    assert "非精确匹配" in res["match_label"]
    assert [c["name"] for c in res["candidates"]] == ["法学研究", "中国法学"]
    # 只访问了检索页，绝未偷偷点进第一条候选详情页
    assert page.goto.call_count == 1
    assert "/knavi/journals/search?" in page.goto.call_args[0][0]
