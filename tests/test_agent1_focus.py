from __future__ import annotations

import json
from io import BytesIO

from openpyxl import load_workbook

from app.agents.market_researcher import MarketResearcher
from app.core.config import Settings
from app.services.web_search import WebSearchService
from app.services.evidence import EvidenceService
from tests.conftest import wait_for_task


def test_named_models_are_searched_separately_and_other_transactions_are_rejected():
    models = ["迈瑞 TE9", "华声 Carnation", "西门子 ACUSON Maple S"]
    calls = []

    class FakeModel:
        def bind(self, response_format):
            return self

        def invoke(self, prompt):
            class Response:
                content = json.dumps({
                    "products": [],
                    "historical_transactions": [{
                        "product_name": "Eagus", "transaction_price": 1280000,
                        "source_url": "https://example.org/other", "price_basis": "unit_price",
                        "evidence": [{"url": "https://example.org/other", "quote": "规格型号：Eagus 单价：128万元"}],
                    }],
                    "conclusion": "模型声称所有产品均已成交",
                })
            return Response()

    class FakeFactory:
        def create(self, agent_type):
            assert agent_type == "market_research"
            return FakeModel()

    def search(query, limit):
        calls.append(query)
        model = next(name for name in models if name in query)
        kind = "transaction" if "中标" in query else "price" if "报价" in query else "product"
        return [{"title": model, "url": f"https://example.org/{kind}/{models.index(model)}"}]

    settings = Settings(_env_file=None, llm_mode="openai_compatible", web_search_enabled=True)
    service = WebSearchService(settings, search_callable=search)

    def fetch(url):
        if "/transaction/0" in url:
            content = ("采购人名称：测试医院\n货物类\n品牌：迈瑞\n规格型号：TE9\n"
                       "数量：1\n单价（元）：430000.0000\n货物类\n品牌：迈瑞\n"
                       "规格型号：Eagus\n数量：1\n单价（元）：1280000.0000")
        elif "/transaction/" in url:
            content = f"{models[int(url.rsplit('/', 1)[-1])]} 本页未披露对应型号的成交单价"
        else:
            content = f"官方资料：{models[int(url.rsplit('/', 1)[-1])]}"
        return {"url": url, "title": "测试来源", "content": content}

    service.fetch_page = fetch
    result = MarketResearcher(settings, FakeFactory(), service).research({
        "title": "便携式彩超", "comparison_models": models,
        "search_filters": {"regions": ["江苏", "浙江", "上海"], "hospital_level": "三级医院"},
    })
    assert len(calls) >= 15
    assert any("注册证号" in query for query in calls)
    assert any("设计使用年限" in query for query in calls)
    assert result["page_fetch"] == {"attempted": 9, "readable": 9, "unreadable": 0}
    assert all(result["model_search_coverage"][name]["readable_pages"] == 3 for name in models)
    assert [(t["product_name"], t["transaction_price"], t["price_basis"])
            for t in result["historical_transactions"]] == [("TE9", 430000, "unit_price")]
    assert "模型声称" not in result["conclusion"]


def test_named_models_remain_in_candidate_table_when_only_one_has_evidence(client, monkeypatch):
    quote = "迈瑞 TE9 便携式彩色多普勒超声系统"
    url = "https://www.mindray.com/cn/products/ultrasound/point-of-care/te9"
    source = {"url": url, "title": "TE9", "content": quote}

    def research(self, requirement, document_sources=None, agent_type="market_research",
                     search_web=True, knowledge_sources=None):
        return {"mode": "langchain_structured_extraction", "search_queries": [], "sources": [],
                "products": [{"vendor_name": "迈瑞", "product_name": "TE9", "facts": [{
                    "name": "产品名称", "value": "TE9", "category": "identity",
                    "evidence": [{"url": url, "quote": quote}],
                }]}],
                "historical_transactions": [{"product_name": "Eagus", "transaction_price": 1280000,
                                             "price_basis": "unit_price", "evidence": [{"url": url, "quote": quote}]},
                                            {"product_name": "TE9", "transaction_price": 430000,
                                             "price_basis": "unit_price", "evidence": [{"url": url, "quote": quote}]}],
                "evidence_sources": [source], "market_analysis": [], "errors": []}

    monkeypatch.setattr(MarketResearcher, "research", research)
    response = client.post("/api/v1/tasks/market-research", json={
        "requirement": {"title": "便携式彩超", "budget_max": 498000,
                        "comparison_models": ["迈瑞 TE9", "华声 Carnation", "西门子 ACUSON Maple S"]},
    })
    assert response.status_code == 202
    task_id = response.json()["id"]
    assert wait_for_task(client, task_id)["status"] == "needs_review"
    bundle = client.get(f"/api/v1/tasks/{task_id}/result").json()
    result = bundle["result"]
    assert len(result["candidate_comparison"]) == 3
    # 拿不到实时报价时用最近一笔同型号中标单价兜底：TE9 有了参考价即可进入排名，
    # 另外两款没有成交记录，仍然只留在候选表里。
    assert [product["product_name"] for product in result["products"]] == ["TE9"]
    assert result["products"][0]["price"] == 430000
    assert result["products"][0]["price_source"] == "historical_award"
    assert [t["product_name"] for t in result["historical_transactions"]] == ["TE9"]
    assert result["candidate_comparison"][0]["historical_unit_prices"][0]["amount_cny"] == 430000
    assert result["candidate_comparison"][0]["current_price_cny"] == 430000
    assert result["candidate_comparison"][0]["price_source"] == "historical_award"
    artifact = next(a for a in bundle["artifacts"] if a["kind"] == "xlsx")
    workbook = load_workbook(BytesIO(client.get(artifact["download_url"]).content), read_only=True)
    assert workbook.sheetnames == ["2026年度报名"]
    assert workbook.active.max_row == 4
    assert [workbook.active.cell(row, 10).value for row in range(2, 5)] == [
        "TE9", "Carnation", "ACUSON Maple S",
    ]
    workbook.close()


def test_qwen_timeout_preserves_evidence_and_explicit_unit_price():
    url = "https://example.org/announcement"
    model_options = []

    class SlowModel:
        def bind(self, **kwargs):
            model_options.append(kwargs)
            return self

        def invoke(self, prompt):
            raise TimeoutError("provider timed out")

    class Factory:
        def create(self, agent_type):
            return SlowModel()

    settings = Settings(_env_file=None, llm_mode="openai_compatible", llm_model="qwen3.8-max",
                        web_search_enabled=True)
    search = WebSearchService(settings, search_callable=lambda query, limit: [{"url": url, "title": "公告"}])
    search.fetch_page = lambda page_url: {"url": page_url, "title": "公告", "content": (
        "采购人名称：某医院\n规格型号：TE9\n数量：1\n单价（元）：430000.0000"
    )}
    result = MarketResearcher(settings, Factory(), search).research({
        "title": "便携式彩超", "comparison_models": ["迈瑞 TE9"],
    })
    assert result["products"] == []
    assert result["sources"] and result["evidence_sources"]
    assert result["historical_transactions"][0]["transaction_price"] == 430000
    assert result["errors"] == ["structured_extraction: TimeoutError"]
    assert model_options[0]["extra_body"] == {"enable_thinking": False}


def test_irrelevant_first_search_hit_is_skipped():
    model = "华声 Carnation"

    class AnswerModel:
        def bind(self, **kwargs):
            return self

        def invoke(self, prompt):
            class Response:
                content = '{"products":[],"historical_transactions":[]}'
            return Response()

    class Factory:
        def create(self, agent_type):
            return AnswerModel()

    settings = Settings(_env_file=None, llm_mode="openai_compatible", web_search_enabled=True)
    search = WebSearchService(settings, search_callable=lambda query, limit: [
        {"url": "https://example.org/social", "title": "无关微博"},
        {"url": "https://www.wisonic.com/pro", "title": "华声医疗产品"},
    ])
    search.fetch_page = lambda url: {"url": url, "title": "页面", "content": (
        "康乃馨 Carnation 彩色超声诊断系统" if "wisonic" in url else "其他新闻内容"
    )}
    result = MarketResearcher(settings, Factory(), search).research({
        "title": "便携式彩超", "comparison_models": [model],
    })
    assert result["page_fetch"]["readable"] == 1
    assert result["evidence_sources"][0]["url"] == "https://www.wisonic.com/pro"


def test_vendor_in_verified_page_title_supports_product_identity():
    url = "https://www.siemens-healthineers.cn/ultrasound/new-era-ultrasound/acuson-maple-s"
    quote = "ACUSON Maple S超声诊断系统"
    sources = [{"url": url, "title": "ACUSON Maple S超声诊断系统-西门子医疗",
                "content": quote}]
    product = {"vendor_name": "西门子", "product_name": "ACUSON Maple S", "facts": [{
        "name": "产品型号", "value": "ACUSON Maple S",
        "evidence": [{"url": url, "quote": quote}],
    }]}
    checked = EvidenceService(None).products([product], sources)
    assert checked[0]["identity_supported"] is True


def test_ccgp_column_table_unit_price_from_real_page_snapshot():
    snapshot = {"url": "https://www.ccgp.gov.cn/cggg/example.htm", "content": (
        "采购单位\n吉林大学第一医院\n四、主要标的信息\n序号\n供应商名称\n货物名称\n"
        "货物品牌\n货物型号\n货物数量\n货物单价(元)\n1\n某公司\n"
        "彩色超声诊断系统\n华声\nCarnation\n1台\n650000\n"
    )}
    found = MarketResearcher._announcement_transactions([snapshot], ["华声 Carnation"])
    assert len(found) == 1
    assert found[0]["transaction_price"] == 650000
    assert found[0]["price_basis"] == "unit_price"
    assert found[0]["vendor_name"] == "华声"
    assert "货物单价(元)" in found[0]["evidence"][0]["quote"]


def test_workflow_recovers_transaction_from_readable_announcement(client, monkeypatch):
    source = {"url": "https://www.ccgp.gov.cn/cggg/example.htm", "title": "成交公告", "content": (
        "采购单位\n吉林大学第一医院\n序号\n供应商名称\n货物名称\n"
        "货物品牌\n货物型号\n货物数量\n货物单价(元)\n1\n某公司\n"
        "彩色超声诊断系统\n华声\nCarnation\n1台\n650000\n"
    )}

    def research(self, requirement, document_sources=None, agent_type="market_research",
                     search_web=True, knowledge_sources=None):
        return {"mode": "langchain_structured_extraction", "search_queries": [], "sources": [],
                "products": [], "historical_transactions": [], "evidence_sources": [source],
                "market_analysis": [], "errors": []}

    monkeypatch.setattr(MarketResearcher, "research", research)
    response = client.post("/api/v1/tasks/market-research", json={"requirement": {
        "title": "便携式彩超", "comparison_models": ["华声 Carnation"],
    }})
    task_id = response.json()["id"]
    assert wait_for_task(client, task_id)["status"] == "needs_review"
    result = client.get(f"/api/v1/tasks/{task_id}/result").json()["result"]
    assert len(result["historical_transactions"]) == 1
    assert result["candidate_comparison"][0]["historical_unit_prices"][0]["amount_cny"] == 650000
    assert result["candidate_comparison"][0]["current_price_cny"] == 650000
    assert result["candidate_comparison"][0]["price_source"] == "historical_award"
    assert result["candidate_products"][0]["identity_supported"] is True


def test_historical_price_cannot_become_current_price_fact():
    model_name = "迈瑞 TE9"
    transaction_url = "https://www.ccgp.gov.cn/te9"
    listing_url = "https://supplier.example.com/te9"
    quote = "迈瑞 TE9 售价 480000 元"

    class Model:
        def bind(self, **kwargs):
            return self

        def invoke(self, prompt):
            class Response:
                content = json.dumps({"products": [{
                    "product_name": "TE9", "vendor_name": "迈瑞", "source_urls": [listing_url],
                    "facts": [
                        {"name": "价格", "value": 590000, "unit": "CNY", "category": "price",
                         "evidence": [{"url": transaction_url, "quote": "迈瑞 TE9 单价 590000 元"}]},
                        {"name": "价格", "value": 480000, "unit": "CNY", "category": "price",
                         "evidence": [{"url": listing_url, "quote": quote}]},
                    ],
                }]})
            return Response()

    class Factory:
        def create(self, agent_type):
            return Model()

    settings = Settings(_env_file=None, llm_mode="openai_compatible", web_search_enabled=True)
    search = WebSearchService(settings, search_callable=lambda query, limit: [{
        "url": transaction_url if "中标" in query else listing_url,
        "title": model_name,
    }])
    search.fetch_page = lambda url: {"url": url, "title": model_name,
                                      "content": "迈瑞 TE9 单价 590000 元" if url == transaction_url else quote}
    result = MarketResearcher(settings, Factory(), search).research({
        "title": "便携式彩超", "comparison_models": [model_name],
    })
    assert [(f["value"], f["evidence"][0]["url"]) for f in result["products"][0]["facts"]] == [
        (480000, listing_url),
    ]
