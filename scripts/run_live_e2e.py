from __future__ import annotations

import json
import logging
import time
from datetime import datetime
from pathlib import Path

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


def submit_and_wait(client: TestClient, route: str, payload: dict, timeout: int = 900) -> dict:
    response = client.post(route, json=payload)
    response.raise_for_status()
    task_id = response.json()["id"]
    print(f"submitted {route}: {task_id}", flush=True)
    deadline = time.monotonic() + timeout
    previous_status = None
    while time.monotonic() < deadline:
        task_response = client.get(f"/api/v1/tasks/{task_id}")
        task_response.raise_for_status()
        task = task_response.json()
        if task["status"] != previous_status:
            print(f"{task_id}: {task['status']}", flush=True)
            previous_status = task["status"]
        if task["status"] == "failed":
            raise RuntimeError(f"{route} failed: {task['error']}")
        if task["status"] in {"completed", "needs_review"}:
            result_response = client.get(f"/api/v1/tasks/{task_id}/result")
            result_response.raise_for_status()
            return result_response.json()
        time.sleep(2)
    raise TimeoutError(f"{route} did not finish in {timeout} seconds: {task_id}")


def main() -> None:
    logging.getLogger("httpx").setLevel(logging.WARNING)
    source_settings = Settings()
    if source_settings.llm_mode != "openai_compatible":
        raise RuntimeError("LLM_MODE must be openai_compatible for this live run")
    if source_settings.web_search_provider != "bailian":
        raise RuntimeError("WEB_SEARCH_PROVIDER must be bailian for this live run")
    if not source_settings.llm_api_key:
        raise RuntimeError("LLM_API_KEY is missing")

    run_dir = Path("data/live_runs") / datetime.now().strftime("%Y%m%d_%H%M%S")
    settings = source_settings.model_copy(
        update={
            "database_url": f"sqlite:///{(run_dir / 'live.db').as_posix()}",
            "upload_dir": run_dir / "uploads",
            "artifact_dir": run_dir / "artifacts",
            "web_search_timeout_seconds": 45,
            "llm_timeout_seconds": 120,
        }
    )
    market_payload = {
        "requirement": {
            "title": "A4 黑白激光多功能一体机采购",
            "functions": ["打印", "复印", "扫描", "自动双面打印"],
            "indicators": [
                {"name": "黑白打印速度", "operator": ">=", "target": 30, "unit": "页/分钟"},
                {"name": "纸张幅面", "operator": "contains", "target": "A4"},
            ],
            "budget_max": 5000,
            "service_requirements": ["至少一年质保"],
        },
        "weights": {"price": 0.4, "performance": 0.4, "service": 0.2},
        "candidate_products": [],
    }
    report = {
        "run_dir": str(run_dir.resolve()),
        "model": settings.model_for("market_research"),
        "search_provider": settings.web_search_provider,
        "requirement": market_payload["requirement"],
        "tasks": {},
    }
    try:
        with TestClient(create_app(settings)) as client:
            market = submit_and_wait(client, "/api/v1/tasks/market-research", market_payload)
            report["tasks"]["market_research"] = market
            tender = submit_and_wait(
                client,
                "/api/v1/tasks/tender-generation",
                {"market_research_task_id": market["task"]["id"]},
            )
            report["tasks"]["tender_generation"] = tender
            review = submit_and_wait(
                client,
                "/api/v1/tasks/compliance-review",
                {"generation_task_id": tender["task"]["id"]},
            )
            report["tasks"]["compliance_review"] = review
    finally:
        run_dir.mkdir(parents=True, exist_ok=True)
        (run_dir / "run_summary.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"run summary: {(run_dir / 'run_summary.json').resolve()}", flush=True)

    for name, task in report["tasks"].items():
        result = task["result"]
        print(
            f"{name}: status={task['task']['status']} "
            f"products={len(result.get('products', []))} "
            f"sources={len(result.get('evidence', []))} "
            f"artifacts={len(task['artifacts'])}",
            flush=True,
        )


if __name__ == "__main__":
    main()
