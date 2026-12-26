from __future__ import annotations

from cnki_search_dl_mcp.journal_index import parse_journal_detail_text


def test_parse_journal_detail_text_extracts_tags_and_metrics():
    sample = """
法学研究
Chinese Journal of Law

北大核心 CSSCI AMI 网络首发

基本信息
主办单位：中国社会科学院法学研究所
出版周期：双月
ISSN：1002-896X
CN：11-1162/D
专辑名称：社会科学Ⅰ辑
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
    assert "北大核心" in res["indexed_in"]
    assert "CSSCI" in res["indexed_in"]
    assert "AMI" in res["indexed_in"]
    assert res["issn"] == "1002-896X"
    assert res["cn"] == "11-1162/D"
    assert res["sponsor"] == "中国社会科学院法学研究所"
    assert res["frequency"] == "双月"
    assert res["impact_composite"] == "9.876"
    assert res["impact_comprehensive"] == "6.543"
