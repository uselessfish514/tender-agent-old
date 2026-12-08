from __future__ import annotations

from copy import deepcopy
from io import BytesIO
from pathlib import Path

from docx import Document
from openpyxl import Workbook, load_workbook
from PIL import Image
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas
from sqlalchemy import create_engine, inspect

from app.agents.market_researcher import MarketResearcher
from app.services.comparison import build_comparison
from app.services.evidence import compare, evaluate
from tests.test_api_workflows import make_docx, market_payload
from tests.test_feature_cases import submit


def technical_criteria():
    return [{"name": "容量", "operator": ">=", "target": 100, "unit": "L",
             "required": False, "max_score": 40}]


def test_manual_checks_and_scores_cannot_bypass_missing_evidence(client):
    payload = market_payload()
    for p in payload["candidate_products"]:
        p.update(meets_required=True, performance_score=100, service_score=100)
    task, bundle = submit(client, "/api/v1/tasks/market-research", payload)
    assert task["status"] == "needs_review"
    assert bundle["result"]["products"] == []
    assert len(bundle["result"]["candidate_products"]) == 3
    assert all(p["verification_status"] == "unknown" for p in bundle["result"]["candidate_products"])


def test_review_supplements_warranty_and_keeps_original_result(client):
    payload = market_payload(client=client)
    original_products = deepcopy(payload["candidate_products"])
    for p in payload["candidate_products"]:
        p["facts"] = [f for f in p["facts"] if f["category"] != "service"]
    task, initial = submit(client, "/api/v1/tasks/market-research", payload)
    assert not initial["result"]["products"]
    review_items = client.get(f"/api/v1/tasks/{task['id']}/reviews").json()["items"]
    review_response = client.post(f"/api/v1/tasks/{task['id']}/reviews", json={
        "reviewer": "测试采购员", "reason": "按产品资料确认质保",
        "candidate_products": original_products,
        "decisions": [{"review_item_id": review_items[0]["id"], "decision": "accepted",
                       "reason": "已补充原文出处"}],
    })
    assert review_response.status_code == 202, review_response.text
    from tests.conftest import wait_for_task
    revised = wait_for_task(client, review_response.json()["id"])
    assert revised["status"] == "completed"
    result = client.get(f"/api/v1/tasks/{revised['id']}/result").json()["result"]
    assert len(result["products"]) == 3
    assert result["historical_transactions"] == []
    assert result["parent_task_id"] == task["id"]
    assert result["review"]["reviewer"] == "测试采购员"
    assert client.get(f"/api/v1/tasks/{task['id']}/result").json() == initial
    history = client.get(f"/api/v1/tasks/{task['id']}/reviews").json()["history"]
    assert history[0]["revision_task_id"] == revised["id"]


def test_approving_a_warning_does_not_bypass_evidence_or_cross_task_ids(client):
    task, _ = submit(client, "/api/v1/tasks/market-research", market_payload())
    items = client.get(f"/api/v1/tasks/{task['id']}/reviews").json()["items"]
    response = client.post(f"/api/v1/tasks/{task['id']}/reviews", json={
        "reviewer": "tester", "reason": "approve", "decisions": [
            {"review_item_id": items[0]["id"], "decision": "accepted", "reason": "test"}],
    })
    assert response.status_code == 202
    from tests.conftest import wait_for_task
    revision = wait_for_task(client, response.json()["id"])
    assert revision["status"] == "needs_review"
    other, _ = submit(client, "/api/v1/tasks/market-research", market_payload(count=0))
    bad = client.post(f"/api/v1/tasks/{other['id']}/reviews", json={
        "reviewer": "tester", "reason": "test", "decisions": [
            {"review_item_id": items[0]["id"], "decision": "accepted", "reason": "test"}],
    })
    assert bad.status_code == 422


def test_fabricated_quote_or_page_number_cannot_enter_ranking(client):
    payload = market_payload(client=client)
    for p in payload["candidate_products"]:
        for f in p["facts"]:
            f["evidence"][0]["quote"] = "不存在于来源的内容"
    _, bundle = submit(client, "/api/v1/tasks/market-research", payload)
    assert bundle["result"]["products"] == []
    payload = market_payload(client=client)
    for p in payload["candidate_products"]:
        for f in p["facts"]:
            f["evidence"][0]["page_number"] = 999
    _, bundle = submit(client, "/api/v1/tasks/market-research", payload)
    assert bundle["result"]["products"] == []


def test_independent_tender_matrix_scoring_and_four_downloads(client):
    market = market_payload(client=client)
    task, bundle = submit(client, "/api/v1/tasks/tender-generation", {
        "mode": "comparison", "requirement": market["requirement"],
        "candidate_products": market["candidate_products"],
        "technical_criteria": technical_criteria(),
    })
    assert task["status"] == "completed"
    result = bundle["result"]
    assert result["vendor_coverage_count"] == 3
    assert [p["technical_score"] for p in result["comparison"]["totals"]] == [40, 40, 40]
    assert "weights" not in result["evaluation_method"]
    artifacts = {a["kind"]: a for a in bundle["artifacts"]}
    assert set(artifacts) == {"json", "docx", "pdf", "xlsx"}
    workbook = load_workbook(BytesIO(client.get(artifacts["xlsx"]["download_url"]).content))
    assert workbook["参数对比"]["E1"].value == "厂商1 产品1"
    docx = Document(BytesIO(client.get(artifacts["docx"]["download_url"]).content))
    assert len(docx.tables) == 2


def test_numeric_units_and_intersection_of_vendors():
    assert compare(3, ">=", 24, "年", "月")
    assert compare(21.5, ">=", 20, "英寸", "英寸")
    assert compare([1, 6], "range_contains", [2, 5.5], "MHz", "MHz")
    assert compare(3, ">=", 2, "h", "GHz") is None
    products = [{"vendor_name": name, "product_name": name, "identity_supported": True, "facts": [
        {"name": "A", "value": i != 0, "evidence": [{"quote": "A"}]},
        {"name": "B", "value": i != 1, "evidence": [{"quote": "B"}]},
    ]} for i, name in enumerate("ABCD")]
    matrix = build_comparison(products, {"functions": ["A", "B"]}, [], [], 40)
    assert all(sum(r["status"] == "met" for r in row["responses"]) == 3 for row in matrix["rows"])
    assert matrix["coverage"]["vendor_count"] == 2
    for p in products:
        p["vendor_name"] = "same"
    assert build_comparison(products, {"functions": ["A"]}, [], [], 40)["coverage"]["vendor_count"] == 1


def test_xlsx_sources_template_cleanup_and_old_doc_conversion_message(client):
    stream = BytesIO()
    workbook = Workbook()
    workbook.active["B1"] = "招标参数"
    workbook.active["B3"] = "旧药房专用参数"
    workbook.active["G21"] = 38
    workbook.save(stream)
    uploaded = client.post("/api/v1/documents", files={"file": ("template.xlsx", stream.getvalue())})
    assert uploaded.status_code == 201, uploaded.text
    template_id = uploaded.json()["id"]
    chunks = client.get(f"/api/v1/documents/{template_id}/chunks").json()
    assert any("B3=" in item["content"] and "Sheet!3:3" == item["section"] for item in chunks["items"])
    market = market_payload(client=client)
    _, bundle = submit(client, "/api/v1/tasks/tender-generation", {
        "mode": "comparison", "requirement": market["requirement"],
        "candidate_products": market["candidate_products"], "comparison_template_id": template_id,
        "technical_criteria": technical_criteria(),
    })
    artifact = next(a for a in bundle["artifacts"] if a["kind"] == "xlsx")
    output = load_workbook(BytesIO(client.get(artifact["download_url"]).content))
    assert "旧药房专用参数" not in str(list(output.active.values))
    doc = client.post("/api/v1/documents", files={"file": ("old.doc", b"old format")})
    assert doc.status_code == 422 and "DOCX" in doc.json()["detail"]


def test_scan_status_and_reparse_preserve_old_citations(client, monkeypatch):
    stream = BytesIO()
    pdf = canvas.Canvas(stream)
    pdf.drawImage(ImageReader(Image.new("RGB", (50, 50), "white")), 10, 10)
    pdf.save()
    uploaded = client.post("/api/v1/documents", files={"file": ("scan.pdf", stream.getvalue())})
    assert uploaded.status_code == 201
    original_id = uploaded.json()["id"]
    assert uploaded.json()["status"] == "needs_ocr"
    original_chunks = client.get(f"/api/v1/documents/{original_id}/chunks").json()
    client.app.state.settings.ocr_enabled = True
    monkeypatch.setattr("app.services.documents.ocr_page", lambda *args: "OCR source text 100L")
    response = client.post(f"/api/v1/documents/{original_id}/reparse")
    assert response.status_code == 201
    assert response.json()["status"] == "parsed"
    assert response.json()["id"] != original_id
    assert client.get(f"/api/v1/documents/{original_id}/chunks").json() == original_chunks


def test_manual_vendor_count_not_treated_as_verified_coverage(client):
    doc = client.post("/api/v1/documents", files={"file": ("final.docx", make_docx("采购要求"))}).json()
    task, bundle = submit(client, "/api/v1/tasks/compliance-review", {
        "document_id": doc["id"], "vendor_coverage_count": 30,
    })
    assert task["status"] == "needs_review"
    assert any(f["rule_id"] == "COVERAGE-EVIDENCE" for f in bundle["result"]["findings"])
    assert all(f["location"] and f["basis"] for f in bundle["result"]["findings"])


def test_search_conditions_and_budget_units(client):
    queries = MarketResearcher._queries({
        "title": "便携式彩超", "comparison_models": ["TE9", "Carnation"],
        "search_filters": {"origin": "domestic", "regions": ["上海", "江苏"],
                           "hospital_level": "三甲", "date_from": "2024-01-01"},
    })
    assert "TE9" in queries["products"] and "国产" in queries["products"]
    assert all(value in queries["transactions"] for value in ["上海", "江苏", "三甲", "2024-01-01"])
    _, bundle = submit(client, "/api/v1/tasks/market-research", {
        "requirement": {"title": "测试", "budget_max": 49.8, "budget_unit": "ten_thousand_CNY"},
    })
    assert bundle["result"]["requirement"]["budget_max"] == 498000
    assert client.post("/api/v1/tasks/market-research", json={
        "requirement": {"title": "测试", "search_filters": {"date_from": "2025-01-01", "date_to": "2024-01-01"}}
    }).status_code == 422


def test_migrations_include_review_audit_table(tmp_path):
    from alembic import command
    from alembic.config import Config
    config = Config(str(Path(__file__).parents[1] / "alembic.ini"))
    target = tmp_path / "migrated.db"
    config.attributes["database_url"] = f"sqlite:///{target.as_posix()}"
    command.upgrade(config, "head")
    engine = create_engine(f"sqlite:///{target.as_posix()}")
    assert "review_decisions" in inspect(engine).get_table_names()
    engine.dispose()


def test_tiered_scores_are_not_added_together():
    product = {"facts": [{"name": "续航", "value": 4, "unit": "h", "evidence": [{"quote": "4h"}]}]}
    criterion = {"name": "续航", "operator": ">=", "target": 2, "unit": "h", "max_score": 4,
                 "bands": [{"operator": ">=", "target": 2, "score": 2},
                           {"operator": ">=", "target": 3, "score": 3},
                           {"operator": ">=", "target": 4, "score": 4}]}
    assert evaluate(product, criterion)["score"] == 4
    product["facts"][0]["value"] = 3
    assert evaluate(product, criterion)["score"] == 3


def test_tender_review_supplies_project_terms_and_recalculates(client):
    market = market_payload(client=client)
    task, initial = submit(client, "/api/v1/tasks/tender-generation", {
        "requirement": market["requirement"], "candidate_products": market["candidate_products"],
        "technical_criteria": technical_criteria(),
    })
    assert task["status"] == "needs_review"
    response = client.post(f"/api/v1/tasks/{task['id']}/reviews", json={
        "reviewer": "采购负责人", "reason": "确认项目商务条件", "project_info": {
            "purchaser": "测试医院", "department": "测试科室", "ceiling_price": 500,
            "procurement_method": "测试采购方式", "warranty_months": 36, "delivery_days": 30,
            "eligibility_requirements": ["符合项目资质要求"],
            "business_scoring": [{"name": "服务方案", "max_score": 20, "standard": "按已确认服务细则评分"}],
            "contract_terms": ["按双方确认的合同条款执行"],
        },
    })
    assert response.status_code == 202, response.text
    from tests.conftest import wait_for_task
    revision = wait_for_task(client, response.json()["id"])
    assert revision["status"] == "completed"
    _, review = submit(client, "/api/v1/tasks/compliance-review", {"generation_task_id": revision["id"]})
    assert review["result"]["risk_counts"]["high"] == 0
    assert client.get(f"/api/v1/tasks/{task['id']}/result").json() == initial


def test_reference_case_templates_and_scanned_pdf(client):
    import pytest
    roots = list(Path(__file__).parents[1].glob("案例1*"))
    if not roots:
        pytest.skip("Local reference case is not distributed with the repository")
    root = next(roots[0].glob("案例1*"))
    template_ids = {}
    for key, name in [("comparison_template_id", "模板-参数对比表（院内）.xlsx"),
                      ("procurement_template_id", "模板-采购需求（院内模板）.docx")]:
        path = next(root.rglob(name))
        upload = client.post("/api/v1/documents", files={"file": (path.name, path.read_bytes())})
        assert upload.status_code == 201, upload.text
        template_ids[key] = upload.json()["id"]
    path = next(root.rglob("华声 康乃馨 产品规格书.pdf"))
    scan = client.post("/api/v1/documents", files={"file": (path.name, path.read_bytes())})
    assert scan.status_code == 201 and scan.json()["status"] == "needs_ocr"
    market = market_payload(client=client)
    _, bundle = submit(client, "/api/v1/tasks/tender-generation", {
        "requirement": market["requirement"], "candidate_products": market["candidate_products"],
        "technical_criteria": technical_criteria(), **template_ids,
    })
    artifact = next(a for a in bundle["artifacts"] if a["kind"] == "docx")
    document = Document(BytesIO(client.get(artifact["download_url"]).content))
    text = "\n".join(p.text for p in document.paragraphs)
    assert "自动补药" not in text
    assert "测试设备采购" in text
    assert len(document.tables) == 2


def test_local_documents_reach_real_model_extraction_without_search(tmp_path):
    import json
    from app.core.config import Settings
    from app.services.web_search import WebSearchService
    source = {"document_id": "uploaded", "chunk_id": 7, "section": "参数", "content": "厂商A 产品A 容量100L"}

    class FakeFactory:
        def create(self, agent_type):
            assert agent_type == "tender_generation"
            return self

        def bind(self, **kwargs):
            return self

        def invoke(self, prompt):
            assert "uploaded" in prompt and "容量100L" in prompt
            class Response:
                content = json.dumps({"products": [{
                    "product_name": "产品A", "vendor_name": "厂商A",
                    "facts": [{"name": "容量", "value": 100, "unit": "L",
                               "evidence": [{"document_id": "uploaded", "chunk_id": 7, "quote": source["content"]}]}],
                }]})
            return Response()

    settings = Settings(_env_file=None, llm_mode="openai_compatible", web_search_enabled=False)
    result = MarketResearcher(settings, FakeFactory(), WebSearchService(settings)).research(
        {"title": "独立采购"}, [source], "tender_generation", search_web=False,
    )
    assert len(result["products"]) == 1
    assert result["search_queries"] == []
    assert result["products"][0]["facts"][0]["evidence"][0]["chunk_id"] == 7


def test_comparison_handoff_and_review_preserve_confirmed_terms(client):
    market = market_payload(client=client)
    criteria = technical_criteria()
    criteria[0]["max_score"] = 50
    task, _ = submit(client, "/api/v1/tasks/tender-generation", {
        "mode": "comparison", "requirement": market["requirement"],
        "candidate_products": market["candidate_products"], "technical_criteria": criteria,
        "evaluation_method": {"price_points": 30, "technical_points": 50, "business_points": 20},
        "project_info": {"purchaser": "已确认采购人", "department": "已确认科室"},
    })
    generated, bundle = submit(client, "/api/v1/tasks/tender-generation", {
        "comparison_task_id": task["id"], "mode": "document",
    })
    assert bundle["result"]["evaluation_method"]["technical_points"] == 50
    assert bundle["result"]["project_info"]["purchaser"] == "已确认采购人"
    response = client.post(f"/api/v1/tasks/{generated['id']}/reviews", json={
        "reviewer": "测试复核人", "reason": "补充交货期", "project_info": {"delivery_days": 30},
    })
    from tests.conftest import wait_for_task
    revision = wait_for_task(client, response.json()["id"])
    revised = client.get(f"/api/v1/tasks/{revision['id']}/result").json()["result"]
    assert revised["project_info"]["purchaser"] == "已确认采购人"
    assert revised["project_info"]["delivery_days"] == 30
    assert revised["evaluation_method"]["technical_points"] == 50


def test_template_cannot_be_cited_as_product_evidence(client):
    market = market_payload(client=client)
    template_id = market["candidate_products"][0]["facts"][0]["evidence"][0]["document_id"]
    response = client.post("/api/v1/tasks/tender-generation", json={
        "requirement": market["requirement"], "candidate_products": market["candidate_products"],
        "procurement_template_id": template_id,
    })
    assert response.status_code == 422
    assert "模板不能" in response.json()["detail"]


def test_unknown_optional_scoring_response_stays_pending_review(client):
    market = market_payload(client=client)
    task, bundle = submit(client, "/api/v1/tasks/tender-generation", {
        "mode": "comparison", "requirement": market["requirement"],
        "candidate_products": market["candidate_products"],
        "technical_criteria": [{"name": "尚未取证的参数", "operator": ">=", "target": 5,
                                "required": False, "max_score": 40}],
    })
    assert bundle["result"]["vendor_coverage_count"] == 3
    assert task["status"] == "needs_review"
    assert any(i["category"] == "评分证据" for i in bundle["result"]["review_items"])


def test_invalid_real_model_scoring_rules_preserve_reviewable_draft(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from app.core.config import Settings
    from app.main import create_app

    def invalid_criteria(*args, **kwargs):
        raise ValueError("unsupported model-generated score operator")

    monkeypatch.setattr("app.agents.workflows.ModelService.structured", invalid_criteria)
    settings = Settings(_env_file=None,
                        database_url=f"sqlite:///{(tmp_path / 'real_mode.db').as_posix()}",
                        upload_dir=tmp_path / "uploads", artifact_dir=tmp_path / "artifacts",
                        llm_mode="openai_compatible", llm_model="fake", llm_api_key="dummy",
                        web_search_enabled=False)
    with TestClient(create_app(settings)) as live_client:
        market = market_payload(client=live_client)
        task, bundle = submit(live_client, "/api/v1/tasks/tender-generation", {
            "requirement": market["requirement"], "candidate_products": market["candidate_products"],
        })
        assert task["status"] == "needs_review"
        assert bundle["result"]["sections"]
        assert any("结构校验" in item["message"] for item in bundle["result"]["review_items"])
        assert {a["kind"] for a in bundle["artifacts"]} == {"json", "docx", "pdf", "xlsx"}
