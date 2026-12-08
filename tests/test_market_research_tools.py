import json
from io import BytesIO

import httpx
from reportlab.pdfgen import canvas

from app.agents.market_researcher import MarketResearcher
from app.core.config import Settings
from app.llm.factory import ModelFactory
from app.services.evidence import EvidenceService
from app.services.web_search import WebSearchService


def test_mock_mode_searches_products_vendors_transactions_and_prices(tmp_path):
    calls: list[str] = []

    def fake_search(query: str, limit: int):
        calls.append(query)
        return [
            {
                "title": f"结果 {len(calls)}",
                "href": f"https://example.com/{len(calls)}",
                "body": "公开资料摘要",
            }
        ][:limit]

    settings = Settings(
        database_url=f"sqlite:///{(tmp_path / 'test.db').as_posix()}",
        upload_dir=tmp_path / "uploads",
        artifact_dir=tmp_path / "artifacts",
        llm_mode="mock",
        web_search_enabled=True,
    )
    service = WebSearchService(settings, search_callable=fake_search)
    researcher = MarketResearcher(settings, ModelFactory(settings), service)
    result = researcher.research(
        {
            "title": "医用低温冰箱",
            "functions": ["样本保存"],
            "indicators": [{"name": "温度", "target": "-80℃"}],
        }
    )

    assert len(calls) == 4
    assert {item["source_type"] for item in result["sources"]} == {
        "products",
        "vendors",
        "transactions",
        "prices",
    }
    assert result["mode"] == "deterministic_tools"
    assert result["products"] == []


def test_real_mode_extracts_only_from_fetched_pages(tmp_path):
    class FakeModel:
        def bind(self, response_format):
            assert response_format == {"type": "json_object"}
            return self

        def invoke(self, prompt):
            assert "https://example.com/product" in prompt
            class Response:
                content = json.dumps({
                    "products": [
                        {"product_name": "无效记录"},
                        {
                            "product_name": "样例产品",
                            "vendor_name": "样例厂商",
                            "price": 6000,
                            "meets_required": True,
                            "source_urls": ["https://example.com/product", "https://invalid.example"],
                        }
                    ],
                    "historical_transactions": [
                        {"source_url": "https://invalid.example"}
                    ],
                    "conclusion": "仅供测试",
                })

            return Response()

    class FakeFactory:
        def create(self, agent_type):
            assert agent_type == "market_research"
            return FakeModel()

    calls = []

    def fake_search(query, limit):
        calls.append(query)
        return [{"title": "产品页", "url": "https://example.com/product"}]

    settings = Settings(
        _env_file=None,
        database_url=f"sqlite:///{(tmp_path / 'test.db').as_posix()}",
        llm_mode="openai_compatible",
        web_search_enabled=True,
    )
    service = WebSearchService(settings, search_callable=fake_search)
    service.fetch_page = lambda url: {"url": url, "title": "产品页", "content": "公开参数"}
    result = MarketResearcher(settings, FakeFactory(), service).research(
        {"title": "采购测试", "functions": [], "indicators": [], "budget_max": 5000}
    )

    assert len(calls) == 4
    assert result["mode"] == "langchain_structured_extraction"
    assert result["products"][0]["source_urls"] == ["https://example.com/product"]
    assert result["products"][0]["meets_required"] is False
    assert result["products"][0]["review_reason"] == "参考价格超过预算上限"
    assert result["historical_transactions"] == []
    assert any(error.startswith("structured_extraction: invalid_product")
               for error in result["errors"])
    assert result["page_fetch"] == {"attempted": 1, "readable": 1, "unreadable": 0}


def test_unreadable_pages_are_summarized_once(tmp_path):
    class FakeModel:
        def bind(self, response_format):
            return self

        def invoke(self, prompt):
            class Response:
                content = '{"products": [], "historical_transactions": [], "conclusion": "资料不足"}'

            return Response()

    class FakeFactory:
        def create(self, agent_type):
            return FakeModel()

    calls = []

    def fake_search(query, limit):
        calls.append(query)
        return [{"title": "不可访问", "url": f"https://example.com/{len(calls)}"}]

    def fail_fetch(url):
        request = httpx.Request("GET", url)
        response = httpx.Response(403, request=request)
        raise httpx.HTTPStatusError("Forbidden", request=request, response=response)

    settings = Settings(
        _env_file=None,
        database_url=f"sqlite:///{(tmp_path / 'test.db').as_posix()}",
        llm_mode="openai_compatible",
        web_search_enabled=True,
    )
    service = WebSearchService(settings, search_callable=fake_search)
    service.fetch_page = fail_fetch

    result = MarketResearcher(settings, FakeFactory(), service).research(
        {"title": "采购测试", "functions": [], "indicators": []}
    )

    assert result["page_fetch"] == {"attempted": 4, "readable": 0, "unreadable": 4}
    assert result["errors"] == [
        "4 个网页正文无法读取（HTTP 403 4 次），已跳过；搜索链接仍可人工核验。"
    ]
    assert all(source["page_status"] == "unreadable" for source in result["sources"])


def test_named_model_reads_second_page_and_late_price_evidence():
    quote = "TE9 便携式彩超 售价 428000 元，配置含两把探头"
    price_url = "https://example.org/price/second"

    class FakeModel:
        def bind(self, **kwargs):
            return self

        def invoke(self, prompt):
            assert quote in prompt

            class Response:
                content = json.dumps({"products": [{
                    "product_name": "TE9", "vendor_name": "迈瑞", "source_urls": [price_url],
                    "facts": [{"name": "价格", "value": 428000, "unit": "元", "category": "price",
                               "evidence": [{"url": price_url, "quote": quote}]}],
                }]})

            return Response()

    class FakeFactory:
        def create(self, agent_type):
            return FakeModel()

    def search(query, limit):
        kind = "price" if "价格" in query or "售价" in query else "other"
        return [{"url": f"https://example.org/{kind}/{position}", "title": "迈瑞 TE9"}
                for position in ("first", "second")]

    settings = Settings(_env_file=None, llm_mode="openai_compatible", web_search_enabled=True)
    service = WebSearchService(settings, search_callable=search)
    service.fetch_page = lambda url: {"url": url, "title": "迈瑞 TE9", "content": (
        "迈瑞 TE9\n" + "产品导航。" * 1700 + "\n" + quote if url == price_url else "迈瑞 TE9 产品概览"
    )}
    result = MarketResearcher(settings, FakeFactory(), service).research({
        "title": "便携式彩超", "comparison_models": ["迈瑞 TE9"]
    })
    assert result["page_fetch"]["readable"] >= 2
    assert result["products"][0]["facts"][0]["value"] == 428000
    verified = EvidenceService(None).products(result["products"], result["evidence_sources"])
    assert verified[0]["facts"][0]["evidence_status"] == "supported"


def test_web_fetch_reads_public_pdf_product_manual(monkeypatch):
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer)
    pdf.drawString(40, 750, "TE9 probe ports: 3")
    pdf.save()
    url = "https://example.org/manual.pdf"

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def get(self, target):
            return httpx.Response(200, request=httpx.Request("GET", target),
                                  headers={"content-type": "application/pdf"}, content=buffer.getvalue())

    monkeypatch.setattr("app.services.web_search.httpx.Client", FakeClient)
    service = WebSearchService(Settings(_env_file=None))
    page = service.fetch_page(url)
    assert "TE9 probe ports: 3" in page["content"]


def test_missing_registration_triggers_targeted_search_and_supported_fact():
    registration_url = "https://example.org/registration"
    quote = "迈瑞 TE9 注册证号：粤械注准20212060876"

    class FakeModel:
        def bind(self, **kwargs):
            return self

        def invoke(self, prompt):
            assert quote in prompt

            class Response:
                content = json.dumps({"products": [{
                    "product_name": "TE9", "vendor_name": "迈瑞",
                    "source_urls": [registration_url],
                    "facts": [{"name": "注册证号", "value": "粤械注准20212060876",
                               "category": "identity",
                               "evidence": [{"url": registration_url, "quote": quote}]}],
                }]})

            return Response()

    class FakeFactory:
        def create(self, agent_type):
            return FakeModel()

    def search(query, limit):
        if "注册证号" in query:
            return [{"url": registration_url, "title": "迈瑞 TE9 注册信息"}]
        return [{"url": "https://example.org/product", "title": "迈瑞 TE9 产品"}]

    service = WebSearchService(Settings(_env_file=None, llm_mode="openai_compatible"),
                               search_callable=search)
    service.fetch_page = lambda url: {"url": url, "title": "迈瑞 TE9", "content": (
        quote if url == registration_url else "迈瑞 TE9 便携式超声产品"
    )}
    researcher = MarketResearcher(service.settings, FakeFactory(), service)
    result = researcher.research({"title": "便携式彩超", "comparison_models": ["迈瑞 TE9"]})
    assert result["field_search_coverage"]["迈瑞 TE9"]["registration"]["readable_pages"] == 1
    checked = EvidenceService(None).products(result["products"], result["evidence_sources"])
    assert checked[0]["facts"][0]["evidence_status"] == "supported"


def test_targeted_registration_rejects_unrelated_article():
    assert not MarketResearcher._page_has_field(
        {"content": "迈瑞 TE9 产品介绍，没有注册证编号。"}, "registration"
    )
    assert MarketResearcher._page_has_field(
        {"content": "型号 TE9\n注册证号：粤械注准20212060876"}, "registration"
    )


def test_canonical_product_merges_manufacturer_alias_but_excludes_variant():
    requested = ["迈瑞 TE9"]
    merged = MarketResearcher.canonical_product({
        "vendor_name": "深圳迈瑞生物医疗电子股份有限公司",
        "product_name": "迈瑞 TE9",
    }, requested)
    assert merged["vendor_name"] == "迈瑞"
    assert merged["product_name"] == "TE9"
    assert MarketResearcher.canonical_product({
        "vendor_name": "迈瑞", "product_name": "Anesus TE9"
    }, requested) is None


def test_registration_fallback_uses_one_model_specific_certificate():
    registration_url = "https://example.org/te9-registration"

    class FakeModel:
        def bind(self, **kwargs):
            return self

        def invoke(self, prompt):
            class Response:
                content = json.dumps({"products": [{
                    "product_name": "TE9", "vendor_name": "迈瑞",
                    "source_urls": [registration_url], "facts": [],
                }]})

            return Response()

    class FakeFactory:
        def create(self, agent_type):
            return FakeModel()

    def search(query, limit):
        if "注册证号" in query:
            return [{"url": registration_url, "title": "迈瑞 TE9 注册证"}]
        return []

    settings = Settings(_env_file=None, llm_mode="openai_compatible")
    service = WebSearchService(settings, search_callable=search)
    service.fetch_page = lambda url: {"url": url, "title": "迈瑞 TE9",
                                      "content": "迈瑞 TE9\n注册证号 粤械注准20212060876"}
    result = MarketResearcher(settings, FakeFactory(), service).research({
        "title": "便携式彩超", "comparison_models": ["迈瑞 TE9"]
    })
    fact = next(fact for fact in result["products"][0]["facts"]
                if fact["name"] == "注册证号")
    assert fact["value"] == "粤械注准20212060876"
    assert EvidenceService(None).validate(fact["evidence"][0], result["evidence_sources"])

