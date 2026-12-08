from __future__ import annotations

import json
from io import BytesIO

from docx import Document
from pypdf import PdfReader
from reportlab.pdfgen import canvas

from tests.conftest import wait_for_task
from tests.test_api_workflows import make_docx, market_payload


def submit(client, route: str, payload: dict) -> tuple[dict, dict]:
    response = client.post(route, json=payload)
    assert response.status_code == 202
    task = wait_for_task(client, response.json()["id"])
    result_response = client.get(f"/api/v1/tasks/{task['id']}/result")
    assert result_response.status_code == 200, result_response.text
    return task, result_response.json()


def test_health_and_document_formats(client):
    health = client.get("/api/v1/health")
    assert health.json()["status"] == "ok"

    docx = client.post(
        "/api/v1/documents",
        files={"file": ("spec.docx", make_docx("采购设备容量100L"))},
    )
    assert docx.status_code == 201
    assert docx.json()["status"] == "parsed"
    document_id = docx.json()["id"]
    assert client.get(f"/api/v1/documents/{document_id}").json()["filename"] == "spec.docx"

    stream = BytesIO()
    pdf = canvas.Canvas(stream)
    pdf.drawString(72, 750, "Tender specification 100L")
    pdf.save()
    uploaded_pdf = client.post(
        "/api/v1/documents", files={"file": ("spec.pdf", stream.getvalue())}
    )
    assert uploaded_pdf.status_code == 201
    assert uploaded_pdf.json()["status"] == "parsed"

    invalid = client.post("/api/v1/documents", files={"file": ("bad.txt", b"bad")})
    assert invalid.status_code == 422
    assert client.get("/api/v1/documents/not-found").status_code == 404
    print("documents: DOCX=parsed PDF=parsed TXT=422 missing=404")


def test_market_scoring_generation_review_and_download(client):
    market_task, market = submit(client, "/api/v1/tasks/market-research", market_payload(client=client))
    market_result = market["result"]
    assert market_task["status"] == "completed"
    assert [item["vendor_name"] for item in market_result["top_three"]] == [
        "厂商1", "厂商2", "厂商3"
    ]
    assert market_result["weights"]["price"] == 0.4
    assert market_result["web_research"]["mode"] in {"disabled", "deterministic_tools"}
    assert market_result["historical_transactions"] == []
    scores = [item["total_score"] for item in market_result["top_three"]]
    assert scores == sorted(scores, reverse=True)
    print(f"market: status=completed ranked_vendors=厂商1,厂商2,厂商3 scores={scores}")

    tender_task, tender = submit(
        client,
        "/api/v1/tasks/tender-generation",
        {"market_research_task_id": market_task["id"]},
    )
    tender_result = tender["result"]
    assert tender_task["status"] == "needs_review"
    assert tender_result["vendor_coverage_count"] == 3
    assert tender_result["common_parameters"]["容量"] == 100
    assert "评分办法" in tender_result["sections"]
    print(
        "tender: status=completed coverage=3 "
        f"common_parameters={tender_result['common_parameters']}"
    )

    review_task, review = submit(
        client,
        "/api/v1/tasks/compliance-review",
        {"generation_task_id": tender_task["id"]},
    )
    assert review_task["status"] == "needs_review"
    assert review["result"]["risk_counts"]["high"] >= 1
    print(f"generated_review: status=completed risks={review['result']['risk_counts']}")

    for name, response in (("market", market), ("tender", tender), ("review", review)):
        artifacts = {item["kind"]: item for item in response["artifacts"]}
        assert set(artifacts) == {"json", "docx", "pdf", "xlsx"}
        json_data = client.get(artifacts["json"]["download_url"])
        assert json_data.status_code == 200
        assert json.loads(json_data.content) == response["result"]
        docx_data = client.get(artifacts["docx"]["download_url"])
        assert docx_data.status_code == 200
        assert Document(BytesIO(docx_data.content)).paragraphs
        pdf_data = client.get(artifacts["pdf"]["download_url"])
        assert pdf_data.status_code == 200
        assert PdfReader(BytesIO(pdf_data.content)).pages
        print(f"{name}_artifacts: json/docx/pdf=downloadable")


def test_insufficient_market_and_manual_high_risks(client):
    market_task, market = submit(
        client, "/api/v1/tasks/market-research", market_payload(count=2, client=client)
    )
    assert market_task["status"] == "needs_review"
    assert len(market["result"]["top_three"]) == 2
    assert any(item["category"] == "厂商覆盖性" for item in market["result"]["review_items"])

    tender_task, tender = submit(
        client,
        "/api/v1/tasks/tender-generation",
        {"market_research_task_id": market_task["id"]},
    )
    assert tender_task["status"] == "needs_review"
    assert tender["result"]["vendor_coverage_count"] == 2
    print("two_vendor_tender: status=needs_review coverage=2")

    uploaded = client.post(
        "/api/v1/documents",
        files={
            "file": (
                "risky.docx",
                make_docx("本项目指定品牌，且仅限本地注册供应商，要求特定专利。"),
            )
        },
    )
    assert uploaded.status_code == 201
    review_task, review = submit(
        client,
        "/api/v1/tasks/compliance-review",
        {"document_id": uploaded.json()["id"], "vendor_coverage_count": 2},
    )
    assert review_task["status"] == "needs_review"
    findings = review["result"]["findings"]
    assert review["result"]["risk_counts"]["high"] >= 3
    assert {item["category"] for item in findings} >= {"歧视性条款", "技术参数", "厂商覆盖性"}
    assert all(item["location"] and item["suggestion"] for item in findings)
    print(
        "manual_review: status=needs_review "
        f"risks={review['result']['risk_counts']} "
        f"categories={[item['category'] for item in findings]}"
    )


def test_no_evidence_and_invalid_requests(client):
    payload = market_payload(count=0)
    market_task, market = submit(client, "/api/v1/tasks/market-research", payload)
    assert market_task["status"] == "needs_review"
    assert market["result"]["products"] == []
    assert market["result"]["historical_transactions"] == []
    print("empty_market: status=needs_review products=0 transactions=0")

    payload["weights"] = {"price": 0.5, "performance": 0.4, "service": 0.2}
    assert client.post("/api/v1/tasks/market-research", json=payload).status_code == 422
    assert client.post("/api/v1/tasks/compliance-review", json={}).status_code == 422
    assert client.get("/api/v1/tasks/not-found/result").status_code == 404
    assert client.get("/api/v1/artifacts/not-found/download").status_code == 404
    print("invalid_requests: bad_weights=422 missing_review_source=422 missing_ids=404")


def test_ineligible_product_is_visible_but_not_ranked(client):
    payload = market_payload(count=1)
    payload["candidate_products"][0]["meets_required"] = False
    task, response = submit(client, "/api/v1/tasks/market-research", payload)
    result = response["result"]

    assert task["status"] == "needs_review"
    assert result["products"] == []
    assert len(result["candidate_products"]) == 1
    assert len(result["excluded_products"]) == 1
    assert result["excluded_products"][0]["product_name"] == "产品1"
