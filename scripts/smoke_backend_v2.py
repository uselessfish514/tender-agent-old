"""Run a real local HTTP smoke test with isolated mock data, without API charges."""
from __future__ import annotations

import json
import os
from io import BytesIO
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time

from docx import Document
import httpx
from openpyxl import load_workbook
from pypdf import PdfReader


def main():
    root = Path(__file__).resolve().parents[1]
    runs = root / "data" / "test_runs"
    runs.mkdir(parents=True, exist_ok=True)
    output = Path(tempfile.mkdtemp(prefix="http_smoke_v2_", dir=runs))
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    environment = {**os.environ, "LLM_MODE": "mock", "LLM_API_KEY": "",
                   "WEB_SEARCH_ENABLED": "false", "OCR_ENABLED": "false",
                   "DATABASE_URL": f"sqlite:///{(output / 'smoke.db').as_posix()}",
                   "UPLOAD_DIR": str(output / "uploads"), "ARTIFACT_DIR": str(output / "artifacts")}
    with (output / "server.log").open("w", encoding="utf-8") as log:
        process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port)],
            cwd=root, env=environment, stdout=log, stderr=log,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        try:
            with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False, timeout=30) as client:
                deadline = time.monotonic() + 30
                while True:
                    try:
                        health = client.get("/api/v1/health")
                        health.raise_for_status()
                        break
                    except httpx.HTTPError:
                        if process.poll() is not None or time.monotonic() > deadline:
                            raise RuntimeError(f"Server did not start; see {output / 'server.log'}")
                        time.sleep(0.2)
                assert health.json()["llm_mode"] == "mock"
                assert "/api/v1/tasks/{task_id}/reviews" in client.get("/openapi.json").json()["paths"]

                def request_task(endpoint, data):
                    response = client.post(endpoint, json=data)
                    assert response.status_code == 202, response.text
                    task_id = response.json()["id"]
                    end = time.monotonic() + 30
                    while time.monotonic() < end:
                        task = client.get(f"/api/v1/tasks/{task_id}").json()
                        if task["status"] not in {"pending", "running"}:
                            assert task["status"] != "failed", task
                            return client.get(f"/api/v1/tasks/{task_id}/result").json()
                        time.sleep(0.1)
                    raise AssertionError(f"Task timed out: {task_id}")

                products = []
                for index in range(1, 4):
                    text = f"仅用于软件测试：模拟厂商{index} 模拟产品{index} 容量100L 保修3年 价格{100 + index * 10}元"
                    document = Document()
                    document.add_paragraph(text)
                    stream = BytesIO()
                    document.save(stream)
                    response = client.post("/api/v1/documents", files={"file": (f"模拟证据{index}.docx", stream.getvalue())})
                    assert response.status_code == 201, response.text
                    doc_id = response.json()["id"]
                    chunk = client.get(f"/api/v1/documents/{doc_id}/chunks").json()["items"][0]
                    facts = [{"name": name, "value": value, "unit": unit, "category": category,
                              "evidence": [{"document_id": doc_id, "chunk_id": chunk["chunk_id"], "quote": text}]}
                             for name, value, unit, category in [
                                 ("容量", 100, "L", "technical"), ("保修", 3, "年", "service"),
                                 ("价格", 100 + index * 10, "CNY", "price")]]
                    products.append({"vendor_name": f"模拟厂商{index}", "product_name": f"模拟产品{index}", "facts": facts})
                requirement = {"title": "合成测试采购项目", "budget_max": 500,
                               "indicators": [{"name": "容量", "operator": ">=", "target": 100, "unit": "L"}]}
                market = {"requirement": requirement,
                          "scoring_criteria": [
                              {"name": "容量", "operator": ">=", "target": 100, "unit": "L", "max_score": 40},
                              {"name": "保修", "operator": ">=", "target": 3, "unit": "年", "category": "service", "max_score": 20}],
                          "candidate_products": [{**p, "facts": [f for f in p["facts"] if f["category"] != "service"]} for p in products]}
                initial = request_task("/api/v1/tasks/market-research", market)
                assert initial["task"]["status"] == "needs_review"
                revision = request_task(f"/api/v1/tasks/{initial['task']['id']}/reviews", {
                    "reviewer": "自动化测试", "reason": "补充模拟质保证据", "candidate_products": products,
                })
                assert revision["task"]["status"] == "completed"
                assert len(revision["result"]["products"]) == 3
                assert client.get(f"/api/v1/tasks/{initial['task']['id']}/result").json() == initial
                generated = request_task("/api/v1/tasks/tender-generation", {
                    "market_research_task_id": revision["task"]["id"],
                    "technical_criteria": [{"name": "容量", "operator": ">=", "target": 100,
                                            "unit": "L", "required": False, "max_score": 40}],
                    "project_info": {"purchaser": "模拟采购单位", "department": "模拟科室", "ceiling_price": 500,
                                     "procurement_method": "测试采购方式", "warranty_months": 36, "delivery_days": 30,
                                     "eligibility_requirements": ["按已确认资质条件执行"],
                                     "business_scoring": [{"name": "服务方案", "max_score": 20, "standard": "按已确认细则评审"}],
                                     "contract_terms": ["按已确认合同条款执行"]},
                })
                assert generated["task"]["status"] == "completed"
                assert generated["result"]["vendor_coverage_count"] == 3
                reviewed = request_task("/api/v1/tasks/compliance-review", {"generation_task_id": generated["task"]["id"]})
                assert reviewed["result"]["semantic_review_mode"] == "rules_only"
                summary = {"mode": "mock", "transport": "Uvicorn + HTTP", "output_dir": str(output), "tasks": []}
                for bundle in (revision, generated, reviewed):
                    folder = output / "downloads" / bundle["task"]["task_type"]
                    folder.mkdir(parents=True)
                    for artifact in bundle["artifacts"]:
                        response = client.get(artifact["download_url"])
                        assert response.status_code == 200
                        content = response.content
                        kind = artifact["kind"]
                        (folder / f"report.{kind}").write_bytes(content)
                        if kind == "json":
                            assert json.loads(content) == bundle["result"]
                        elif kind == "docx":
                            assert Document(BytesIO(content)).paragraphs
                        elif kind == "pdf":
                            assert PdfReader(BytesIO(content)).pages
                        else:
                            assert load_workbook(BytesIO(content)).sheetnames
                    summary["tasks"].append({**bundle["task"], "artifact_kinds": [a["kind"] for a in bundle["artifacts"]]})
                (output / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
                print(json.dumps(summary, ensure_ascii=False, indent=2))
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)


if __name__ == "__main__":
    main()
