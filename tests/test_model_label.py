"""Model labels are typed both as "迈瑞 TE9" and "迈瑞TE9"; both must work."""

from __future__ import annotations

from app.agents.market_researcher import MarketResearcher
from app.core.config import Settings
from app.services.model_label import label_from_title, model_key, split_model_label
from app.services.web_search import WebSearchService


def test_labels_without_space_are_split_into_vendor_and_model():
    assert split_model_label("迈瑞TE9") == ("迈瑞", "TE9")
    assert split_model_label("迈瑞 TE9") == ("迈瑞", "TE9")
    assert split_model_label("华声Carnation") == ("华声", "Carnation")
    assert split_model_label("西门子ACUSON Maple S") == ("西门子", "ACUSON Maple S")
    assert split_model_label("Mindray TE9") == ("Mindray", "TE9")
    assert split_model_label("TE9") == ("", "TE9")
    assert model_key("迈瑞TE9") == model_key("迈瑞 TE9") == "te9"


def test_registration_lookup_accepts_labels_without_space():
    assert MarketResearcher._registration_queries("迈瑞TE9") == [
        'site:120shop.cn "迈瑞" "TE9" 注册证号'
    ]
    assert MarketResearcher._registration_queries("TE9") == ['site:120shop.cn "TE9" 注册证号']
    planned = MarketResearcher._field_queries({"comparison_models": ["迈瑞TE9"]}, [])
    assert {kind for kind, _, model in planned if model == "迈瑞TE9"} >= {"registration", "sme"}


def test_canonical_product_matches_label_without_space():
    product = {"product_name": "TE9", "vendor_name": "深圳迈瑞生物医疗电子股份有限公司"}
    canonical = MarketResearcher.canonical_product(product, ["迈瑞TE9"])
    assert canonical is not None
    assert canonical["vendor_name"] == "迈瑞"
    assert canonical["product_name"] == "TE9"
    assert canonical["manufacturer_name"] == "深圳迈瑞生物医疗电子股份有限公司"


def test_canonical_product_accepts_a_shortened_compound_label():
    product = {"product_name": "Maple S", "vendor_name": "Siemens Healthineers"}
    canonical = MarketResearcher.canonical_product(product, ["西门子ACUSON Maple S"])
    assert canonical is not None
    assert canonical["vendor_name"] == "西门子"
    assert canonical["product_name"] == "ACUSON Maple S"


def test_research_survives_models_without_space():
    """Regression: "迈瑞TE9" raised ValueError (expected 2, got 1) in the search loop."""
    queries: list[str] = []

    class Factory:
        def create(self, agent_type):
            return object()  # no page content, so extraction is never reached

    settings = Settings(_env_file=None, llm_mode="openai_compatible", llm_model="qwen3.8-max",
                        web_search_enabled=True)
    search = WebSearchService(settings, search_callable=lambda query, limit: queries.append(query) or [])
    result = MarketResearcher(settings, Factory(), search).research({
        "title": "便携式彩超",
        "comparison_models": ["迈瑞TE9", "华声Carnation", "西门子ACUSON Maple S"],
    })
    assert result["mode"] == "langchain_structured_extraction"
    assert result["sources"] == []
    assert any('"迈瑞" "TE9"' in query for query in queries)
    assert any('"西门子" "ACUSON Maple S"' in query for query in queries)


def test_label_from_title_recovers_vendor_and_model():
    """知识库资料靠标题标注型号；没有这层推断，多厂商资料无法形成产品行。"""
    assert label_from_title("迈瑞 TE9 技术白皮书") == "迈瑞 TE9"
    assert label_from_title("迈瑞 TE9 参数") == "迈瑞 TE9"
    assert label_from_title("西门子 Maple S 超声诊断系统 彩页") == "西门子 Maple S"
    assert label_from_title("华声 康乃馨 说明书") == "华声 康乃馨"
    assert label_from_title("飞利浦 5500 便携式彩超 产品彩页.docx") == "飞利浦 5500"


def test_label_from_title_rejects_generic_document_names():
    assert label_from_title("模板-参数对比表（院内）") == ""
    assert label_from_title("便携式彩超") == ""
    assert label_from_title("彩超 说明书") == ""
    assert label_from_title("") == ""
