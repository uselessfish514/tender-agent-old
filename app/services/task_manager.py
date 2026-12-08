from __future__ import annotations

import asyncio
import json
import logging
from contextlib import suppress

from app.agents.workflows import WorkflowRunner
from app.repositories.repository import Repository
from app.services.exporter import ArtifactExporter


LOGGER = logging.getLogger(__name__)


class TaskManager:
    def __init__(
        self, repository: Repository, workflows: WorkflowRunner, exporter: ArtifactExporter
    ) -> None:
        self.repository = repository
        self.workflows = workflows
        self.exporter = exporter
        self.queue: asyncio.Queue[str] = asyncio.Queue()
        self.worker: asyncio.Task[None] | None = None

    async def start(self) -> None:
        self.repository.mark_stale_tasks_failed()
        self.worker = asyncio.create_task(self._worker(), name="agent-task-worker")

    async def stop(self) -> None:
        if self.worker:
            self.worker.cancel()
            with suppress(asyncio.CancelledError):
                await self.worker

    async def submit(self, task_id: str) -> None:
        await self.queue.put(task_id)

    async def _worker(self) -> None:
        while True:
            task_id = await self.queue.get()
            try:
                await asyncio.to_thread(self._execute, task_id)
            finally:
                self.queue.task_done()

    def _execute(self, task_id: str) -> None:
        task = self.repository.get_task(task_id)
        if not task:
            return
        self.repository.update_task(task_id, status="running")
        try:
            result = self.workflows.run(task_id, task.task_type, json.loads(task.input_json))
            status = result.get("status", "completed")
            title = {
                "market_research": "市场调研产品对比报告",
                "tender_generation": "招标文件草案",
                "compliance_review": "招标文件合规检测报告",
            }[task.task_type]
            paths = self.exporter.export(task_id, title, result)
            mime_types = {
                "json": "application/json",
                "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                "pdf": "application/pdf",
                "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            }
            for kind, path in paths.items():
                self.repository.add_artifact(task_id, kind, mime_types[kind], path)
            review_items = result.get("review_items", [])
            if review_items:
                self.repository.add_review_items(task_id, review_items)
            self.repository.update_task(task_id, status=status, output=result)
        except Exception as exc:
            # Model validation exceptions may embed sensitive generated/document text, so the
            # stored message stays short; the file:line is what actually locates the bug.
            LOGGER.exception("Agent task %s failed", task_id)
            self.repository.update_task(task_id, status="failed", error=_error_location(exc))


def _error_location(exc: BaseException) -> str:
    """`ValueError at market_researcher.py:552: message`, pointing inside this project."""
    marker = _innermost_app_frame(exc)
    message = str(exc) or type(exc).__name__
    if not marker:
        return f"{type(exc).__name__}: {message}"
    return f"{type(exc).__name__} at {marker}: {message}"


def _innermost_app_frame(exc: BaseException) -> str | None:
    marker = None
    tb = exc.__traceback__
    while tb is not None:
        filename = tb.tb_frame.f_code.co_filename.replace("\\", "/")
        if "/app/" in filename and "site-packages" not in filename:
            marker = f"{filename.rsplit('/app/', 1)[-1]}:{tb.tb_lineno}"
        tb = tb.tb_next
    return marker

