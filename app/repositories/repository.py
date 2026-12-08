from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from uuid import uuid4

from sqlalchemy import delete, func, or_, select, text, update

from app.db.session import Database
from app.models import AgentRun, AgentTask, Artifact, Document, KnowledgeEntry, ReviewItem, SourceChunk
from app.models.entities import ReviewDecision


class Repository:
    def __init__(self, database: Database) -> None:
        self.database = database

    def create_document(
        self,
        *,
        filename: str,
        content_type: str,
        path: Path,
        sha256: str,
        size_bytes: int,
        chunks: list[dict[str, Any]],
        status: str = "parsed",
    ) -> Document:
        document = Document(
            id=str(uuid4()),
            filename=filename,
            content_type=content_type,
            path=str(path),
            sha256=sha256,
            size_bytes=size_bytes,
            status=status,
        )
        with self.database.session_factory.begin() as session:
            session.add(document)
            session.flush()
            for item in chunks:
                chunk = SourceChunk(document_id=document.id, **item)
                session.add(chunk)
                session.flush()
                if self.database.engine.dialect.name == "sqlite":
                    session.execute(
                        text(
                            "INSERT INTO source_chunks_fts(rowid, content, section, document_id) "
                            "VALUES (:id, :content, :section, :document_id)"
                        ),
                        {
                            "id": chunk.id,
                            "content": chunk.content,
                            "section": chunk.section or "",
                            "document_id": document.id,
                        },
                    )
        return document

    def get_document(self, document_id: str) -> Document | None:
        with self.database.session_factory() as session:
            return session.get(Document, document_id)

    def get_document_chunks(self, document_id: str) -> list[SourceChunk]:
        with self.database.session_factory() as session:
            return list(
                session.scalars(
                    select(SourceChunk)
                    .where(SourceChunk.document_id == document_id)
                    .order_by(SourceChunk.id)
                )
            )

    def document_chunk_stats(self, document_id: str) -> tuple[int, int]:
        with self.database.session_factory() as session:
            count, chars = session.execute(
                select(func.count(SourceChunk.id), func.coalesce(func.sum(func.length(SourceChunk.content)), 0))
                .where(SourceChunk.document_id == document_id)
            ).one()
        return int(count or 0), int(chars or 0)

    def delete_document(self, document_id: str) -> None:
        with self.database.session_factory.begin() as session:
            chunk_ids = list(session.scalars(
                select(SourceChunk.id).where(SourceChunk.document_id == document_id)
            ))
            if chunk_ids and self.database.engine.dialect.name == "sqlite":
                for chunk_id in chunk_ids:
                    try:
                        session.execute(
                            text("DELETE FROM source_chunks_fts WHERE rowid = :id"), {"id": chunk_id}
                        )
                    except Exception:
                        break
            session.execute(delete(SourceChunk).where(SourceChunk.document_id == document_id))
            session.execute(delete(Document).where(Document.id == document_id))

    def create_knowledge_entry(
        self,
        *,
        document_id: str,
        title: str,
        category: str = "other",
        vendor: str | None = None,
        product_model: str | None = None,
        tags: str = "",
        note: str = "",
        source_kind: str = "file",
        priority: int = 0,
        chunk_count: int = 0,
        content_sha256: str | None = None,
    ) -> KnowledgeEntry:
        entry = KnowledgeEntry(
            id=str(uuid4()), document_id=document_id, title=title, category=category,
            vendor=vendor, product_model=product_model, tags=tags, note=note,
            source_kind=source_kind, priority=priority, chunk_count=chunk_count,
            content_sha256=content_sha256,
        )
        with self.database.session_factory.begin() as session:
            session.add(entry)
        return entry

    def get_knowledge_entry(self, entry_id: str) -> KnowledgeEntry | None:
        with self.database.session_factory() as session:
            return session.get(KnowledgeEntry, entry_id)

    def get_knowledge_entry_by_document(self, document_id: str) -> KnowledgeEntry | None:
        with self.database.session_factory() as session:
            return session.scalars(
                select(KnowledgeEntry).where(KnowledgeEntry.document_id == document_id)
            ).first()

    def get_knowledge_entry_by_sha256(self, sha256: str) -> KnowledgeEntry | None:
        with self.database.session_factory() as session:
            return session.scalars(
                select(KnowledgeEntry).join(Document, Document.id == KnowledgeEntry.document_id)
                .where(Document.sha256 == sha256)
                .order_by(KnowledgeEntry.created_at)
            ).first()

    def get_knowledge_entry_by_content_sha256(self, content_sha256: str) -> KnowledgeEntry | None:
        if not content_sha256:
            return None
        with self.database.session_factory() as session:
            return session.scalars(
                select(KnowledgeEntry)
                .where(KnowledgeEntry.content_sha256 == content_sha256)
                .order_by(KnowledgeEntry.created_at)
            ).first()

    def list_knowledge_entries(
        self, *, category: str | None = None, query: str | None = None,
        status: str | None = "active", limit: int = 200, offset: int = 0,
    ) -> list[KnowledgeEntry]:
        statement = select(KnowledgeEntry).order_by(
            KnowledgeEntry.priority.desc(), KnowledgeEntry.created_at.desc()
        )
        if status and status != "all":
            statement = statement.where(KnowledgeEntry.status == status)
        if category:
            statement = statement.where(KnowledgeEntry.category == category)
        if query and query.strip():
            like = f"%{query.strip()}%"
            statement = statement.where(
                KnowledgeEntry.title.like(like) | KnowledgeEntry.tags.like(like)
                | KnowledgeEntry.vendor.like(like) | KnowledgeEntry.product_model.like(like)
                | KnowledgeEntry.note.like(like)
            )
        statement = statement.limit(limit).offset(offset)
        with self.database.session_factory() as session:
            return list(session.scalars(statement))

    def count_knowledge_entries(
        self, *, category: str | None = None, query: str | None = None,
        status: str | None = "active",
    ) -> int:
        statement = select(func.count(KnowledgeEntry.id))
        if status and status != "all":
            statement = statement.where(KnowledgeEntry.status == status)
        if category:
            statement = statement.where(KnowledgeEntry.category == category)
        if query and query.strip():
            like = f"%{query.strip()}%"
            statement = statement.where(
                KnowledgeEntry.title.like(like) | KnowledgeEntry.tags.like(like)
                | KnowledgeEntry.vendor.like(like) | KnowledgeEntry.product_model.like(like)
                | KnowledgeEntry.note.like(like)
            )
        with self.database.session_factory() as session:
            return int(session.scalar(statement) or 0)

    def update_knowledge_entry(self, entry_id: str, values: dict[str, Any]) -> KnowledgeEntry | None:
        if not values:
            return self.get_knowledge_entry(entry_id)
        values["updated_at"] = func.now()
        with self.database.session_factory.begin() as session:
            session.execute(
                update(KnowledgeEntry).where(KnowledgeEntry.id == entry_id).values(**values)
            )
        return self.get_knowledge_entry(entry_id)

    def delete_knowledge_entry(self, entry_id: str) -> str | None:
        """Remove the entry, its chunks and the underlying document; returns the document id."""
        entry = self.get_knowledge_entry(entry_id)
        if not entry:
            return None
        document_id = entry.document_id
        with self.database.session_factory.begin() as session:
            session.execute(delete(KnowledgeEntry).where(KnowledgeEntry.id == entry_id))
        self.delete_document(document_id)
        return document_id

    def knowledge_chunk_candidates(self, terms: list[str], limit: int = 800) -> list[SourceChunk]:
        """Coarse pre-filter before scoring; LIKE keeps CJK substring matching reliable."""
        cleaned = [term.strip() for term in terms if term and len(term.strip()) >= 2][:40]
        statement = (
            select(SourceChunk)
            .join(KnowledgeEntry, KnowledgeEntry.document_id == SourceChunk.document_id)
            .where(KnowledgeEntry.status == "active")
        )
        if cleaned:
            conditions = [SourceChunk.content.like(f"%{term}%") for term in cleaned]
            statement = statement.where(or_(*conditions))
        statement = statement.limit(limit)
        with self.database.session_factory() as session:
            return list(session.scalars(statement.order_by(SourceChunk.id)))

    def knowledge_stats(self) -> dict[str, Any]:
        with self.database.session_factory() as session:
            entry_count = session.scalar(
                select(func.count(KnowledgeEntry.id)).where(KnowledgeEntry.status == "active")
            )
            chunk_count = session.scalar(
                select(func.count(SourceChunk.id))
                .join(KnowledgeEntry, KnowledgeEntry.document_id == SourceChunk.document_id)
                .where(KnowledgeEntry.status == "active")
            )
            rows = session.execute(
                select(KnowledgeEntry.category, func.count(KnowledgeEntry.id))
                .where(KnowledgeEntry.status == "active").group_by(KnowledgeEntry.category)
            ).all()
        return {
            "entry_count": int(entry_count or 0),
            "chunk_count": int(chunk_count or 0),
            "categories": {category: int(count) for category, count in rows},
        }

    def search_chunks(
        self, query: str, document_ids: list[str] | None = None, limit: int = 12
    ) -> list[dict[str, Any]]:
        document_ids = document_ids or []
        with self.database.session_factory() as session:
            if query.strip() and self.database.engine.dialect.name == "sqlite":
                terms = [part.strip() for part in query.replace("，", " ").split() if part.strip()]
                fts_query = " OR ".join(f'"{term.replace(chr(34), "")}"' for term in terms[:12])
                if fts_query:
                    sql = (
                        "SELECT rowid, document_id, section, content FROM source_chunks_fts "
                        "WHERE source_chunks_fts MATCH :query"
                    )
                    params: dict[str, Any] = {"query": fts_query, "limit": limit}
                    if document_ids:
                        placeholders = ",".join(f":doc{i}" for i in range(len(document_ids)))
                        sql += f" AND document_id IN ({placeholders})"
                        params.update({f"doc{i}": value for i, value in enumerate(document_ids)})
                    sql += " ORDER BY rank LIMIT :limit"
                    try:
                        rows = session.execute(text(sql), params).mappings().all()
                        if rows:
                            result = []
                            for row in rows:
                                chunk = session.get(SourceChunk, row["rowid"])
                                if not str(chunk.section).startswith("未解析"):
                                    result.append({**dict(row), "chunk_id": chunk.id,
                                                   "page_number": chunk.page_number})
                            return result
                    except Exception:
                        pass

            statement = select(SourceChunk).order_by(SourceChunk.id).limit(limit)
            if document_ids:
                statement = statement.where(SourceChunk.document_id.in_(document_ids))
            chunks = session.scalars(statement).all()
            return [
                {
                    "rowid": item.id,
                    "document_id": item.document_id,
                    "section": item.section,
                    "content": item.content,
                    "page_number": item.page_number,
                }
                for item in chunks
                if not str(item.section).startswith("未解析")
            ]

    def create_task(self, task_type: str, input_data: dict[str, Any]) -> AgentTask:
        task = AgentTask(
            id=str(uuid4()),
            task_type=task_type,
            status="pending",
            input_json=json.dumps(input_data, ensure_ascii=False),
        )
        with self.database.session_factory.begin() as session:
            session.add(task)
        return task

    def get_task(self, task_id: str) -> AgentTask | None:
        with self.database.session_factory() as session:
            return session.get(AgentTask, task_id)

    def list_tasks(
        self, task_type: str | None = None, status: str | None = None, limit: int = 20
    ) -> list[AgentTask]:
        statement = select(AgentTask)
        if task_type:
            statement = statement.where(AgentTask.task_type == task_type)
        if status:
            statement = statement.where(AgentTask.status == status)
        statement = statement.order_by(AgentTask.created_at.desc()).limit(limit)
        with self.database.session_factory() as session:
            return list(session.scalars(statement))

    def open_review_counts(self, task_ids: list[str]) -> dict[str, int]:
        """One grouped query so a task list does not fire N follow-up queries."""
        if not task_ids:
            return {}
        with self.database.session_factory() as session:
            rows = session.execute(
                select(ReviewItem.task_id, func.count())
                .where(ReviewItem.task_id.in_(task_ids), ReviewItem.status == "open")
                .group_by(ReviewItem.task_id)
            ).all()
        return {task_id: count for task_id, count in rows}

    def update_task(
        self,
        task_id: str,
        *,
        status: str,
        output: dict[str, Any] | None = None,
        error: str | None = None,
    ) -> None:
        values: dict[str, Any] = {"status": status, "error": error}
        if output is not None:
            values["output_json"] = json.dumps(output, ensure_ascii=False)
        with self.database.session_factory.begin() as session:
            session.execute(update(AgentTask).where(AgentTask.id == task_id).values(**values))

    def mark_stale_tasks_failed(self) -> None:
        with self.database.session_factory.begin() as session:
            session.execute(
                update(AgentTask)
                .where(AgentTask.status == "running")
                .values(status="failed", error="服务重启，任务执行被中断，请重新提交")
            )

    def add_run(
        self, task_id: str, node_name: str, model_name: str, sources: list[dict[str, Any]]
    ) -> None:
        with self.database.session_factory.begin() as session:
            session.add(
                AgentRun(
                    id=str(uuid4()),
                    task_id=task_id,
                    node_name=node_name,
                    model_name=model_name,
                    sources_json=json.dumps(sources, ensure_ascii=False),
                )
            )

    def add_artifact(
        self, task_id: str, kind: str, mime_type: str, path: Path
    ) -> Artifact:
        artifact = Artifact(
            id=str(uuid4()),
            task_id=task_id,
            kind=kind,
            mime_type=mime_type,
            path=str(path),
        )
        with self.database.session_factory.begin() as session:
            session.add(artifact)
        return artifact

    def list_artifacts(self, task_id: str) -> list[Artifact]:
        with self.database.session_factory() as session:
            return list(
                session.scalars(select(Artifact).where(Artifact.task_id == task_id))
            )

    def get_artifact(self, artifact_id: str) -> Artifact | None:
        with self.database.session_factory() as session:
            return session.get(Artifact, artifact_id)

    def add_review_items(self, task_id: str, items: list[dict[str, str]]) -> None:
        with self.database.session_factory.begin() as session:
            for item in items:
                session.add(ReviewItem(id=str(uuid4()), task_id=task_id, **item))

    def list_review_items(self, task_id: str) -> list[ReviewItem]:
        with self.database.session_factory() as session:
            return list(session.scalars(select(ReviewItem).where(ReviewItem.task_id == task_id)))

    def list_review_decisions(self, task_id: str) -> list[ReviewDecision]:
        with self.database.session_factory() as session:
            return list(session.scalars(select(ReviewDecision).where(
                ReviewDecision.task_id == task_id).order_by(ReviewDecision.created_at)))

    def create_review_revision(self, task: AgentTask, input_data: dict, submission: dict) -> AgentTask:
        revision = AgentTask(id=str(uuid4()), task_type=task.task_type, status="pending",
                             input_json=json.dumps(input_data, ensure_ascii=False))
        with self.database.session_factory.begin() as session:
            for decision in submission["decisions"]:
                item = session.get(ReviewItem, decision["review_item_id"])
                if not item or item.task_id != task.id:
                    raise ValueError("复核项不存在或不属于本任务")
                item.status = decision["decision"]
            session.add(revision)
            session.flush()
            session.add(ReviewDecision(
                id=str(uuid4()), task_id=task.id, revision_task_id=revision.id,
                reviewer=submission["reviewer"], submission_json=json.dumps(submission, ensure_ascii=False),
            ))
        return revision

