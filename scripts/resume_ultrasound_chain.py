"""Link the completed live market task to a tractable case tender/review run."""
from __future__ import annotations

import json
import logging
import os
import sys
from datetime import datetime
from pathlib import Path

from fastapi.testclient import TestClient
from pypdf import PdfReader, PdfWriter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402
from scripts.run_ultrasound_live import submit, summarize, write_json  # noqa: E402


def main():
    for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        os.environ.pop(key, None)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    runs = [p for p in Path("data/live_runs").glob("ultrasound_*")
            if not p.name.startswith("ultrasound_compact_")]
    run_dir = sorted(runs)[-1]
    original = json.loads((run_dir / "run_summary.json").read_text(encoding="utf-8"))
    market = original["tasks"]["market_research"]
    if market["status"] not in {"completed", "needs_review"}:
        raise RuntimeError("source market task did not complete")
    ids = {entry["filename"]: entry["document_id"] for entry in original["inputs"]
           if entry.get("document_id")}
    source = Settings()
    if not source.llm_api_key:
        raise RuntimeError("LLM_API_KEY is not configured")
    settings = source.model_copy(update={
        "llm_model": "qwen3.7-flash", "market_research_model": "qwen3.7-flash",
        "tender_generation_model": "qwen3.7-flash", "compliance_review_model": "qwen3.7-flash",
        "database_url": f"sqlite:///{(run_dir / 'live.db').as_posix()}",
        "upload_dir": run_dir / "uploads", "artifact_dir": run_dir / "artifacts",
        "web_search_enabled": True, "web_search_provider": "bailian",
        "web_search_timeout_seconds": 45, "llm_timeout_seconds": 120, "llm_max_retries": 1,
    })
    chain_dir = run_dir / "linked_chain"
    chain_dir.mkdir(exist_ok=True)
    manual = (Path("案例1：便携式彩超(1)") / "案例1：便携式彩超" /
              "Agent2，输入内容1" / "华声 康乃馨 说明书.pdf")
    excerpt = chain_dir / "华声 康乃馨 说明书-选页摘录.pdf"
    pages = [1, 11, 23, 24, 27, 30, 36, 45, 46, 185]
    reader, writer = PdfReader(manual), PdfWriter()
    for number in pages:
        writer.add_page(reader.pages[number - 1])
    with excerpt.open("wb") as file:
        writer.write(file)
    report = {"started_at": datetime.now().isoformat(), "model": "qwen3.7-flash",
              "source_market_task_id": market["task_id"], "excerpt_source": str(manual),
              "excerpt_original_page_numbers": pages, "tasks": {}}
    write_json(chain_dir / "run_summary.json", report)
    with TestClient(create_app(settings)) as client:
        with excerpt.open("rb") as handle:
            upload = client.post("/api/v1/documents", files={"file": (excerpt.name, handle)})
        upload.raise_for_status()
        excerpt_id = upload.json()["id"]
        document_ids = [excerpt_id] + [ids[name] for name in (
            "华声 康乃馨 产品规格书.pdf", "西门子 Maple S 技术规格书.pdf",
            "迈瑞 TE9 参数.pdf", "迈瑞 TE9 技术白皮书.pdf")]
        tender = submit(client, "tender_generation", {
            "market_research_task_id": market["task_id"],
            "mode": "both", "document_ids": document_ids,
            "comparison_template_id": ids["模板-参数对比表（院内）.xlsx"],
            "procurement_template_id": ids["模板-采购需求（院内模板）.docx"],
        }, chain_dir)
        report["tasks"]["tender_generation"] = summarize(tender)
        write_json(chain_dir / "run_summary.json", report)
        if tender["task"]["status"] != "failed":
            review = submit(client, "compliance_review", {
                "generation_task_id": tender["task"]["id"]}, chain_dir)
            report["tasks"]["compliance_review"] = summarize(review)
        report["finished_at"] = datetime.now().isoformat()
        write_json(chain_dir / "run_summary.json", report)
    print(f"linked summary: {(chain_dir / 'run_summary.json').resolve()}", flush=True)


if __name__ == "__main__":
    main()
