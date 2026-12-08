"""Re-run Agent1's deterministic checks on saved live evidence without API calls."""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.agents.market_researcher import MarketResearcher  # noqa: E402
from app.agents.workflows import WorkflowRunner  # noqa: E402
from app.core.config import Settings  # noqa: E402
from app.db.session import Database  # noqa: E402
from app.llm.factory import ModelFactory  # noqa: E402
from app.repositories.repository import Repository  # noqa: E402
from app.services.exporter import ArtifactExporter  # noqa: E402
from app.services.web_search import WebSearchService  # noqa: E402


def main(folder: Path) -> None:
    snapshot = json.loads((folder / "result.json").read_text(encoding="utf-8"))
    run_summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
    if snapshot.get("agent_type") != "market_research":
        raise ValueError("Expected a market research result")
    database = Database(f"sqlite:///{(folder / 'agent1.db').as_posix()}")
    try:
        repository = Repository(database)
        task = repository.get_task(run_summary["task_id"])
        if task is None:
            raise ValueError("Original live task not found")
        settings = Settings(_env_file=None, llm_mode="mock", web_search_enabled=False)
        factory = ModelFactory(settings)
        researcher = MarketResearcher(settings, factory, WebSearchService(settings))
        runner = WorkflowRunner(repository, factory, researcher)
        input_data = json.loads(task.input_json)
        input_data["_review_snapshot"] = snapshot
        result = runner.run(task.id, "market_research", input_data)
        result["replay_note"] = "基于真实运行已保存的网页正文重新执行规则核验和导出；未再次调用搜索或模型。"
    finally:
        database.dispose()
    output_dir = folder / "redesigned"
    paths = ArtifactExporter(output_dir).export("agent1", result["requirement"]["title"], result)
    (output_dir / "summary.json").write_text(json.dumps({
        "status": result["status"], "candidate_count": len(result.get("candidate_products", [])),
        "ranked_count": len(result.get("products", [])),
        "historical_transactions": len(result.get("historical_transactions", [])),
        "model_calls": 0, "original_task_id": task.id,
        "artifacts": {key: str(path.resolve()) for key, path in paths.items()},
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(output_dir.resolve())


if __name__ == "__main__":
    main(Path(sys.argv[1]))
