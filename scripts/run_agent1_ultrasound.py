"""One real, bounded Agent1 test for the supplied portable-ultrasound case."""
from __future__ import annotations

import json
import logging
import os
import sys
import time
import argparse
from datetime import datetime
from pathlib import Path

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402


def save(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", choices=("open_domestic", "named_comparison", "reference_four"),
                        default="open_domestic")
    chosen_case = parser.parse_args().case
    for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        os.environ.pop(key, None)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    source = Settings()
    if source.llm_mode != "openai_compatible" or source.model_for("market_research") != "qwen3.8-max":
        raise RuntimeError("Agent1 must use real qwen3.8-max")
    if not source.llm_api_key or source.web_search_provider != "bailian":
        raise RuntimeError("Bailian API key/search configuration is missing")
    folder = Path("data/live_runs") / ("agent1_qwen38_" + chosen_case + "_" +
                                      datetime.now().strftime("%Y%m%d_%H%M%S"))
    folder.mkdir(parents=True)
    settings = source.model_copy(update={
        "database_url": f"sqlite:///{(folder / 'agent1.db').as_posix()}",
        "upload_dir": folder / "uploads", "artifact_dir": folder / "artifacts",
        "web_search_enabled": True, "web_search_max_results": 4,
        "web_search_timeout_seconds": 35, "llm_timeout_seconds": 150, "llm_max_retries": 0,
    })
    cases = {
        "open_domestic": {"title": "便携式彩超", "functions": ["便携式彩色多普勒超声", "平板式屏幕"],
                          "indicators": [{"name": "平板式屏幕", "operator": "=", "target": True,
                                          "required": True}],
                          "budget_max": 49.8, "budget_unit": "ten_thousand_CNY",
                          "service_requirements": ["至少一年质保"],
                          "search_filters": {"origin": "domestic"}},
        "named_comparison": {"title": "便携式彩超", "functions": ["便携式彩色多普勒超声"],
                             "service_requirements": ["至少一年质保"],
                             "comparison_models": ["迈瑞 TE9", "华声 Carnation", "西门子 ACUSON Maple S"],
                             "search_filters": {"regions": ["江苏", "浙江", "上海"],
                                                "hospital_level": "三级医院"}},
        "reference_four": {"title": "便携式彩超", "sequence_number": 6,
                           "department": "重症医学科(南)", "country": "国产", "unit": "台",
                           "quantity": 1, "unit_price_ten_thousand": 49.8,
                           "total_amount_ten_thousand": 49.8,
                           "functions": ["便携式彩色多普勒超声"],
                           "service_requirements": ["至少一年质保"],
                           "comparison_models": ["迈瑞 TE9", "华声 Carnation",
                                                 "西门子 ACUSON Maple S", "GE Venue Fit PeriOP"],
                           "search_filters": {"regions": ["江苏", "浙江", "上海"]}},
    }
    payload = {"requirement": cases[chosen_case]}
    summary = {"case": chosen_case, "model": "qwen3.8-max", "search_provider": "bailian",
               "started_at": datetime.now().isoformat(), "input": payload["requirement"],
               "status": "starting"}
    save(folder / "summary.json", summary)
    try:
        with TestClient(create_app(settings)) as client:
            response = client.post("/api/v1/tasks/market-research", json=payload)
            response.raise_for_status()
            task_id = response.json()["id"]
            summary["task_id"] = task_id
            summary["status"] = "running"
            save(folder / "summary.json", summary)
            print(f"Agent1 submitted {task_id}", flush=True)
            deadline = time.monotonic() + 1800
            previous = None
            while time.monotonic() < deadline:
                task = client.get(f"/api/v1/tasks/{task_id}").json()
                if task["status"] != previous:
                    print(f"Agent1 status {task['status']}", flush=True)
                    previous = task["status"]
                if task["status"] in {"completed", "needs_review", "failed"}:
                    save(folder / "task.json", task)
                    summary["status"] = task["status"]
                    if task["status"] == "failed":
                        summary["error"] = task.get("error")
                        break
                    bundle = client.get(f"/api/v1/tasks/{task_id}/result").json()
                    result = bundle["result"]
                    save(folder / "result.json", result)
                    for artifact in bundle["artifacts"]:
                        download = client.get(artifact["download_url"])
                        download.raise_for_status()
                        (folder / f"report.{artifact['kind']}").write_bytes(download.content)
                    web = result.get("web_research", {})
                    summary.update({
                        "candidate_count": len(result["candidate_products"]),
                        "ranked_count": len(result["products"]),
                        "candidate_models": [{"vendor": c["vendor_name"], "model": c["product_name"],
                                              "verification": c["verification_status"],
                                              "reason": c["review_reason"]}
                                             for c in result["candidate_products"]],
                        "transactions": [{"model": t["product_name"], "amount_cny": t["transaction_price"],
                                          "basis": t["price_basis"], "source_url": t["source_url"]}
                                         for t in result["historical_transactions"]],
                        "search_calls": web.get("search_queries", []),
                        "page_fetch": web.get("page_fetch"),
                        "model_search_coverage": web.get("model_search_coverage"),
                        "search_errors": web.get("errors", []),
                        "review_items": result["review_items"],
                        "artifacts": [item["kind"] for item in bundle["artifacts"]],
                    })
                    break
                time.sleep(2)
            else:
                raise TimeoutError("Agent1 did not finish within 15 minutes")
    except Exception as exc:
        summary["status"] = "exception"
        summary["error_type"] = type(exc).__name__
        summary["error"] = str(exc)[:500]
        raise
    finally:
        summary["finished_at"] = datetime.now().isoformat()
        save(folder / "summary.json", summary)
        print(f"summary: {(folder / 'summary.json').resolve()}", flush=True)


if __name__ == "__main__":
    main()
