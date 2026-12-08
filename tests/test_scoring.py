import pytest
from pydantic import ValidationError

from app.schemas.api import ScoreWeights
from app.services.scoring import score_products


def test_default_weights_and_stable_ranking():
    weights = ScoreWeights().model_dump(exclude={"adjustment_reason"})
    products = [
        {"product_name": "B", "vendor_name": "V2", "price": 100, "performance_score": 80, "service_score": 80},
        {"product_name": "A", "vendor_name": "V1", "price": 100, "performance_score": 80, "service_score": 80},
    ]
    result = score_products(products, weights)
    assert [item["product_name"] for item in result] == ["A", "B"]
    assert result[0]["score_breakdown"]["price"] == 100


def test_weights_must_sum_to_one():
    with pytest.raises(ValidationError):
        ScoreWeights(price=0.5, performance=0.5, service=0.5)



def test_empty_service_group_does_not_block_ranking():
    """需求里没写服务条款时，服务权重不该让产品永远"评分不完整"。"""
    from app.services.evidence import assess_products

    requirement = {
        "functions": ["平板式屏幕"], "service_requirements": [], "indicators": [],
        "search_filters": {"origin": "any"}, "budget_max": None,
    }
    weights = {"price": 0.4, "performance": 0.4, "service": 0.2}
    product = {
        "vendor_name": "迈瑞", "product_name": "TE9", "identity_supported": True,
        "facts": [{"name": "平板式屏幕", "value": True, "category": "technical",
                   "evidence": [{"document_id": "d1", "chunk_id": 1, "quote": "平板便携式"}],
                   "evidence_status": "supported"}],
    }

    item = assess_products([product], requirement, [], weights)[0]

    assert item["scoring_status"] == "complete"
    assert item["service_score"] == 0
    assert "service" not in item["review_reason"]
