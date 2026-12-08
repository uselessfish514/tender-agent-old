from __future__ import annotations

import json
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import FileResponse

from app.schemas.api import (
    ArtifactResponse,
    ComplianceReviewRequest,
    DocumentResponse,
    KnowledgeEntryResponse,
    KnowledgeEntryUpdate,
    KnowledgeIngestResponse,
    KnowledgeSearchRequest,
    KnowledgeTextRequest,
    MarketResearchRequest,
    ReviewSubmission,
    TaskListItem,
    TaskResponse,
    TaskResultResponse,
    TenderGenerationRequest,
)
from app.services.knowledge_base import CATEGORY_LABELS


router = APIRouter(prefix="/api/v1")


def _task_response(task) -> TaskResponse:
    return TaskResponse(
        id=task.id,
        task_type=task.task_type,
        status=task.status,
        error=task.error,
        created_at=task.created_at,
        updated_at=task.updated_at,
    )


def _task_title(task) -> str | None:
    try:
        payload = json.loads(task.input_json or "{}")
    except ValueError:
        return None
    requirement = payload.get("requirement") or {}
    return requirement.get("title") or payload.get("title")


async def _create_task(request: Request, task_type: str, payload: dict) -> TaskResponse:
    repository = request.app.state.repository
    template_ids = {payload[key] for key in ("comparison_template_id", "procurement_template_id") if payload.get(key)}
    ids = list(payload.get("document_ids", []))
    for product in payload.get("candidate_products", []):
        ids.extend(product.get("source_document_ids", []))
        ids.extend(ref["document_id"] for fact in product.get("facts", []) for ref in fact.get("evidence", []) if ref.get("document_id"))
    if template_ids.intersection(ids):
        raise HTTPException(status_code=422, detail="模板不能同时用作产品证据资料")
    ids.extend(payload[key] for key in ("document_id", "comparison_template_id", "procurement_template_id") if payload.get(key))
    for document_id in set(ids):
        if not repository.get_document(document_id):
            raise HTTPException(status_code=422, detail=f"资料文档不存在: {document_id}")
    for entry_id in payload.get("knowledge_entry_ids", []) or []:
        if not repository.get_knowledge_entry(entry_id):
            raise HTTPException(status_code=422, detail=f"知识库条目不存在: {entry_id}")
    task = request.app.state.repository.create_task(task_type, payload)
    await request.app.state.task_manager.submit(task.id)
    return _task_response(task)


@router.get("/health")
def health(request: Request) -> dict[str, str]:
    return {
        "status": "ok",
        "app": request.app.state.settings.app_name,
        "llm_mode": request.app.state.settings.llm_mode,
    }


@router.post("/documents", response_model=DocumentResponse, status_code=status.HTTP_201_CREATED)
async def upload_document(request: Request, file: UploadFile = File(...)) -> DocumentResponse:
    try:
        document = await request.app.state.document_service.save_upload(file)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"文件解析失败: {exc}") from exc
    return DocumentResponse.model_validate(document, from_attributes=True)


@router.get("/documents/{document_id}", response_model=DocumentResponse)
def get_document(request: Request, document_id: str) -> DocumentResponse:
    document = request.app.state.repository.get_document(document_id)
    if not document:
        raise HTTPException(status_code=404, detail="文档不存在")
    return DocumentResponse.model_validate(document, from_attributes=True)


@router.get("/documents/{document_id}/chunks")
def get_document_chunks(request: Request, document_id: str, offset: int = 0, limit: int = 100):
    if not request.app.state.repository.get_document(document_id):
        raise HTTPException(status_code=404, detail="文档不存在")
    if offset < 0 or not 1 <= limit <= 200:
        raise HTTPException(status_code=422, detail="offset >= 0，limit 为 1-200")
    chunks = request.app.state.repository.get_document_chunks(document_id)
    return {"total": len(chunks), "items": [
        {"chunk_id": c.id, "document_id": c.document_id, "section": c.section,
         "page_number": c.page_number, "content": c.content}
        for c in chunks[offset:offset + limit]
    ]}


@router.post("/documents/{document_id}/reparse", response_model=DocumentResponse, status_code=201)
def reparse_document(request: Request, document_id: str):
    if not request.app.state.repository.get_document(document_id):
        raise HTTPException(status_code=404, detail="文档不存在")
    try:
        doc = request.app.state.document_service.reparse(document_id)
        return DocumentResponse.model_validate(doc, from_attributes=True)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


# ---------------------------------------------------------------------------- knowledge base
def _knowledge_entry_response(request: Request, entry) -> KnowledgeEntryResponse:
    return KnowledgeEntryResponse(**request.app.state.knowledge_service.describe(entry))


def _check_category(category: str | None) -> str | None:
    if category and category not in CATEGORY_LABELS:
        raise HTTPException(
            status_code=422,
            detail="category 取值：" + "、".join(CATEGORY_LABELS),
        )
    return category


@router.get("/knowledge/categories")
def knowledge_categories() -> dict:
    return {"items": [{"value": value, "label": label} for value, label in CATEGORY_LABELS.items()]}


@router.get("/knowledge/stats")
def knowledge_stats(request: Request) -> dict:
    settings = request.app.state.settings
    return {
        **request.app.state.repository.knowledge_stats(),
        "enabled": settings.knowledge_base_enabled,
        "top_k": settings.knowledge_top_k,
        "max_chunks": settings.knowledge_max_chunks,
    }


@router.post("/knowledge/documents", response_model=KnowledgeIngestResponse, status_code=201)
async def ingest_knowledge_file(
    request: Request,
    file: UploadFile = File(...),
    title: str | None = Form(default=None),
    category: str | None = Form(default=None),
    vendor: str | None = Form(default=None),
    product_model: str | None = Form(default=None),
    tags: str = Form(default=""),
    note: str = Form(default=""),
    priority: int = Form(default=0),
) -> KnowledgeIngestResponse:
    try:
        entry, duplicate = await request.app.state.knowledge_service.ingest_file(
            file, title=title, category=_check_category(category), vendor=vendor,
            product_model=product_model, tags=tags, note=note, priority=priority,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"知识库文件解析失败: {exc}") from exc
    return KnowledgeIngestResponse(entry=_knowledge_entry_response(request, entry), duplicate=duplicate)


@router.post("/knowledge/text", response_model=KnowledgeIngestResponse, status_code=201)
def ingest_knowledge_text(request: Request, payload: KnowledgeTextRequest) -> KnowledgeIngestResponse:
    try:
        entry, duplicate = request.app.state.knowledge_service.ingest_text(
            title=payload.title, content=payload.content,
            category=_check_category(payload.category), vendor=payload.vendor,
            product_model=payload.product_model, tags=payload.tags, note=payload.note,
            priority=payload.priority,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return KnowledgeIngestResponse(entry=_knowledge_entry_response(request, entry), duplicate=duplicate)


@router.get("/knowledge/documents")
def list_knowledge_documents(
    request: Request, category: str | None = None, query: str | None = None,
    status_filter: str | None = "active", limit: int = 100, offset: int = 0,
) -> dict:
    repository = request.app.state.repository
    if not 1 <= limit <= 500 or offset < 0:
        raise HTTPException(status_code=422, detail="limit 为 1-500，offset >= 0")
    entries = repository.list_knowledge_entries(
        category=_check_category(category), query=query, status=status_filter,
        limit=limit, offset=offset,
    )
    return {
        "total": repository.count_knowledge_entries(category=category, query=query, status=status_filter),
        "items": [_knowledge_entry_response(request, entry).model_dump(mode="json") for entry in entries],
    }


@router.get("/knowledge/documents/{entry_id}")
def get_knowledge_document(request: Request, entry_id: str) -> dict:
    entry = request.app.state.repository.get_knowledge_entry(entry_id)
    if not entry:
        raise HTTPException(status_code=404, detail="知识库条目不存在")
    return _knowledge_entry_response(request, entry).model_dump(mode="json")


@router.get("/knowledge/documents/{entry_id}/chunks")
def get_knowledge_chunks(request: Request, entry_id: str, offset: int = 0, limit: int = 50) -> dict:
    entry = request.app.state.repository.get_knowledge_entry(entry_id)
    if not entry:
        raise HTTPException(status_code=404, detail="知识库条目不存在")
    if offset < 0 or not 1 <= limit <= 200:
        raise HTTPException(status_code=422, detail="offset >= 0，limit 为 1-200")
    chunks = request.app.state.repository.get_document_chunks(entry.document_id)
    return {"total": len(chunks), "items": [
        {"chunk_id": chunk.id, "section": chunk.section, "page_number": chunk.page_number,
         "content": chunk.content}
        for chunk in chunks[offset:offset + limit]
    ]}


@router.patch("/knowledge/documents/{entry_id}")
def update_knowledge_document(request: Request, entry_id: str,
                              payload: KnowledgeEntryUpdate) -> dict:
    repository = request.app.state.repository
    if not repository.get_knowledge_entry(entry_id):
        raise HTTPException(status_code=404, detail="知识库条目不存在")
    updates = payload.model_dump(exclude_unset=True, exclude_none=True)
    if "category" in updates:
        _check_category(updates["category"])
    if "title" in updates:
        updates["title"] = updates["title"].strip()
    entry = repository.update_knowledge_entry(entry_id, updates)
    return _knowledge_entry_response(request, entry).model_dump(mode="json")


@router.delete("/knowledge/documents/{entry_id}")
def delete_knowledge_document(request: Request, entry_id: str) -> dict:
    document_id = request.app.state.repository.delete_knowledge_entry(entry_id)
    if not document_id:
        raise HTTPException(status_code=404, detail="知识库条目不存在")
    return {"deleted": True, "document_id": document_id}


@router.post("/knowledge/search")
def search_knowledge(request: Request, payload: KnowledgeSearchRequest) -> dict:
    service = request.app.state.knowledge_service
    if payload.requirement:
        requirement = payload.requirement.model_dump(mode="json")
        chunks = service.retrieve(requirement, limit=payload.limit)
    else:
        requirement = {"title": payload.query, "comparison_models": [],
                       "indicators": [], "functions": []}
        chunks = service.search(payload.query or "", limit=payload.limit)
    return {
        "total": len(chunks),
        "items": chunks,
        "coverage": service.coverage(requirement, chunks) if chunks else {},
        "facts": service.facts(requirement, chunks) if chunks else [],
    }


@router.post("/tasks/market-research", response_model=TaskResponse, status_code=202)
async def create_market_task(request: Request, payload: MarketResearchRequest) -> TaskResponse:
    return await _create_task(request, "market_research", payload.model_dump(mode="json"))


@router.post("/tasks/tender-generation", response_model=TaskResponse, status_code=202)
async def create_tender_task(request: Request, payload: TenderGenerationRequest) -> TaskResponse:
    data = payload.model_dump(mode="json")
    data["_provided_fields"] = list(payload.model_fields_set)
    return await _create_task(request, "tender_generation", data)


@router.post("/tasks/compliance-review", response_model=TaskResponse, status_code=202)
async def create_compliance_task(request: Request, payload: ComplianceReviewRequest) -> TaskResponse:
    return await _create_task(request, "compliance_review", payload.model_dump(mode="json"))


@router.get("/tasks", response_model=list[TaskListItem])
def list_tasks(
    request: Request,
    task_type: str | None = None,
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=20, ge=1, le=100),
) -> list[TaskListItem]:
    """Recent tasks, so a run can be reopened even if the browser lost its cache."""
    repository = request.app.state.repository
    tasks = repository.list_tasks(task_type=task_type, status=status_filter, limit=limit)
    counts = repository.open_review_counts([task.id for task in tasks])
    return [
        TaskListItem(
            **_task_response(task).model_dump(),
            title=_task_title(task),
            open_review_items=counts.get(task.id, 0),
        )
        for task in tasks
    ]


@router.get("/tasks/{task_id}", response_model=TaskResponse)
def get_task(request: Request, task_id: str) -> TaskResponse:
    task = request.app.state.repository.get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")
    return _task_response(task)


@router.get("/tasks/{task_id}/result", response_model=TaskResultResponse)
def get_task_result(request: Request, task_id: str) -> TaskResultResponse:
    task = request.app.state.repository.get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")
    if task.status in {"pending", "running"}:
        raise HTTPException(status_code=409, detail="任务尚未完成")
    if task.status == "failed":
        raise HTTPException(status_code=422, detail=task.error or "任务执行失败")
    artifacts = [
        ArtifactResponse(
            id=item.id,
            kind=item.kind,
            mime_type=item.mime_type,
            download_url=f"/api/v1/artifacts/{item.id}/download",
        )
        for item in request.app.state.repository.list_artifacts(task_id)
    ]
    return TaskResultResponse(
        task=_task_response(task), result=json.loads(task.output_json or "{}"), artifacts=artifacts
    )


@router.get("/tasks/{task_id}/reviews")
def get_task_reviews(request: Request, task_id: str):
    repository = request.app.state.repository
    if not repository.get_task(task_id):
        raise HTTPException(status_code=404, detail="任务不存在")
    return {
        "items": [{"id": item.id, "category": item.category, "severity": item.severity,
                   "message": item.message, "status": item.status, "created_at": item.created_at}
                  for item in repository.list_review_items(task_id)],
        "history": [{"id": item.id, "reviewer": item.reviewer, "created_at": item.created_at,
                     "revision_task_id": item.revision_task_id, "submission": json.loads(item.submission_json)}
                    for item in repository.list_review_decisions(task_id)],
    }


@router.post("/tasks/{task_id}/reviews", response_model=TaskResponse, status_code=202)
async def submit_task_review(request: Request, task_id: str, payload: ReviewSubmission):
    repository = request.app.state.repository
    task = repository.get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")
    if task.status not in {"completed", "needs_review"} or not task.output_json:
        raise HTTPException(status_code=409, detail="任务尚未产生可复核结果")
    submission = payload.model_dump(mode="json")
    if task.task_type != "tender_generation" and any(submission.get(k) is not None for k in
                                                    ("project_info", "technical_criteria", "configuration_requirements")):
        raise HTTPException(status_code=422, detail="项目条款及技术评分修订仅适用于招标生成任务")
    if task.task_type == "compliance_review" and submission["candidate_products"]:
        raise HTTPException(status_code=422, detail="请在关联参数对比任务补充产品证据后，重新发起合规检测")
    data = json.loads(task.input_json)
    # 复核是在原调研基础上补充，原任务的资料必须保留；
    # 只取本次新上传的 document_ids 会让重跑时证据源为空，所有结论瞬间变成"缺证据"。
    ids = list(dict.fromkeys([*data.get("document_ids", []), *submission["document_ids"]]))
    for product in submission["candidate_products"]:
        ids.extend(product["source_document_ids"])
        ids.extend(ref["document_id"] for fact in product["facts"] for ref in fact["evidence"] if ref.get("document_id"))
    for document_id in ids:
        if not repository.get_document(document_id):
            raise HTTPException(status_code=422, detail=f"补充文档不存在: {document_id}")
    snapshot = json.loads(task.output_json)
    template_ids = {snapshot[k] for k in ("comparison_template_id", "procurement_template_id") if snapshot.get(k)}
    if template_ids.intersection(ids):
        raise HTTPException(status_code=422, detail="模板不能同时用作产品证据资料")
    data.update({"_review_snapshot": snapshot, "parent_task_id": task_id,
                 "reviewer": payload.reviewer, "review_reason": payload.reason,
                 "candidate_products": submission["candidate_products"], "document_ids": list(dict.fromkeys(ids))})
    if task.task_type == "tender_generation":
        for key in ("project_info", "evaluation_method", "technical_criteria", "configuration_requirements",
                    "comparison_template_id", "procurement_template_id"):
            data[key] = snapshot.get(key, data.get(key))
        for key in ("technical_criteria", "configuration_requirements"):
            if submission.get(key) is not None:
                data[key] = submission[key]
        if payload.project_info is not None:
            data["project_info"] = {**data.get("project_info", {}),
                                    **payload.project_info.model_dump(mode="json", exclude_unset=True)}
    try:
        revision = repository.create_review_revision(task, data, submission)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    await request.app.state.task_manager.submit(revision.id)
    return _task_response(revision)


@router.get("/artifacts/{artifact_id}/download")
def download_artifact(request: Request, artifact_id: str) -> FileResponse:
    artifact = request.app.state.repository.get_artifact(artifact_id)
    if not artifact or not Path(artifact.path).is_file():
        raise HTTPException(status_code=404, detail="产物不存在")
    return FileResponse(
        artifact.path,
        media_type=artifact.mime_type,
        filename=Path(artifact.path).name,
    )

