from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field

from app.agents.market_researcher import MarketAnalysis, MarketResearcher
from app.llm.factory import ModelFactory
from app.llm.service import ModelService
from app.repositories.repository import Repository
from app.schemas.api import RequirementSpec, ScoreCriterion
from app.services.comparison import (
    build_comparison, distinct_top_three, merge_products, normalize_requirement,
    replace_reviewed_products,
)
from app.services.evidence import EvidenceService, assess_products
from app.services.knowledge_base import KnowledgeBaseService
from app.services.model_label import split_model_label
from app.services.rules import scan_compliance
from app.services.scoring import score_products


class WorkflowState(TypedDict, total=False):
    task_id: str
    input: dict[str, Any]
    requirement: dict
    sources: list[dict]
    supporting_sources: list[dict]
    knowledge_sources: list[dict]
    knowledge_base: dict
    document_ids: list[str]
    candidates: list[dict]
    research: dict
    previous: dict
    comparison: dict
    criteria: list[dict]
    criteria_generation_error: bool
    findings: list[dict]
    sections: dict
    result: dict


class CriteriaOutput(BaseModel):
    criteria: list[ScoreCriterion] = Field(default_factory=list)


class SemanticFinding(BaseModel):
    source_index: int = Field(ge=0)
    original_text: str = Field(min_length=1)
    category: str
    severity: str
    explanation: str
    suggestion: str


class SemanticOutput(BaseModel):
    findings: list[SemanticFinding] = Field(default_factory=list)


def review_item(message: str, category="资料完整性", severity="medium") -> dict:
    return {"category": category, "severity": severity, "message": message}


class WorkflowRunner:
    def __init__(self, repository: Repository, model_factory: ModelFactory,
                 market_researcher: MarketResearcher,
                 knowledge_base: KnowledgeBaseService | None = None) -> None:
        self.repository = repository
        self.model_factory = model_factory
        self.market_researcher = market_researcher
        self.knowledge_base = knowledge_base
        self.models = ModelService(model_factory)
        self.evidence = EvidenceService(repository)
        self.market_graph = self._graph(self._market_nodes())
        self.tender_graph = self._graph(self._tender_nodes())
        self.compliance_graph = self._graph(self._compliance_nodes())

    @staticmethod
    def _graph(nodes):
        graph = StateGraph(WorkflowState)
        previous = START
        for name, node in nodes:
            graph.add_node(name, node)
            graph.add_edge(previous, name)
            previous = name
        graph.add_edge(previous, END)
        return graph.compile()

    def _log(self, state, node, sources=None):
        task = self.repository.get_task(state["task_id"])
        safe_sources = [{k: s[k] for k in ("document_id", "chunk_id", "page_number", "section", "url") if k in s}
                        for s in sources or []]
        self.repository.add_run(state["task_id"], node, self.model_factory.model_name(task.task_type), safe_sources)

    def run(self, task_id: str, task_type: str, input_data: dict) -> dict:
        graph = {"market_research": self.market_graph, "tender_generation": self.tender_graph,
                 "compliance_review": self.compliance_graph}.get(task_type)
        if graph is None:
            raise ValueError(f"不支持的任务类型: {task_type}")
        result = graph.invoke({"task_id": task_id, "input": input_data})["result"]
        result["schema_version"] = 2
        result["parent_task_id"] = input_data.get("parent_task_id")
        if input_data.get("reviewer"):
            result["review"] = {"reviewer": input_data["reviewer"], "reason": input_data["review_reason"]}
        return result

    def _load_result(self, task_id, task_type):
        task = self.repository.get_task(task_id)
        if not task or task.task_type != task_type or task.status not in {"completed", "needs_review"} or not task.output_json:
            raise ValueError("来源任务不存在、类型不匹配或尚未产生可用结果")
        return json.loads(task.output_json)

    def _document_ids(self, data, inherited=()):
        ids = list(inherited) + data.get("document_ids", [])
        for product in data.get("candidate_products", []):
            ids.extend(product.get("source_document_ids", []))
            ids.extend(ref["document_id"] for f in product.get("facts", [])
                       for ref in f.get("evidence", []) if ref.get("document_id"))
        return list(dict.fromkeys(ids))

    def _document_issues(self, ids):
        return [review_item(f"{doc.filename} 含未解析扫描页，补充 OCR 后需重新提取。", "文档解析", "high")
                for doc_id in ids if (doc := self.repository.get_document(doc_id)) and doc.status != "parsed"]

    def _knowledge(self, requirement: dict, data: dict | None = None) -> tuple[list[dict], dict]:
        """Retrieve curated material per requirement; failures never break the workflow."""
        data = data or {}
        settings = self.model_factory.settings
        if not self.knowledge_base or not settings.knowledge_base_enabled:
            return [], {"enabled": False, "chunks": 0, "coverage": {}}
        if data.get("use_knowledge_base") is False:
            return [], {"enabled": False, "chunks": 0, "coverage": {}, "reason": "本次任务已关闭知识库"}
        limit = data.get("knowledge_top_k") or settings.knowledge_max_chunks
        try:
            chunks = list(self.knowledge_base.retrieve(requirement, limit=limit))
            forced = self._forced_knowledge_chunks(data.get("knowledge_entry_ids") or [])
        except Exception as exc:  # a broken index must not fail the research task
            return [], {"enabled": True, "chunks": 0, "coverage": {},
                        "error": type(exc).__name__}
        seen = {chunk["chunk_id"] for chunk in forced}
        chunks = forced + [chunk for chunk in chunks if chunk["chunk_id"] not in seen]
        models = requirement.get("comparison_models") or []
        for chunk in chunks:
            matched = [model for model in models
                       if self.market_researcher._page_mentions_model(chunk, model)]
            chunk["target_model"] = matched[0] if len(matched) == 1 else None
        summary = {
            "enabled": True, "chunks": len(chunks),
            "documents": len({chunk["document_id"] for chunk in chunks}),
            "forced_entries": len(data.get("knowledge_entry_ids") or []),
            "titles": list(dict.fromkeys(chunk["filename"] for chunk in chunks))[:8],
            "coverage": self.knowledge_base.coverage(requirement, chunks),
        }
        return chunks, summary

    def _forced_knowledge_chunks(self, entry_ids: list[str]) -> list[dict]:
        """Material the user pinned for this task is always part of the evidence context."""
        chunks: list[dict] = []
        for entry_id in entry_ids[:20]:
            entry = self.repository.get_knowledge_entry(entry_id)
            if not entry:
                continue
            for chunk in self.repository.get_document_chunks(entry.document_id):
                if chunk.section and str(chunk.section).startswith("未解析"):
                    continue
                chunks.append({
                    "document_id": chunk.document_id, "chunk_id": chunk.id, "section": chunk.section,
                    "page_number": chunk.page_number, "content": chunk.content, "score": 0.0,
                    "matched_terms": [], "filename": entry.title, "title": entry.title,
                    "category": entry.category, "vendor": entry.vendor,
                    "product_model": entry.product_model, "tags": entry.tags,
                    "knowledge_entry_id": entry.id, "source": "knowledge_base",
                    "source_type": "knowledge_base", "forced": True,
                })
                if len(chunks) >= 24:
                    return chunks
        return chunks

    def _apply_knowledge_facts(self, products: list[dict], requirement: dict,
                               sources: list[dict]) -> None:
        """Attach unambiguous curated facts (certificate, design lifespan) to matching rows."""
        if not self.knowledge_base or not sources:
            return
        try:
            facts = self.knowledge_base.facts(requirement, sources)
        except Exception:
            return
        for fact in facts:
            label = fact.get("model")
            if not label and len(products) != 1:
                # 无法归到具体型号的院内事实不能挂到每一行，否则会把别家厂商的注册证挂错。
                continue
            for product in products:
                if label and not self._same_model(product, label):
                    continue
                if any(item.get("name") == fact["name"] and item.get("evidence")
                       for item in product.get("facts", [])):
                    continue
                product.setdefault("facts", []).append(
                    {key: value for key, value in fact.items() if key != "model"})

    def _same_model(self, product: dict, label: str) -> bool:
        candidates = [product.get("requested_model") or "", product.get("product_name") or "",
                      f"{product.get('vendor_name') or ''} {product.get('product_name') or ''}".strip()]
        return any(candidate and self.market_researcher._matches_requested_model(candidate, [label])
                   for candidate in candidates)

    def _apply_historical_price_reference(self, products: list[dict],
                                         transactions: list[dict]) -> list[dict]:
        """厂商实时报价难以获取：无当前报价时用最近一笔同型号中标单价兜底。

        兜底价仍然带公告原文与 URL，结果里以 ``price_source=historical_award`` 明确标注；
        人工复核录入的报价（``manual``）优先，不会被兜底价覆盖。
        """
        if not self.model_factory.settings.historical_price_as_reference:
            return products
        for product in products:
            current = [fact for fact in product.get("facts", [])
                       if fact.get("category") == "price"
                       and (fact.get("evidence") or fact.get("manual"))
                       and fact.get("value") not in (None, "")]
            if current:
                continue
            matched = [item for item in transactions
                       if item.get("transaction_price") and item.get("evidence")
                       and item.get("price_basis") == "unit_price"
                       and self.market_researcher._model_key(item.get("product_name", ""))
                       == self.market_researcher._model_key(product.get("product_name", ""))]
            if not matched:
                continue
            latest = max(matched, key=lambda item: str(item.get("announcement_date") or ""))
            product.setdefault("facts", []).append({
                "name": "价格", "value": float(latest["transaction_price"]), "unit": "CNY",
                "category": "price", "evidence": latest["evidence"],
                "price_source": "historical_award",
                "price_note": "历史中标单价 · "
                              f"{latest.get('announcement_date') or '日期未标注'} · "
                              f"{latest.get('purchaser') or '采购单位未标注'}",
            })
        return products

    def _market_nodes(self):
        def structure(state):
            data = state["input"]
            snapshot = data.get("_review_snapshot")
            requirement = snapshot.get("requirement") if snapshot else data.get("requirement")
            if not requirement:
                parsed = self.models.structured(
                    "market_research", "把用户采购需求转为结构化字段。不得添加用户未提供的要求。",
                    {"query": data["query"]}, RequirementSpec,
                )
                requirement = parsed.model_dump(mode="json") if parsed else {
                    "title": data["query"][:200], "functions": [], "indicators": [], "service_requirements": [],
                }
            requirement = normalize_requirement(requirement)
            ids = self._document_ids(data, (snapshot or {}).get("document_ids", []))
            sources = self.evidence.sources(ids)
            knowledge_sources, knowledge_base = self._knowledge(requirement, data)
            self._log(state, "structure_requirements", sources)
            return {"requirement": requirement, "document_ids": ids, "sources": sources,
                    "knowledge_sources": knowledge_sources, "knowledge_base": knowledge_base}

        def research(state):
            snapshot = state["input"].get("_review_snapshot")
            knowledge_sources = state.get("knowledge_sources", [])
            if snapshot:
                result = {**snapshot.get("web_research", {}), "products": [],
                          "historical_transactions": snapshot.get("historical_transactions", []),
                          "market_analysis": snapshot.get("market_analysis", []),
                          "evidence_sources": snapshot.get("source_snapshots", []) + knowledge_sources}
                new_ids = state["input"].get("document_ids", [])
                new_sources = [s for s in state["sources"] if s.get("document_id") in new_ids]
                if (new_sources or knowledge_sources) and self.model_factory.settings.llm_mode != "mock":
                    result["products"] = self.market_researcher.research(
                        state["requirement"], new_sources, search_web=False,
                        knowledge_sources=knowledge_sources).get("products", [])
            else:
                result = self.market_researcher.research(
                    state["requirement"], state["sources"], knowledge_sources=knowledge_sources)
            self._log(state, "search_and_extract_evidence", result.get("sources", []))
            return {"research": result, "sources": state["sources"] + result.get("evidence_sources", [])}

        def assess(state):
            data = state["input"]
            old = data.get("_review_snapshot", {}).get("candidate_products", [])
            products = merge_products(old, state["research"].get("products", []))
            products = replace_reviewed_products(products, data.get("candidate_products", []))
            models = state["requirement"].get("comparison_models", [])
            if models:
                products = [canonical for p in products
                            if (canonical := self.market_researcher.canonical_product(p, models))]
                products = merge_products(products)
                for model_name in models:
                    if any(self.market_researcher._matches_requested_model(p["product_name"], [model_name])
                           for p in products):
                        continue
                    vendor, product_name = split_model_label(model_name)
                    vendor = vendor or "待核验厂商"
                    product_name = product_name or model_name.strip()
                    products.append({"vendor_name": vendor, "product_name": product_name,
                                     "facts": [], "source_document_ids": [],
                                     "requested_model": model_name})
            identity_transactions = (state["research"].get("historical_transactions", []) +
                                     self.market_researcher._announcement_transactions(
                                         state["sources"], models))
            for transaction in identity_transactions:
                vendor = transaction.get("vendor_name")
                if not vendor or not transaction.get("evidence"):
                    continue
                for product in products:
                    if (re.sub(r"[^\w]", "", product["product_name"]).casefold() !=
                            re.sub(r"[^\w]", "", transaction["product_name"]).casefold()
                            or re.sub(r"\s+", "", product["vendor_name"]).casefold() !=
                            re.sub(r"\s+", "", vendor).casefold()):
                        continue
                    product.setdefault("facts", []).append({
                        "name": "成交公告厂商型号", "value": f"{vendor} {transaction['product_name']}",
                        "category": "identity", "evidence": transaction["evidence"],
                    })
            self.market_researcher.attach_registration_facts(products, state["sources"])
            self._apply_knowledge_facts(products, state["requirement"], state.get("knowledge_sources", []))
            products = self._apply_historical_price_reference(products, identity_transactions)
            products = self.evidence.products(products, state["sources"])
            products = assess_products(products, state["requirement"], data.get("scoring_criteria", []), data["weights"])
            self._log(state, "verify_mandatory_indicators")
            return {"candidates": products}

        def report(state):
            products = score_products(state["candidates"], state["input"]["weights"])
            top = distinct_top_three(products)
            issues = self._document_issues(state["document_ids"])
            failed_channels = sorted({
                error for error in state["research"].get("errors", [])
                if any(token in error for token in ("HTTPStatusError", "PermissionDenied",
                                                    "APIConnection", "APITimeout", "AuthenticationError"))
            })
            if failed_channels:
                issues.append(review_item(
                    "联网检索或模型抽取通道异常（" + "；".join(failed_channels[:2]) +
                    "），本次结果主要依赖院内资料。请检查模型额度与网络后重新发起调研。",
                    "检索通道", "high"))
            excluded = [p for p in state["candidates"] if not p["ranking_eligible"]]
            for product in excluded:
                issues.append(review_item(f"{product['product_name']}：{product['review_reason'] or '缺少证据'}"))
            if len(top) < 3:
                issues.append(review_item("已核验合格厂商不足三家，需补充产品资料。", "厂商覆盖性", "high"))
            transactions = []
            transaction_candidates = (state["research"].get("historical_transactions", []) +
                                      self.market_researcher._announcement_transactions(
                                          state["sources"], state["requirement"].get("comparison_models", [])))
            seen_transactions = set()
            for transaction in transaction_candidates:
                models = state["requirement"].get("comparison_models", [])
                if models:
                    canonical = self.market_researcher.canonical_product(
                        {"product_name": transaction.get("product_name", ""),
                         "vendor_name": transaction.get("vendor_name") or ""}, models)
                    if canonical is None:
                        continue
                    transaction = {**transaction, "product_name": canonical["product_name"]}
                transaction_key = (self.market_researcher._model_key(transaction.get("product_name", "")),
                                   transaction.get("transaction_price"), transaction.get("source_url"))
                if transaction_key in seen_transactions:
                    continue
                refs = [v for r in transaction.get("evidence", []) if (v := self.evidence.validate(r, state["sources"]))]
                if refs:
                    seen_transactions.add(transaction_key)
                    transactions.append({**transaction, "evidence": refs, "verification_status": "source_supported"})
            for product in state["candidates"]:
                key = re.sub(r"[^\w]", "", product["product_name"]).casefold()
                product["historical_unit_prices"] = [
                    {"amount_cny": t["transaction_price"], "announcement_date": t.get("announcement_date"),
                     "purchaser": t.get("purchaser"), "evidence": t["evidence"]}
                    for t in transactions if t.get("price_basis") == "unit_price" and
                    t.get("transaction_price") and key == re.sub(r"[^\w]", "", t["product_name"]).casefold()
                ]
            analysis = []
            for claim in state["research"].get("market_analysis", []):
                try:
                    claim = MarketAnalysis.model_validate(claim).model_dump(mode="json")
                except ValueError:
                    continue
                refs = [v for r in claim["evidence"] if (v := self.evidence.validate(r, state["sources"]))]
                if refs:
                    models = state["requirement"].get("comparison_models", [])
                    if models:
                        canonical = self.market_researcher.canonical_product(
                            {"product_name": claim["product_name"], "vendor_name": ""}, models)
                        if canonical is None:
                            continue
                        claim["product_name"] = canonical["product_name"]
                    analysis.append({**claim, "evidence": refs})
            research = state["research"]
            self._log(state, "score_and_compile_market_report")
            return {"result": {
                "agent_type": "market_research", "status": "needs_review" if issues else "completed",
                "requirement": state["requirement"], "weights": state["input"]["weights"],
                "document_ids": state["document_ids"], "products": products, "top_three": top,
                "candidate_products": state["candidates"], "excluded_products": excluded,
                "candidate_comparison": [{"vendor_name": p["vendor_name"], "product_name": p["product_name"],
                                          "verification_status": p["verification_status"],
                                          "scoring_status": p["scoring_status"], "rank": next(
                                              (q["rank"] for q in products if q["vendor_name"] == p["vendor_name"]
                                               and q["product_name"] == p["product_name"]), None),
                                          "current_price_cny": p.get("price"),
                                          "price_source": p.get("price_source"),
                                          "price_note": p.get("price_note"),
                                          "historical_unit_prices": p["historical_unit_prices"],
                                          "review_reason": p["review_reason"]}
                                         for p in state["candidates"]],
                "parameter_comparison": [{"product_name": p["product_name"], "vendor_name": p["vendor_name"],
                                           "facts": p["facts"], "assessments": p["assessments"]} for p in state["candidates"]],
                "historical_transactions": transactions, "market_analysis": analysis,
                "market_analysis_missing": [] if analysis else ["产品定位、优劣势及市场占有率暂无可核验结论"],
                "evidence": [{k: v for k, v in s.items() if k != "content"} for s in state["sources"]]
                            + research.get("sources", []),
                "source_snapshots": [s for s in state["sources"] if s.get("url")],
                "knowledge_base": state.get("knowledge_base", {"enabled": False, "chunks": 0}),
                "web_research": {k: research[k] for k in ("mode", "search_queries", "conclusion", "errors",
                                                        "page_fetch", "model_search_coverage",
                                                        "field_search_coverage") if k in research},
                "summary": f"发现 {len(state['candidates'])} 个候选产品，{len(products)} 个可排名，覆盖 {len(top)} 家厂商。"
                           + ("暂无可核验成交记录；此项不自动作为淘汰条件。" if not transactions else ""),
                "review_items": issues, "disclaimer": "结果须经采购人复核，来源支持不代表已核实供应商承诺。",
            }}
        return [("structure", structure), ("research", research), ("assess", assess), ("report", report)]

    def _tender_nodes(self):
        def load(state):
            data = state["input"]
            previous = data.get("_review_snapshot", {})
            if not previous and data.get("market_research_task_id"):
                previous = self._load_result(data["market_research_task_id"], "market_research")
            elif not previous and data.get("comparison_task_id"):
                previous = self._load_result(data["comparison_task_id"], "tender_generation")
                for key in ("project_info", "evaluation_method", "configuration_requirements", "comparison_template_id", "procurement_template_id"):
                    if key not in data.get("_provided_fields", []):
                        data[key] = previous.get(key, data.get(key))
            requirement = normalize_requirement(data.get("requirement") or previous.get("requirement", {}))
            ids = self._document_ids(data, previous.get("document_ids", []))
            sources = self.evidence.sources(ids) + previous.get("source_snapshots", [])
            for name, suffix in (("comparison_template_id", ".xlsx"), ("procurement_template_id", ".docx")):
                if data.get(name):
                    doc = self.repository.get_document(data[name])
                    if not doc or Path(doc.filename).suffix.lower() != suffix:
                        raise ValueError(f"{name} 必须是已上传的 {suffix} 模板")
            self._log(state, "load_independent_or_upstream_inputs", sources)
            knowledge_sources, knowledge_base = self._knowledge(requirement, data)
            return {"previous": previous, "requirement": requirement, "sources": sources,
                    "document_ids": ids, "knowledge_sources": knowledge_sources,
                    "knowledge_base": knowledge_base}

        def extract(state):
            data = state["input"]
            previous = state["previous"]
            inherited = previous.get("candidate_products", previous.get("top_three", []))
            if previous.get("agent_type") == "market_research" and len(previous.get("top_three", [])) >= 3:
                inherited = previous["top_three"]
            products = replace_reviewed_products(inherited, data.get("candidate_products", []))
            fresh_ids = set(data.get("document_ids", []))
            sources = [s for s in state["sources"] if s.get("document_id") in fresh_ids]
            knowledge_sources = state.get("knowledge_sources", [])
            if (sources or knowledge_sources) and self.model_factory.settings.llm_mode != "mock":
                req = {**state["requirement"], "indicators": state["requirement"].get("indicators", []) + data.get("technical_criteria", []),
                       "configuration_requirements": data.get("configuration_requirements", [])}
                found = self.market_researcher.research(
                    req, sources, "tender_generation", search_web=False,
                    knowledge_sources=knowledge_sources)
                products = merge_products(products, found.get("products", []))
            self._apply_knowledge_facts(products, state["requirement"], knowledge_sources)
            products = self.evidence.products(products, state["sources"] + knowledge_sources)
            criteria = (data.get("technical_criteria", []) if data.get("_review_snapshot") or
                        "technical_criteria" in data.get("_provided_fields", []) else
                        previous.get("technical_criteria", data.get("technical_criteria", [])))
            criteria_generation_error = False
            if not criteria and products and self.model_factory.settings.llm_mode != "mock":
                template_sources = self.evidence.sources([data["comparison_template_id"]]) if data.get("comparison_template_id") else []
                try:
                    proposed = self.models.structured(
                        "tender_generation", "依据需求与已核验参数提出中立、可量化的技术评分条款。"
                        "不得依据品牌偏好反推门槛和目标分数。必达项与评分项分开，评分项总分等于 technical_points。"
                        "只用产品 facts 中已有的 name，模板仅作为结构参考。"
                        "运算符只允许 >=、<=、=、contains、range_contains；禁止 <、>、!=。",
                        {"requirement": state["requirement"], "products": products,
                         "technical_points": data["evaluation_method"]["technical_points"], "template": template_sources},
                        CriteriaOutput,
                    )
                except ValueError:
                    proposed = None
                if proposed:
                    criteria = [c.model_dump(mode="json") for c in proposed.criteria]
                else:
                    # 超时或结构不符都走这里：放弃自动评分条款，转人工制定，不让整单失败。
                    criteria_generation_error = True
            self._log(state, "extract_product_facts_and_criteria")
            return {"candidates": products, "criteria": criteria,
                    "criteria_generation_error": criteria_generation_error}

        def compare(state):
            data = state["input"]
            comparison = build_comparison(state["candidates"], state["requirement"], state["criteria"],
                                          data.get("configuration_requirements", []),
                                          data["evaluation_method"]["technical_points"])
            self._log(state, "verify_each_parameter_and_configuration")
            return {"comparison": comparison}

        def draft(state):
            data = state["input"]
            project = data.get("project_info", {})
            req = state["requirement"]
            sections = {
                "招标项目信息": {"项目名称": req.get("title"), "采购人": project.get("purchaser"),
                                 "使用部门": project.get("department"), "主管部门": project.get("managing_department"),
                                 "预算（元）": req.get("budget_max"), "最高限价（元）": project.get("ceiling_price"),
                                 "数量": project.get("quantity"), "采购方式": project.get("procurement_method")},
                "采购需求概况": req.get("functions", []),
                "投标人特定资格要求": project.get("eligibility_requirements") or ["待采购人确认"],
                "项目配置": data.get("configuration_requirements", []),
                "技术参数": [{k: v for k, v in row.items() if k != "responses"} for row in state["comparison"]["rows"]],
                "商务需求": {"服务要求": req.get("service_requirements", []), "质保（月）": project.get("warranty_months"),
                             "交货期限（天）": project.get("delivery_days"), "其他条款": project.get("business_terms", [])},
                "评分办法": {**data["evaluation_method"], "价格分公式": "最低有效投标报价 / 本投标报价 × 价格分值",
                             "技术评分": "按技术参数评分表逐项计算", "商务评分": project.get("business_scoring") or "待确认"},
                "合同格式": project.get("contract_terms") or ["待确认院内合同范本及适用条款。"],
            }
            findings = [f for f in scan_compliance(json.dumps(sections, ensure_ascii=False), 3)]
            notes = data.get("authoring_notes", "")
            if notes and any(w in notes for w in ("意向品牌", "优先品牌", "分差", "得38", "得 38", "目标分", "指定")):
                findings.append({"rule_id": "BRAND-TARGET", "category": "品牌导向", "severity": "high",
                                 "location": "编制说明", "original_text": notes,
                                 "explanation": "输入包含品牌或目标得分导向，未据此调整参数和分数。",
                                 "suggestion": "按实际需求确认中立指标，由人工审核参数必要性。"})
            self._log(state, "draft_template_sections_and_precheck")
            return {"sections": sections, "findings": findings}

        def report(state):
            data = state["input"]
            comparison = state["comparison"]
            issues = self._document_issues(state["document_ids"])
            if state.get("criteria_generation_error"):
                issues.append(review_item("模型未能产出技术评分条款（请求超时或结构校验未通过），已舍弃该建议；请人工制定评分细则。",
                                          "评分办法", "high"))
            coverage = comparison["coverage"]["vendor_count"]
            if coverage < 3:
                issues.append(review_item("全部必达参数及配置共同覆盖的已核验厂商不足三家。", "厂商覆盖性", "high"))
            if not comparison["scoring_complete"]:
                issues.append(review_item("技术评分项合计与技术总分不一致，请补充或修订逐项评分规则。", "评分办法", "high"))
            if any(row.get("max_score", 0) > 0 and any(r["status"] == "unknown" for r in row["responses"])
                   for row in comparison["rows"]):
                issues.append(review_item("部分评分项缺少可核验响应，当前分数仅为已有证据的小计，不能视为最终得分。", "评分证据"))
            if any(row.get("inferred") for row in comparison["rows"]):
                issues.append(review_item("部分参数阈值根据共同支持范围推导，需确认采购必要性。", "技术参数"))
            if data["mode"] != "comparison":
                project = data.get("project_info", {})
                missing = [k for k in ("purchaser", "department", "ceiling_price", "procurement_method", "warranty_months", "delivery_days")
                           if project.get(k) is None]
                if missing:
                    issues.append(review_item("采购需求待确认字段：" + "、".join(missing), "采购需求"))
                if not project.get("eligibility_requirements") or not project.get("contract_terms"):
                    issues.append(review_item("请确认资格条件及合同范本。", "采购需求"))
                if abs(sum(c["max_score"] for c in project.get("business_scoring", [])) -
                       data["evaluation_method"]["business_points"]) > 1e-6:
                    issues.append(review_item("商务评分细则未给出或分值合计不一致。", "评分办法", "high"))
                ceiling = project.get("ceiling_price")
                budget = state["requirement"].get("budget_max")
                if ceiling is not None and budget is not None and ceiling > budget:
                    issues.append(review_item("最高限价高于项目预算，需确认金额与口径。", "预算", "high"))
            issues.extend(review_item(f["suggestion"], f["category"], f["severity"]) for f in state["findings"])
            common = {r["name"]: r["target"] for r in comparison["rows"] if r.get("required") and
                      len({p["vendor_name"] for p in r["responses"] if p["status"] == "met"}) >= 3}
            self._log(state, "compile_comparison_and_procurement_draft")
            return {"result": {
                "agent_type": "tender_generation", "mode": data["mode"],
                "status": "needs_review" if issues else "completed", "requirement": state["requirement"],
                "document_ids": state["document_ids"], "source_market_task_id": data.get("market_research_task_id"),
                "source_comparison_task_id": data.get("comparison_task_id"),
                "comparison_template_id": data.get("comparison_template_id"),
                "procurement_template_id": data.get("procurement_template_id"),
                "candidate_products": state["candidates"], "top_three": distinct_top_three([
                    p for p in state["candidates"] if any(p["product_name"] == e["product_name"] and
                    p["vendor_name"] == e["vendor_name"] for e in comparison["coverage"]["eligible_products"])
                ]),
                "technical_criteria": state["criteria"], "comparison": comparison, "common_parameters": common,
                "project_info": data.get("project_info", {}),
                "configuration_requirements": data.get("configuration_requirements", []),
                "vendor_coverage_count": coverage, "evaluation_method": data["evaluation_method"],
                "source_snapshots": [s for s in state["sources"] if s.get("url")],
                "knowledge_base": state.get("knowledge_base", {"enabled": False, "chunks": 0}),
                "sections": state["sections"], "risk_findings": state["findings"], "review_items": issues,
                "draft_notice": "采购人侧草案，逐条证据及商务条件须经人工确认。",
            }}
        return [("load", load), ("extract", extract), ("compare", compare), ("draft", draft), ("report", report)]

    def _compliance_nodes(self):
        def parse(state):
            data = state["input"]
            previous = {}
            if data.get("generation_task_id"):
                previous = self._load_result(data["generation_task_id"], "tender_generation")
                sources = [{"section": title, "content": json.dumps(value, ensure_ascii=False)}
                           for title, value in previous.get("sections", {}).items()]
            else:
                sources = self.evidence.sources([data["document_id"]])
            if data.get("comparison_task_id"):
                previous = self._load_result(data["comparison_task_id"], "tender_generation")
            self._log(state, "parse_document_with_locations", sources)
            supporting = self.evidence.sources(data.get("document_ids", []))
            return {"sources": sources, "previous": previous, "supporting_sources": supporting}

        def check(state):
            findings = []
            for index, source in enumerate(state["sources"]):
                for finding in scan_compliance(source["content"], 3):
                    findings.append({**finding, "location": source.get("section", "正文") + "/" + finding["location"],
                                     "document_id": source.get("document_id"), "page_number": source.get("page_number"),
                                     "source_index": index})
            for start in range(0, len(state["sources"]), 8):
                batch = state["sources"][start:start + 8]
                parsed = self.models.structured(
                    "compliance_review", "检查条款中的限制性要求、评分、程序和合同风险。每个问题引用逐字原文，"
                    "source_index 为所给索引。只给风险提示，不编造法规条号。",
                    {"tender_sources": [{"source_index": start + i, **s} for i, s in enumerate(batch)],
                     "supporting_sources": state["supporting_sources"]}, SemanticOutput,
                )
                if parsed:
                    for item in parsed.findings:
                        if not start <= item.source_index < start + len(batch):
                            continue
                        source = state["sources"][item.source_index]
                        if item.original_text not in source["content"] or item.severity not in {"high", "medium", "low"}:
                            continue
                        findings.append({**item.model_dump(), "location": source.get("section"),
                                         "page_number": source.get("page_number"), "document_id": source.get("document_id"),
                                         "rule_id": "SEMANTIC", "basis": "语义风险提示，法规适用性待人工核验"})
            matrix = state["previous"].get("comparison", {})
            coverage = matrix.get("coverage", {}).get("vendor_count")
            findings.extend(scan_compliance("", coverage))
            for issue in state["previous"].get("review_items", []):
                if issue["category"] != "厂商覆盖性":
                    findings.append({"rule_id": "DRAFT-UNRESOLVED", "category": issue["category"],
                                     "severity": issue["severity"], "location": "关联草案",
                                     "original_text": issue["message"], "explanation": "上游草案仍有待确认项。",
                                     "suggestion": issue["message"]})
            if not matrix:
                findings.append({"rule_id": "COVERAGE-EVIDENCE", "category": "厂商覆盖性", "severity": "high",
                                 "location": "整体文件", "original_text": "无逐项覆盖证据表",
                                 "explanation": "手填厂商数量不能证明最终条款和配置均有三家响应。",
                                 "suggestion": "关联经核验的参数对比任务。"})
            if state["input"].get("document_id") and matrix:
                findings.append({"rule_id": "FINAL-DOCUMENT-MAPPING", "category": "版本一致性", "severity": "high",
                                 "location": "整体文件", "original_text": "人工上传的最终文件需与对比表逐项核对",
                                 "explanation": "关联的对比表并不能自动证明上传文件未改动参数。",
                                 "suggestion": "人工确认最终参数与覆盖表一致，或从已关联的生成任务发起检测。"})
            ids = [state["input"]["document_id"]] if state["input"].get("document_id") else []
            for issue in self._document_issues(ids):
                findings.append({"rule_id": "INCOMPLETE-PARSE", "category": issue["category"], "severity": "high",
                                 "location": "未解析页", "original_text": issue["message"],
                                 "explanation": "未解析内容不能得出完整检测结论", "suggestion": "完成 OCR 后重新检测。"})
            self._log(state, "rules_semantics_and_evidence_coverage")
            return {"findings": findings}

        def report(state):
            findings = list({(f["rule_id"], f.get("location"), f["original_text"]): f for f in state["findings"]}.values())
            for f in findings:
                f.setdefault("basis", "内部规则风险筛查，须结合适用制度核验")
            counts = {level: sum(f["severity"] == level for f in findings) for level in ("high", "medium", "low")}
            return {"result": {
                "agent_type": "compliance_review", "status": "needs_review" if findings else "completed",
                "summary": f"检测 {len(state['sources'])} 个文本片段，发现 {len(findings)} 项待复核风险。",
                "semantic_review_mode": "rules_only" if self.model_factory.settings.llm_mode == "mock" else "llm_and_rules",
                "vendor_coverage_count": state["previous"].get("comparison", {}).get("coverage", {}).get("vendor_count"),
                "risk_counts": counts, "findings": findings,
                "review_items": [review_item(f["suggestion"], f["category"], f["severity"]) for f in findings],
                "disclaimer": "检测为辅助意见，不替代最终审核。",
            }}
        return [("parse", parse), ("check", check), ("report", report)]
