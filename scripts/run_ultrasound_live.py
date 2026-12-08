"""Run the three agents against the supplied portable-ultrasound case using Bailian.

The run writes a self-contained bundle under data/live_runs. It never prints the API key.
"""
from __future__ import annotations

import json
import logging
import os
import sys
import time
from datetime import datetime
from pathlib import Path

from fastapi.testclient import TestClient
from pypdf import PdfReader, PdfWriter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import Settings
from app.main import create_app


ROUTES = {
    "market_research": "/api/v1/tasks/market-research",
    "tender_generation": "/api/v1/tasks/tender-generation",
    "compliance_review": "/api/v1/tasks/compliance-review",
}


def write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def submit(client: TestClient, name: str, payload: dict, run_dir: Path) -> dict:
    response = client.post(ROUTES[name], json=payload)
    response.raise_for_status()
    task_id = response.json()["id"]
    print(f"{name}: submitted {task_id}", flush=True)
    deadline = time.monotonic() + 1800
    last_status = None
    while time.monotonic() < deadline:
        task_response = client.get(f"/api/v1/tasks/{task_id}")
        task_response.raise_for_status()
        task = task_response.json()
        if task["status"] != last_status:
            print(f"{name}: {task['status']}", flush=True)
            last_status = task["status"]
        if task["status"] in {"completed", "needs_review", "failed"}:
            folder = run_dir / name
            folder.mkdir(parents=True, exist_ok=True)
            write_json(folder / "task.json", task)
            if task["status"] == "failed":
                return {"task": task, "result": {}, "artifacts": []}
            bundle_response = client.get(f"/api/v1/tasks/{task_id}/result")
            bundle_response.raise_for_status()
            bundle = bundle_response.json()
            write_json(folder / "result.json", bundle["result"])
            write_json(folder / "artifact_manifest.json", bundle["artifacts"])
            for artifact in bundle["artifacts"]:
                file_response = client.get(artifact["download_url"])
                file_response.raise_for_status()
                (folder / f"report.{artifact['kind']}").write_bytes(file_response.content)
            print(f"{name}: saved {len(bundle['artifacts'])} artifacts", flush=True)
            return bundle
        time.sleep(2)
    raise TimeoutError(f"{name} timed out: {task_id}")


def summarize(bundle: dict) -> dict:
    task = bundle["task"]
    result = bundle["result"]
    summary = {"task_id": task["id"], "status": task["status"], "error": task.get("error"),
               "artifacts": [item["kind"] for item in bundle["artifacts"]],
               "review_item_count": len(result.get("review_items", []))}
    if task["task_type"] == "market_research":
        summary.update({"candidate_count": len(result.get("candidate_products", [])),
                        "ranked_count": len(result.get("products", [])),
                        "top_three_count": len(result.get("top_three", [])),
                        "transaction_count": len(result.get("historical_transactions", [])),
                        "web_research": result.get("web_research", {}),
                        "candidate_statuses": [
                            {"vendor": p.get("vendor_name"), "model": p.get("product_name"),
                             "verification": p.get("verification_status"),
                             "scoring": p.get("scoring_status"), "reason": p.get("review_reason")}
                            for p in result.get("candidate_products", [])]})
    elif task["task_type"] == "tender_generation":
        comparison = result.get("comparison", {})
        summary.update({"candidate_count": len(result.get("candidate_products", [])),
                        "vendor_coverage_count": result.get("vendor_coverage_count"),
                        "parameter_rows": len(comparison.get("rows", [])),
                        "scoring_complete": comparison.get("scoring_complete"),
                        "high_risks": sum(f.get("severity") == "high" for f in result.get("risk_findings", []))})
    else:
        summary.update({"finding_count": len(result.get("findings", [])),
                        "risk_counts": result.get("risk_counts"),
                        "semantic_review_mode": result.get("semantic_review_mode")})
    return summary


def main() -> None:
    compact_run = "--compact" in sys.argv
    # The desktop shell may point at an intentionally unavailable loopback proxy.
    for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        os.environ.pop(key, None)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    source = Settings()
    if not source.llm_api_key or not source.llm_base_url:
        raise RuntimeError("LLM_API_KEY and LLM_BASE_URL must be configured")
    if source.llm_mode != "openai_compatible" or source.web_search_provider != "bailian":
        raise RuntimeError("The live run requires openai_compatible mode and Bailian search")
    root = Path("案例1：便携式彩超(1)") / "案例1：便携式彩超"
    if not root.exists():
        raise FileNotFoundError(root)
    run_dir = Path("data/live_runs") / (("ultrasound_compact_" if compact_run else "ultrasound_")
                                        + datetime.now().strftime("%Y%m%d_%H%M%S"))
    run_dir.mkdir(parents=True)
    settings = source.model_copy(update={
        "llm_model": "qwen3.7-flash", "market_research_model": "qwen3.7-flash",
        "tender_generation_model": "qwen3.7-flash", "compliance_review_model": "qwen3.7-flash",
        "database_url": f"sqlite:///{(run_dir / 'live.db').as_posix()}",
        "upload_dir": run_dir / "uploads", "artifact_dir": run_dir / "artifacts",
        "web_search_enabled": True, "web_search_provider": "bailian",
        "web_search_timeout_seconds": 45, "llm_timeout_seconds": 120, "llm_max_retries": 1,
    })
    report = {"model": "qwen3.7-flash", "mode": "openai_compatible", "search_provider": "bailian",
              "run_dir": str(run_dir.resolve()), "started_at": datetime.now().isoformat(),
              "inputs": [], "tasks": {}, "manual_doc_check": None, "compact_run": compact_run}
    write_json(run_dir / "run_summary.json", report)
    with TestClient(create_app(settings)) as client:
        if compact_run:
            manual = root / "Agent2，输入内容1" / "华声 康乃馨 说明书.pdf"
            page_numbers = [1, 11, 23, 24, 27, 30, 36, 45, 46, 185]
            excerpt = run_dir / "华声 康乃馨 说明书-选页摘录.pdf"
            reader, writer = PdfReader(manual), PdfWriter()
            for page_number in page_numbers:
                writer.add_page(reader.pages[page_number - 1])
            with excerpt.open("wb") as handle:
                writer.write(handle)
            report["excerpt_mapping"] = {"source_file": manual.name, "original_page_numbers": page_numbers,
                                         "excerpt_file": excerpt.name}
            files = [excerpt] + [root / "Agent2，输入内容1" / name for name in (
                "华声 康乃馨 产品规格书.pdf", "西门子 Maple S 技术规格书.pdf",
                "迈瑞 TE9 参数.pdf", "迈瑞 TE9 技术白皮书.pdf")]
        else:
            files = sorted((root / "Agent2，输入内容1").glob("*.pdf"))
        files += [root / "Agent2，输入内容1" / "模板-参数对比表（院内）.xlsx",
                  root / "Agent2，输入内容2" / "模板-采购需求（院内模板）.docx"]
        ids = {}
        for path in files:
            with path.open("rb") as handle:
                response = client.post("/api/v1/documents", files={"file": (path.name, handle)})
            entry = {"filename": path.name, "size_bytes": path.stat().st_size,
                     "http_status": response.status_code}
            if response.status_code == 201:
                entry.update({"document_id": response.json()["id"], "parse_status": response.json()["status"]})
                ids[path.name] = response.json()["id"]
            else:
                entry["error"] = response.json().get("detail", "upload failed")
            report["inputs"].append(entry)
            write_json(run_dir / "run_summary.json", report)
            print(f"upload {path.name}: {entry.get('parse_status', entry.get('error'))}", flush=True)

        requirement = {"title": "便携式彩色多普勒超声诊断系统（重症/床旁）",
                       "budget_max": 49.8, "budget_unit": "ten_thousand_CNY",
                       "comparison_models": ["迈瑞 TE9", "华声 Carnation", "西门子 ACUSON Maple S"],
                       "search_filters": {"regions": ["江苏", "浙江", "上海"],
                                          "hospital_level": "三级医院"}}
        market = None
        if compact_run:
            report["tasks"]["market_research"] = {"status": "reused_from_full_run",
                                                   "note": "完整原件运行已实际执行市场调研；本次只补跑独立招标生成及合规检测"}
        else:
            try:
                market = submit(client, "market_research", {"requirement": requirement}, run_dir)
                report["tasks"]["market_research"] = summarize(market)
            except Exception as exc:
                report["tasks"]["market_research"] = {"status": "exception", "error_type": type(exc).__name__,
                                                       "error": str(exc)[:500]}
        write_json(run_dir / "run_summary.json", report)

        try:
            tender_inputs = [name for name in ids if name.lower().endswith(".pdf")]
            payload = {"mode": "both", "requirement": requirement,
                       "document_ids": [ids[name] for name in tender_inputs],
                       "comparison_template_id": ids["模板-参数对比表（院内）.xlsx"],
                       "procurement_template_id": ids["模板-采购需求（院内模板）.docx"]}
            if market and market["task"]["status"] != "failed":
                payload["market_research_task_id"] = market["task"]["id"]
            tender = submit(client, "tender_generation", payload, run_dir)
            report["tasks"]["tender_generation"] = summarize(tender)
        except Exception as exc:
            tender = None
            report["tasks"]["tender_generation"] = {"status": "exception", "error_type": type(exc).__name__,
                                                     "error": str(exc)[:500]}
        write_json(run_dir / "run_summary.json", report)

        if tender and tender["task"]["status"] != "failed":
            try:
                reviewed = submit(client, "compliance_review",
                                  {"generation_task_id": tender["task"]["id"]}, run_dir)
                report["tasks"]["compliance_review"] = summarize(reviewed)
            except Exception as exc:
                report["tasks"]["compliance_review"] = {"status": "exception", "error_type": type(exc).__name__,
                                                        "error": str(exc)[:500]}
        write_json(run_dir / "run_summary.json", report)

        old_doc = root / "Agent3，输入内容1" / "WXJDFYCG2026-047采购文件.doc"
        if old_doc.exists():
            with old_doc.open("rb") as handle:
                response = client.post("/api/v1/documents", files={"file": (old_doc.name, handle)})
            report["manual_doc_check"] = {"filename": old_doc.name, "http_status": response.status_code,
                                          "detail": response.json().get("detail") if response.status_code != 201 else None}
        report["finished_at"] = datetime.now().isoformat()
        write_json(run_dir / "run_summary.json", report)
    print(f"run summary: {(run_dir / 'run_summary.json').resolve()}", flush=True)


if __name__ == "__main__":
    main()
