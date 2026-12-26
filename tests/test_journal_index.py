from __future__ import annotations

from cnki_search_dl_mcp.journal_index import (
    build_journal_search_url,
    is_valid_cnki_journal_url,
    parse_journal_detail_text,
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


def test_parse_journal_detail_text_extracts_tags_and_avoids_false_positives():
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
"""
    res = parse_journal_detail_text(
        sample,
        name_cn="法学研究",
        name_en="Chinese Journal of Law",
        url="https://navi.cnki.net/knavi/detail?p=test",
    )
    assert res["name_cn"] == "法学研究"
    assert res["name_en"] == "Chinese Journal of Law"
    assert res["indexed_in"] == ["北大核心", "CSSCI"]
    assert "SCI" not in res["indexed_in"]
    assert "CAS" not in res["indexed_in"]
    assert "AMI" not in res["indexed_in"]
    assert "网络首发" not in res["indexed_in"]
    assert res["issn"] == "1002-896X"
    assert res["cn"] == "11-1162/D"
    assert res["frequency"] == "双月"
    assert res["impact_composite"] == "9.876"
    assert res["impact_comprehensive"] == "6.543"
