from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator


class Indicator(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    operator: Literal[">=", "<=", "=", "contains", "range_contains"] = ">="
    target: str | float | int | bool | list[float]
    unit: str | None = None
    required: bool = True


class SearchFilters(BaseModel):
    origin: Literal["domestic", "imported", "any"] = "any"
    regions: list[str] = Field(default_factory=list)
    hospital_level: str | None = None
    date_from: date | None = None
    date_to: date | None = None

    @model_validator(mode="after")
    def validate_dates(self):
        if self.date_from and self.date_to and self.date_from > self.date_to:
            raise ValueError("date_from cannot exceed date_to")
        return self


class RequirementSpec(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    sequence_number: str | int | None = None
    department: str | None = None
    country: str | None = None
    unit: str | None = None
    quantity: int | None = Field(default=None, ge=1)
    unit_price_ten_thousand: float | None = Field(default=None, ge=0)
    total_amount_ten_thousand: float | None = Field(default=None, ge=0)
    functions: list[str] = Field(default_factory=list)
    indicators: list[Indicator] = Field(default_factory=list)
    budget_min: float | None = Field(default=None, ge=0)
    budget_max: float | None = Field(default=None, ge=0)
    service_requirements: list[str] = Field(default_factory=list)
    comparison_models: list[str] = Field(default_factory=list)
    search_filters: SearchFilters = Field(default_factory=SearchFilters)
    budget_unit: Literal["CNY", "ten_thousand_CNY"] = "CNY"

    @model_validator(mode="after")
    def validate_budget(self) -> "RequirementSpec":
        if (
            self.budget_min is not None
            and self.budget_max is not None
            and self.budget_min > self.budget_max
        ):
            raise ValueError("budget_min cannot exceed budget_max")
        return self


class ScoreWeights(BaseModel):
    price: float = Field(default=0.4, ge=0, le=1)
    performance: float = Field(default=0.4, ge=0, le=1)
    service: float = Field(default=0.2, ge=0, le=1)
    adjustment_reason: str | None = None

    @model_validator(mode="after")
    def validate_total(self) -> "ScoreWeights":
        if abs(self.price + self.performance + self.service - 1.0) > 1e-6:
            raise ValueError("price, performance and service weights must sum to 1")
        return self


class CandidateProduct(BaseModel):
    product_name: str = Field(min_length=1, max_length=200)
    vendor_name: str = Field(min_length=1, max_length=200)
    price: float | None = Field(default=None, gt=0)
    performance_score: float = Field(default=0, ge=0, le=100)
    service_score: float = Field(default=0, ge=0, le=100)
    meets_required: bool | None = None
    parameters: dict[str, Any] = Field(default_factory=dict)
    source_document_ids: list[str] = Field(default_factory=list)
    facts: list["ProductFact"] = Field(default_factory=list)


class EvidenceReference(BaseModel):
    document_id: str | None = None
    chunk_id: int | None = None
    page_number: int | None = Field(default=None, ge=1)
    section: str | None = None
    url: str | None = None
    quote: str = Field(min_length=1, max_length=5000)

    @model_validator(mode="after")
    def validate_source(self):
        if bool(self.document_id) == bool(self.url):
            raise ValueError("provide one evidence document_id or url")
        return self


class ProductFact(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    value: str | float | int | bool | list[float] | None = None
    unit: str | None = None
    category: Literal["identity", "technical", "service", "price", "configuration"] = "technical"
    evidence: list[EvidenceReference] = Field(default_factory=list)
    # 人工复核录入的取值：没有可定位原文，由复核人留痕背书，优先级低于带证据的取值。
    manual: bool = False
    note: str | None = Field(default=None, max_length=2000)


class ScoreBand(BaseModel):
    operator: Literal[">=", "<=", "=", "contains", "range_contains"]
    target: str | float | int | bool | list[float]
    score: float = Field(ge=0, le=100)


class ScoreCriterion(Indicator):
    category: Literal["technical", "service", "configuration"] = "technical"
    max_score: float = Field(default=0, ge=0, le=100)
    bands: list[ScoreBand] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_bands(self):
        if any(b.score > self.max_score for b in self.bands):
            raise ValueError("band score cannot exceed criterion max_score")
        return self


class EvaluationMethod(BaseModel):
    price_points: float = Field(default=40, ge=0, le=100)
    technical_points: float = Field(default=40, ge=0, le=100)
    business_points: float = Field(default=20, ge=0, le=100)

    @model_validator(mode="after")
    def validate_points(self):
        if abs(self.price_points + self.technical_points + self.business_points - 100) > 1e-6:
            raise ValueError("tender evaluation points must sum to 100")
        return self


class BusinessScoreItem(BaseModel):
    name: str = Field(min_length=1)
    max_score: float = Field(gt=0, le=100)
    standard: str = Field(min_length=1)


class ProjectInfo(BaseModel):
    purchaser: str | None = None
    department: str | None = None
    managing_department: str | None = None
    quantity: int = Field(default=1, ge=1)
    ceiling_price: float | None = Field(default=None, gt=0, description="CNY")
    procurement_method: str | None = None
    warranty_months: int | None = Field(default=None, ge=0)
    delivery_days: int | None = Field(default=None, gt=0)
    business_terms: list[str] = Field(default_factory=list)
    eligibility_requirements: list[str] = Field(default_factory=list)
    business_scoring: list[BusinessScoreItem] = Field(default_factory=list)
    contract_terms: list[str] = Field(default_factory=list)


class MarketResearchRequest(BaseModel):
    requirement: RequirementSpec | None = None
    query: str | None = Field(default=None, min_length=1, max_length=4000)
    document_ids: list[str] = Field(default_factory=list)
    weights: ScoreWeights = Field(default_factory=ScoreWeights)
    candidate_products: list[CandidateProduct] = Field(default_factory=list)
    scoring_criteria: list[ScoreCriterion] = Field(default_factory=list)
    use_knowledge_base: bool = True
    knowledge_entry_ids: list[str] = Field(default_factory=list, max_length=50)
    knowledge_top_k: int | None = Field(default=None, ge=1, le=60)

    @model_validator(mode="after")
    def validate_input(self):
        if not self.requirement and not self.query:
            raise ValueError("provide requirement or query")
        return self


class TenderGenerationRequest(BaseModel):
    market_research_task_id: str | None = None
    comparison_task_id: str | None = None
    mode: Literal["comparison", "document", "both"] = "both"
    requirement: RequirementSpec | None = None
    document_ids: list[str] = Field(default_factory=list)
    candidate_products: list[CandidateProduct] = Field(default_factory=list)
    comparison_template_id: str | None = None
    procurement_template_id: str | None = None
    technical_criteria: list[ScoreCriterion] = Field(default_factory=list)
    configuration_requirements: list[Indicator] = Field(default_factory=list)
    evaluation_method: EvaluationMethod = Field(default_factory=EvaluationMethod)
    project_info: ProjectInfo = Field(default_factory=ProjectInfo)
    authoring_notes: str = Field(default="", max_length=4000)

    @model_validator(mode="after")
    def validate_input(self):
        if self.market_research_task_id and self.comparison_task_id:
            raise ValueError("select one source task")
        if not (self.market_research_task_id or self.comparison_task_id or self.requirement):
            raise ValueError("independent tender generation requires requirement")
        return self


class ComplianceReviewRequest(BaseModel):
    generation_task_id: str | None = None
    document_id: str | None = None
    vendor_coverage_count: int | None = Field(default=None, ge=0)
    comparison_task_id: str | None = None
    document_ids: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_source(self) -> "ComplianceReviewRequest":
        if bool(self.generation_task_id) == bool(self.document_id):
            raise ValueError("provide exactly one of generation_task_id or document_id")
        return self


class ReviewDecisionInput(BaseModel):
    review_item_id: str
    decision: Literal["accepted", "rejected", "needs_evidence"]
    reason: str = Field(min_length=1, max_length=4000)


class ReviewSubmission(BaseModel):
    reviewer: str = Field(min_length=1, max_length=120)
    reason: str = Field(min_length=1, max_length=4000)
    decisions: list[ReviewDecisionInput] = Field(default_factory=list)
    candidate_products: list[CandidateProduct] = Field(default_factory=list)
    document_ids: list[str] = Field(default_factory=list)
    project_info: ProjectInfo | None = None
    technical_criteria: list[ScoreCriterion] | None = None
    configuration_requirements: list[Indicator] | None = None

    @model_validator(mode="after")
    def validate_submission(self):
        ids = [item.review_item_id for item in self.decisions]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate review item decisions")
        if not (self.decisions or self.candidate_products or self.document_ids or
                self.project_info is not None or self.technical_criteria is not None or
                self.configuration_requirements is not None):
            raise ValueError("provide decisions or supplementary evidence")
        return self


CandidateProduct.model_rebuild()


class DocumentResponse(BaseModel):
    id: str
    filename: str
    content_type: str
    size_bytes: int
    status: str
    created_at: datetime


class TaskResponse(BaseModel):
    id: str
    task_type: str
    status: str
    error: str | None = None
    created_at: datetime
    updated_at: datetime


class TaskListItem(TaskResponse):
    """Task summary used to recover a task after the browser cache is lost."""

    title: str | None = None
    open_review_items: int = 0


class ArtifactResponse(BaseModel):
    id: str
    kind: str
    mime_type: str
    download_url: str


class TaskResultResponse(BaseModel):
    task: TaskResponse
    result: dict[str, Any]
    artifacts: list[ArtifactResponse]


KnowledgeCategory = Literal[
    "product_spec", "registration", "transaction", "vendor", "service", "price", "policy", "other"
]


class KnowledgeEntryResponse(BaseModel):
    id: str
    document_id: str
    title: str
    filename: str = ""
    category: str = "other"
    category_label: str = ""
    vendor: str | None = None
    product_model: str | None = None
    tags: str = ""
    note: str = ""
    source_kind: str = "file"
    status: str = "active"
    priority: int = 0
    chunk_count: int = 0
    size_bytes: int = 0
    document_status: str = "parsed"
    created_at: datetime | None = None
    updated_at: datetime | None = None


class KnowledgeIngestResponse(BaseModel):
    entry: KnowledgeEntryResponse
    duplicate: bool = False


class KnowledgeTextRequest(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=10, max_length=200_000)
    category: KnowledgeCategory | None = None
    vendor: str | None = Field(default=None, max_length=120)
    product_model: str | None = Field(default=None, max_length=200)
    tags: str = Field(default="", max_length=500)
    note: str = Field(default="", max_length=4000)
    priority: int = Field(default=0, ge=0, le=9)


class KnowledgeEntryUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    category: KnowledgeCategory | None = None
    vendor: str | None = Field(default=None, max_length=120)
    product_model: str | None = Field(default=None, max_length=200)
    tags: str | None = Field(default=None, max_length=500)
    note: str | None = Field(default=None, max_length=4000)
    status: Literal["active", "archived"] | None = None
    priority: int | None = Field(default=None, ge=0, le=9)


class KnowledgeSearchRequest(BaseModel):
    query: str | None = Field(default=None, max_length=2000)
    requirement: RequirementSpec | None = None
    limit: int = Field(default=8, ge=1, le=40)

    @model_validator(mode="after")
    def validate_query(self):
        if not (self.query and self.query.strip()) and not self.requirement:
            raise ValueError("provide query or requirement")
        return self

