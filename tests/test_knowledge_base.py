from __future__ import annotations

import json
from io import BytesIO
from pathlib import Path

from docx import Document as WordDocument

from app.agents.market_researcher import MarketResearcher
from app.agents.workflows import WorkflowRunner
from app.core.config import Settings
from app.db.session import Database
from app.repositories.repository import Repository
from app.services.documents import DocumentService, parse_file
from app.services.knowledge_base import KnowledgeBaseService
from app.services.web_search import WebSearchService

CERT = "粤械注准20232061234"
CERT_TEXT = (
    "注册人名称：深圳迈瑞生物医疗电子股份有限公司\n"
    f"注册证编号：{CERT}\n"
    "产品名称：便携式彩色多普勒超声诊断系统\n"
    "规格型号：TE9\n"
    "设计使用年限：10 年"
)
DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def docx_bytes(*paragraphs: str, revision: int = 1) -> bytes:
    """Same text can still produce different bytes: zip timestamps and core props differ."""
    document = WordDocument()
    document.core_properties.revision = revision
    for text in paragraphs:
        document.add_paragraph(text)
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def upload(client, name: str, content: bytes, **data):
    return client.post(
        "/api/v1/knowledge/documents",
        files={"file": (name, content, DOCX_TYPE)},
        data={key: str(value) for key, value in data.items()},
    )


def test_knowledge_file_upload_list_update_and_delete(client):
    original = docx_bytes(CERT_TEXT, "专机专用耗材：无")
    response = upload(client, "迈瑞TE9注册证.docx", original,
                      vendor="迈瑞", product_model="TE9", tags="注册证,彩超")
    assert response.status_code == 201, response.text
    body = response.json()
    entry = body["entry"]
    assert body["duplicate"] is False
    assert entry["category"] == "registration"
    assert entry["category_label"] == "注册证/备案凭证"
    assert entry["chunk_count"] >= 1
    assert entry["document_status"] == "parsed"

    reexported = docx_bytes(CERT_TEXT, "专机专用耗材：无", revision=2)
    assert reexported != original, "重存后的 DOCX 二进制必然不同，以此验证按正文判重"
    duplicate = upload(client, "迈瑞TE9注册证.docx", reexported)
    assert duplicate.status_code == 201 and duplicate.json()["duplicate"] is True
    assert duplicate.json()["entry"]["id"] == entry["id"]

    listing = client.get("/api/v1/knowledge/documents").json()
    assert listing["total"] == 1 and listing["items"][0]["title"] == "迈瑞TE9注册证"

    chunks = client.get(f"/api/v1/knowledge/documents/{entry['id']}/chunks").json()
    assert any(CERT in chunk["content"] for chunk in chunks["items"])

    patched = client.patch(f"/api/v1/knowledge/documents/{entry['id']}",
                           json={"category": "product_spec", "priority": 3, "note": "院内归档"})
    assert patched.status_code == 200
    assert patched.json()["category"] == "product_spec" and patched.json()["priority"] == 3

    assert client.get("/api/v1/knowledge/stats").json()["entry_count"] == 1
    assert client.delete(f"/api/v1/knowledge/documents/{entry['id']}").json()["deleted"] is True
    assert client.get(f"/api/v1/knowledge/documents/{entry['id']}").status_code == 404
    assert client.get("/api/v1/knowledge/stats").json()["entry_count"] == 0


def test_manual_entry_is_searchable_and_reports_coverage(client):
    created = client.post("/api/v1/knowledge/text", json={
        "title": "迈瑞 TE9 注册证与使用年限",
        "content": CERT_TEXT + "\n整机质保期：3 年",
        "category": "registration", "vendor": "迈瑞", "product_model": "TE9",
    })
    assert created.status_code == 201, created.text
    assert created.json()["entry"]["source_kind"] == "manual"

    found = client.post("/api/v1/knowledge/search", json={
        "requirement": {"title": "便携式彩超采购项目", "comparison_models": ["迈瑞 TE9"]},
        "limit": 6,
    }).json()
    assert found["total"] >= 1
    assert found["coverage"]["registration"]["covered"] is True
    assert found["coverage"]["lifespan"]["covered"] is True
    assert found["coverage"]["consumables"]["covered"] is False
    certificate = next(fact for fact in found["facts"] if fact["name"] == "注册证号")
    assert certificate["value"] == CERT and certificate["model"] == "迈瑞 TE9"

    keyword = client.post("/api/v1/knowledge/search", json={"query": "迈瑞 TE9 注册证"}).json()
    assert keyword["total"] >= 1
    assert client.post("/api/v1/knowledge/search", json={"query": ""}).status_code == 422


def test_unsupported_knowledge_format_is_rejected(client):
    response = client.post("/api/v1/knowledge/documents",
                           files={"file": ("样品.exe", b"MZ binary", "application/octet-stream")})
    assert response.status_code == 422
    assert "仅支持" in response.json()["detail"]


def test_text_and_csv_parsing(tmp_path: Path):
    text_file = tmp_path / "说明.md"
    text_file.write_text("第一段：探头频率 2-12 MHz。\n第二段：设计使用年限 10 年。", encoding="utf-8")
    chunks = parse_file(text_file, Settings(_env_file=None))
    assert chunks and "设计使用年限" in chunks[0]["content"]

    csv_file = tmp_path / "参数.csv"
    csv_file.write_text("型号,注册证号,单价\nTE9,粤械注准20232061234,430000\n", encoding="utf-8-sig")
    rows = parse_file(csv_file, Settings(_env_file=None))
    assert len(rows) == 1
    assert "注册证号=粤械注准20232061234" in rows[0]["content"]
    assert rows[0]["section"] == "行2"


def test_migration_creates_knowledge_entries(tmp_path: Path):
    """A fresh DB must get the table from migrations, not only from create_all()."""
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, inspect

    root = Path(__file__).resolve().parents[1]
    url = f"sqlite:///{(tmp_path / 'migrated.db').as_posix()}"
    config = Config(str(root / "alembic.ini"))
    config.set_main_option("script_location", str(root / "alembic"))
    config.attributes["database_url"] = url
    command.upgrade(config, "head")
    engine = create_engine(url)
    try:
        columns = {column["name"] for column in inspect(engine).get_columns("knowledge_entries")}
    finally:
        engine.dispose()
    assert {"document_id", "content_sha256", "priority", "status"} <= columns


def test_agent1_supplements_missing_facts_from_knowledge_base(tmp_path: Path):
    """No web search at all: the certificate must still reach the candidate product."""
    settings = Settings(
        _env_file=None,
        database_url=f"sqlite:///{(tmp_path / 'kb.db').as_posix()}",
        upload_dir=tmp_path / "uploads",
        artifact_dir=tmp_path / "artifacts",
        llm_mode="openai_compatible",
        web_search_enabled=False,
    )
    settings.prepare_directories()
    database = Database(settings.database_url)
    database.initialize()
    repository = Repository(database)
    documents = DocumentService(settings, repository)
    knowledge = KnowledgeBaseService(settings, repository, documents)
    knowledge.ingest_text(title="迈瑞 TE9 注册证", content=CERT_TEXT,
                          category="registration", vendor="迈瑞", product_model="TE9")
    prompts: list[str] = []

    class FakeFactory:
        def __init__(self) -> None:
            self.settings = settings

        def model_name(self, task_type: str) -> str:
            return "fake-model"

        def create(self, agent_type: str):
            return self

        def bind(self, **kwargs):
            return self

        def invoke(self, prompt: str):
            prompts.append(prompt)

            class Response:
                content = json.dumps({"products": [], "historical_transactions": [],
                                      "market_analysis": [], "conclusion": "仅知识库资料"})
            return Response()

    factory = FakeFactory()
    researcher = MarketResearcher(settings, factory, WebSearchService(settings))
    runner = WorkflowRunner(repository, factory, researcher, knowledge)
    payload = {
        "requirement": {"title": "便携式彩超采购项目", "comparison_models": ["迈瑞 TE9"],
                        "functions": [], "indicators": [], "service_requirements": []},
        "weights": {"price": 0.4, "performance": 0.4, "service": 0.2},
    }
    task = repository.create_task("market_research", payload)
    try:
        result = runner.run(task.id, "market_research", payload)
    finally:
        database.dispose()

    assert prompts and CERT in prompts[0], "knowledge chunk must reach the extraction prompt"
    assert result["knowledge_base"]["chunks"] >= 1
    assert result["knowledge_base"]["coverage"]["registration"]["covered"] is True
    assert result["knowledge_base"]["titles"] == ["迈瑞 TE9 注册证"]
    product = next(item for item in result["candidate_products"]
                   if item["product_name"] == "TE9" or item.get("requested_model") == "迈瑞 TE9")
    certificate = next(fact for fact in product["facts"] if fact["name"] == "注册证号")
    assert certificate["value"] == CERT
    assert certificate["evidence"][0]["document_id"]
    assert certificate["evidence_status"] == "supported"
    lifespan = next(fact for fact in product["facts"] if fact["name"] == "设计使用年限")
    assert lifespan["value"] == "10" and lifespan["evidence_status"] == "supported"
    assert product["identity_supported"] is True


def test_knowledge_can_be_disabled_per_task(tmp_path: Path):
    settings = Settings(
        _env_file=None,
        database_url=f"sqlite:///{(tmp_path / 'off.db').as_posix()}",
        upload_dir=tmp_path / "uploads",
        artifact_dir=tmp_path / "artifacts",
        llm_mode="openai_compatible",
        web_search_enabled=False,
    )
    settings.prepare_directories()
    database = Database(settings.database_url)
    database.initialize()
    repository = Repository(database)
    knowledge = KnowledgeBaseService(settings, repository, DocumentService(settings, repository))
    knowledge.ingest_text(title="迈瑞 TE9 注册证", content=CERT_TEXT, category="registration")

    class Factory:
        def __init__(self) -> None:
            self.settings = settings

        def model_name(self, task_type: str) -> str:
            return "fake-model"

        def create(self, agent_type: str):
            return None

    runner = WorkflowRunner(repository, Factory(), MarketResearcher(settings, Factory(),
                                                                    WebSearchService(settings)),
                            knowledge)
    requirement = {"title": "便携式彩超", "comparison_models": ["迈瑞 TE9"]}
    payload = {"requirement": requirement, "weights": {"price": 0.4, "performance": 0.3,
                                                       "service": 0.3},
               "use_knowledge_base": False}
    task = repository.create_task("market_research", payload)
    try:
        result = runner.run(task.id, "market_research", payload)
    finally:
        database.dispose()
    assert result["knowledge_base"]["chunks"] == 0
    assert result["knowledge_base"]["enabled"] is False


def test_retrieval_surfaces_field_pages_beyond_cover_pages(tmp_path: Path):
    """封面页 repeating the model name must not crowd out the page holding 注册证号."""
    settings = Settings(
        _env_file=None,
        database_url=f"sqlite:///{(tmp_path / 'gap.db').as_posix()}",
        upload_dir=tmp_path / "uploads",
        artifact_dir=tmp_path / "artifacts",
        llm_mode="mock",
    )
    settings.prepare_directories()
    database = Database(settings.database_url)
    database.initialize()
    repository = Repository(database)
    knowledge = KnowledgeBaseService(settings, repository, DocumentService(settings, repository))
    chunks = [
        {"section": f"第 {index} 页", "page_number": index,
         "content": f"Carnation 系列彩色超声诊断系统 用户手册 第 {index} 页 安全须知"}
        for index in range(1, 31)
    ]
    chunks.append({"section": "第 31 页", "page_number": 31,
                   "content": "注册证编号：粤械注准20212060782\n设计使用年限：10 年"})
    document = repository.create_document(
        filename="华声 康乃馨 说明书.pdf", content_type="application/pdf",
        path=tmp_path / "manual.pdf", sha256="a" * 64, size_bytes=1024,
        chunks=chunks, status="parsed",
    )
    repository.create_knowledge_entry(document_id=document.id, title="华声 康乃馨 说明书",
                                      category="product_spec", product_model="康乃馨",
                                      chunk_count=len(chunks))
    requirement = {"title": "便携式彩超", "comparison_models": ["华声 康乃馨"],
                   "functions": ["支持图像存储"]}
    try:
        retrieved = knowledge.retrieve(requirement)
    finally:
        database.dispose()

    assert any("粤械注准20212060782" in item["content"] for item in retrieved)
    coverage = knowledge.coverage(requirement, retrieved)
    assert coverage["registration"]["covered"] and coverage["lifespan"]["covered"]
    facts = knowledge.facts(requirement, retrieved)
    assert any(fact["name"] == "注册证号" and fact["value"] == "粤械注准20212060782"
               and fact["model"] == "华声 康乃馨" for fact in facts)


def test_retrieval_covers_every_curated_vendor_without_requested_models(tmp_path: Path):
    """未指定型号时，三家厂商的资料都要进上下文，否则永远只有一份资料、凑不出对比。"""
    settings = Settings(
        _env_file=None,
        database_url=f"sqlite:///{(tmp_path / 'cover.db').as_posix()}",
        upload_dir=tmp_path / "uploads",
        artifact_dir=tmp_path / "artifacts",
        llm_mode="mock",
    )
    settings.prepare_directories()
    database = Database(settings.database_url)
    database.initialize()
    repository = Repository(database)
    knowledge = KnowledgeBaseService(settings, repository, DocumentService(settings, repository))
    corpus = {
        "迈瑞 TE9 技术白皮书": "TE9 便携式彩色多普勒超声诊断系统 技术参数 成像模式 探头",
        "西门子 Maple S 彩页": "Maple S 便携式超声系统 平板式屏幕 触摸操作",
        "华声 康乃馨 说明书": "康乃馨 全数字彩色超声诊断系统 使用说明 电池续航",
    }
    for title, content in corpus.items():
        knowledge.ingest_text(title=title, content=content, category="product_spec")

    requirement = {"title": "便携式彩超 平板式屏幕", "comparison_models": [],
                   "functions": [], "indicators": [], "service_requirements": []}
    try:
        retrieved = knowledge.retrieve(requirement)
        labels = {chunk["filename"]: knowledge.entry_label(repository.get_knowledge_entry(
            chunk["knowledge_entry_id"])) for chunk in retrieved}
    finally:
        database.dispose()

    assert set(labels) == set(corpus)
    assert set(labels.values()) == {"迈瑞 TE9", "西门子 Maple S", "华声 康乃馨"}


def test_facts_are_labelled_per_document_when_no_models_requested(tmp_path: Path):
    """没有指定型号时，注册证必须只归到资料自身对应的型号，不能挂到别家产品。"""
    settings = Settings(
        _env_file=None,
        database_url=f"sqlite:///{(tmp_path / 'facts.db').as_posix()}",
        upload_dir=tmp_path / "uploads",
        artifact_dir=tmp_path / "artifacts",
        llm_mode="mock",
    )
    settings.prepare_directories()
    database = Database(settings.database_url)
    database.initialize()
    knowledge = KnowledgeBaseService(settings, database and Repository(database),
                                     DocumentService(settings, Repository(database)))
    chunks = [{"document_id": "d1", "chunk_id": 1, "content": CERT_TEXT,
               "title": "迈瑞 TE9 技术白皮书", "filename": "迈瑞 TE9 技术白皮书"}]
    try:
        facts = knowledge.facts({"comparison_models": []}, chunks)
    finally:
        database.dispose()

    labels = {fact["name"]: fact["model"] for fact in facts}
    assert labels["注册证号"] == "迈瑞 TE9"
    assert labels["设计使用年限"] == "迈瑞 TE9"


def test_knowledge_products_replace_empty_extraction(tmp_path: Path):
    """模型抽取拿不到结果时，院内资料里的型号仍要以产品行进入对比。"""
    settings = Settings(
        _env_file=None,
        database_url=f"sqlite:///{(tmp_path / 'fallback.db').as_posix()}",
        upload_dir=tmp_path / "uploads",
        artifact_dir=tmp_path / "artifacts",
        llm_mode="openai_compatible",
        web_search_enabled=False,
    )

    class BrokenFactory:
        def __init__(self) -> None:
            self.settings = settings

        def model_name(self, task_type: str) -> str:
            return "broken-model"

        def create(self, agent_type: str):
            return self

        def bind(self, **kwargs):
            return self

        def invoke(self, prompt: str):
            raise RuntimeError("quota exhausted")

    sources = [
        {"knowledge_entry_id": "k1", "document_id": "d1", "chunk_id": 1,
         "title": "迈瑞 TE9 技术白皮书", "filename": "迈瑞 TE9 技术白皮书",
         "content": "规格型号：TE9\n技术参数：21.5 英寸触摸屏", "source_type": "knowledge_base"},
        {"knowledge_entry_id": "k2", "document_id": "d2", "chunk_id": 2,
         "title": "西门子 Maple S 彩页", "filename": "西门子 Maple S 彩页",
         "content": "Maple S 便携式超声系统 技术参数", "source_type": "knowledge_base"},
        {"knowledge_entry_id": "k3", "document_id": "d3", "chunk_id": 3,
         "title": "华声 康乃馨 说明书", "filename": "华声 康乃馨 说明书",
         "content": "康乃馨 全数字彩色超声诊断系统 使用说明", "source_type": "knowledge_base"},
    ]
    researcher = MarketResearcher(settings, BrokenFactory(), WebSearchService(settings))
    result = researcher.research({"title": "便携式彩超", "comparison_models": []},
                                 knowledge_sources=sources)

    assert {product["product_name"] for product in result["products"]} == {"TE9", "Maple S", "康乃馨"}
    vendors = {product["product_name"]: product["vendor_name"] for product in result["products"]}
    assert vendors["TE9"] == "迈瑞" and vendors["Maple S"] == "西门子"
    assert all(product["facts"][0]["name"] == "资料出处" for product in result["products"])
    assert any("知识库" in error for error in result["errors"])
