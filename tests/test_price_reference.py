from types import SimpleNamespace

from app.agents.market_researcher import MarketResearcher
from app.agents.workflows import WorkflowRunner
from app.services.evidence import assess_products

WEIGHTS = {"price": 0.4, "performance": 0.4, "service": 0.2}


def runner_with_reference(enabled: bool) -> WorkflowRunner:
    runner = object.__new__(WorkflowRunner)
    runner.model_factory = SimpleNamespace(
        settings=SimpleNamespace(historical_price_as_reference=enabled))
    runner.market_researcher = MarketResearcher.__new__(MarketResearcher)
    return runner


def transaction(product_name: str, price: float, date: str | None) -> dict:
    return {
        "product_name": product_name, "transaction_price": price, "price_basis": "unit_price",
        "announcement_date": date, "purchaser": "某市人民医院",
        "evidence": [{"url": "http://example.com/a", "quote": f"{product_name} 单价 {price}"}],
    }


def test_historical_award_becomes_reference_price():
    """厂商实时报价拿不到时，最近一笔同型号中标单价要能撑起价格维度。"""
    products = [{"vendor_name": "迈瑞", "product_name": "TE9", "facts": []}]
    transactions = [
        transaction("TE9", 268000.0, "2025-06-01"),
        transaction("TE9", 280000.0, "2026-03-09"),
    ]

    runner = runner_with_reference(True)
    result = runner._apply_historical_price_reference(products, transactions)

    price_facts = [f for f in result[0]["facts"] if f["category"] == "price"]
    assert len(price_facts) == 1
    assert price_facts[0]["value"] == 280000.0
    assert price_facts[0]["price_source"] == "historical_award"
    assert "2026-03-09" in price_facts[0]["price_note"]


def test_current_quote_is_never_overridden():
    products = [{"vendor_name": "迈瑞", "product_name": "TE9", "facts": [
        {"name": "价格", "value": 310000.0, "unit": "CNY", "category": "price",
         "evidence": [{"url": "http://example.com/quote", "quote": "报价 310000 元"}]},
    ]}]

    result = runner_with_reference(True)._apply_historical_price_reference(
        products, [transaction("TE9", 280000.0, "2026-03-09")])

    assert [f["value"] for f in result[0]["facts"] if f["category"] == "price"] == [310000.0]


def test_reference_price_can_be_switched_off():
    products = [{"vendor_name": "迈瑞", "product_name": "TE9", "facts": []}]

    result = runner_with_reference(False)._apply_historical_price_reference(
        products, [transaction("TE9", 280000.0, "2026-03-09")])

    assert result[0]["facts"] == []


def test_reference_price_flows_into_assessment():
    requirement = {"functions": [], "service_requirements": [], "indicators": [],
                   "search_filters": {"origin": "any"}, "budget_max": 700000}
    products = runner_with_reference(True)._apply_historical_price_reference(
        [{"vendor_name": "迈瑞", "product_name": "TE9", "identity_supported": True, "facts": []}],
        [transaction("TE9", 280000.0, "2026-03-09")])

    item = assess_products(products, requirement, [], WEIGHTS)[0]

    assert item["price"] == 280000.0
    assert item["price_source"] == "historical_award"
    assert "价格" not in item["review_reason"]


def test_manual_price_and_service_value_are_accepted():
    """人工在复核里填的实时报价与质保承诺，要能进入判定而不是被当成缺证据。"""
    requirement = {"functions": [], "service_requirements": ["明确质保期限"], "indicators": [],
                   "search_filters": {"origin": "any"}, "budget_max": 700000}
    product = {
        "vendor_name": "迈瑞", "product_name": "TE9", "identity_supported": True,
        "facts": [
            {"name": "价格", "value": 305000.0, "unit": "CNY", "category": "price",
             "manual": True, "note": "按厂家 2026-11 口头报价录入", "evidence": []},
            {"name": "明确质保期限", "value": True, "category": "service",
             "manual": True, "note": "投标承诺整机 3 年", "evidence": []},
        ],
    }

    item = assess_products([product], requirement, [], WEIGHTS)[0]

    assert item["price"] == 305000.0
    assert item["price_source"] == "manual"
    assert item["verification_status"] == "met"
    assert item["ranking_eligible"] is True


def test_manual_service_text_value_counts_as_met():
    """复核人写"3 年"而不是勾"是"，也必须判满足——否则填了等于没填。"""
    requirement = {"functions": ["平板式屏幕"], "service_requirements": ["明确质保期限"],
                   "indicators": [], "search_filters": {"origin": "any"}, "budget_max": 700000}
    product = {
        "vendor_name": "华声", "product_name": "Carnation", "identity_supported": True,
        "facts": [
            {"name": "明确质保期限", "value": "3 年", "category": "service",
             "manual": True, "note": "合同承诺整机 3 年", "evidence": []},
            {"name": "平板式屏幕", "value": "是", "category": "technical",
             "manual": True, "note": "说明书标注平板形态", "evidence": []},
        ],
    }

    item = assess_products([product], requirement, [], WEIGHTS)[0]

    states = {a["name"]: a["status"] for a in item["assessments"]}
    assert states["明确质保期限"] == "met"
    assert states["平板式屏幕"] == "met"


def test_manual_negative_answer_is_not_met():
    """勾"否"必须判不满足，不能被"非空即满足"吞掉。"""
    requirement = {"functions": ["平板式屏幕"], "service_requirements": [], "indicators": [],
                   "search_filters": {"origin": "any"}, "budget_max": 700000}
    product = {
        "vendor_name": "西门子", "product_name": "Maple S", "identity_supported": True,
        "facts": [{"name": "平板式屏幕", "value": "不支持", "category": "technical",
                   "manual": True, "note": "规格书仅 IPS 平板转换技术", "evidence": []}],
    }

    item = assess_products([product], requirement, [], WEIGHTS)[0]

    state = next(a for a in item["assessments"] if a["name"] == "平板式屏幕")
    assert state["status"] == "not_met"
    assert item["ranking_eligible"] is False


def test_manual_value_overrides_conflicting_evidence():
    """原文与人工结论不一致时以复核结论为准，不能判成冲突后继续卡住。"""
    requirement = {"functions": [], "service_requirements": ["明确质保期限"], "indicators": [],
                   "search_filters": {"origin": "any"}, "budget_max": 700000}
    product = {
        "vendor_name": "迈瑞", "product_name": "TE9", "identity_supported": True,
        "facts": [
            {"name": "明确质保期限", "value": True, "category": "service",
             "evidence": [{"document_id": "d1", "chunk_id": 1, "quote": "整机保修 2 年"}]},
            {"name": "明确质保期限", "value": "3 年", "category": "service",
             "manual": True, "note": "复核确认投标承诺 3 年", "evidence": []},
        ],
    }

    item = assess_products([product], requirement, [], WEIGHTS)[0]

    state = next(a for a in item["assessments"] if a["name"] == "明确质保期限")
    assert state["status"] == "met"
    assert state["value"] == "3 年"


def test_missing_requirement_explains_which_evidence_is_absent():
    """复核项要说清缺什么，而不是一句"无法比较"。"""
    requirement = {"functions": ["平板式屏幕"], "service_requirements": [], "indicators": [],
                   "search_filters": {"origin": "any"}, "budget_max": 700000}
    product = {"vendor_name": "华声", "product_name": "Carnation", "identity_supported": True,
               "facts": []}

    item = assess_products([product], requirement, [], WEIGHTS)[0]

    state = next(a for a in item["assessments"] if a["name"] == "平板式屏幕")
    assert state["kind"] == "boolean"
    assert "未找到" in state["reason"] and "平板式屏幕" in state["reason"]
