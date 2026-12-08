from __future__ import annotations

import re
from copy import deepcopy
from typing import Any

from app.repositories.repository import Repository


def compact(value: str) -> str:
    return re.sub(r"\s+", "", value).casefold()


class EvidenceService:
    def __init__(self, repository: Repository):
        self.repository = repository

    def sources(self, document_ids: list[str]) -> list[dict[str, Any]]:
        sources = []
        for document_id in dict.fromkeys(document_ids):
            document = self.repository.get_document(document_id)
            if not document:
                raise ValueError(f"资料文档不存在: {document_id}")
            for chunk in self.repository.get_document_chunks(document_id):
                if chunk.section and chunk.section.startswith("未解析"):
                    continue
                sources.append({
                    "document_id": document_id, "filename": document.filename,
                    "chunk_id": chunk.id, "page_number": chunk.page_number,
                    "section": chunk.section, "content": chunk.content,
                })
        return sources

    def validate(self, reference: dict, sources: list[dict]) -> dict | None:
        quote = compact(reference.get("quote", ""))
        if not quote:
            return None
        for source in sources:
            if reference.get("document_id"):
                if reference["document_id"] != source.get("document_id"):
                    continue
                if reference.get("chunk_id") and reference["chunk_id"] != source.get("chunk_id"):
                    continue
                if reference.get("page_number") and reference["page_number"] != source.get("page_number"):
                    continue
                if reference.get("section") and reference["section"] != source.get("section"):
                    continue
            elif not reference.get("url") or reference["url"] != source.get("url"):
                continue
            if quote in compact(source.get("content", "")):
                return {**reference, **{k: source[k] for k in (
                    "document_id", "filename", "title", "chunk_id", "page_number", "section", "url"
                ) if k in source}}
        return None

    def products(self, products: list[dict], sources: list[dict]) -> list[dict]:
        result = []
        for product in products:
            item = deepcopy(product)
            facts = []
            for fact in item.get("facts", []):
                refs = [valid for ref in fact.get("evidence", [])
                        if (valid := self.validate(ref, sources))]
                facts.append({**fact, "evidence": refs,
                              "evidence_status": (
                                  "supported" if refs
                                  else "manual" if fact.get("manual")
                                  else "missing")})
            item["facts"] = facts
            identity_text = compact(" ".join(
                ref.get("quote", "") + " " + ref.get("filename", "") + " " + ref.get("title", "")
                for fact in facts for ref in fact["evidence"]
            ))
            item["identity_supported"] = (
                compact(item["product_name"]) in identity_text
                and compact(item["vendor_name"]) in identity_text
            )
            item["parameters"] = {fact["name"]: fact["value"] for fact in facts
                                  if (fact.get("evidence") or fact.get("manual"))
                                  and fact.get("value") is not None}
            result.append(item)
        return result


UNITS = {
    "年": ("month", 12), "year": ("month", 12), "years": ("month", 12),
    "月": ("month", 1), "个月": ("month", 1), "month": ("month", 1),
    "months": ("month", 1), "小时": ("minute", 60), "h": ("minute", 60),
    "分钟": ("minute", 1), "min": ("minute", 1),
    "cm": ("length", 10), "mm": ("length", 1), "m": ("length", 1000),
    "gb": ("storage", 1), "g": ("storage", 1), "tb": ("storage", 1000),
    "元": ("money", 1), "cny": ("money", 1), "万元": ("money", 10000),
    "mhz": ("frequency", 1), "khz": ("frequency", .001),
    "英寸": ("inch", 1), "inch": ("inch", 1), "inches": ("inch", 1),
}


def number(value: Any, unit: str | None = None) -> tuple[float, str] | None:
    if isinstance(value, bool):
        return None
    match = re.fullmatch(r"\s*([+-]?\d+(?:\.\d+)?)\s*([^\d]*)", str(value))
    if not match:
        return None
    parsed_unit = compact(unit or match[2])
    dimension, factor = UNITS.get(parsed_unit, (parsed_unit, 1))
    return float(match[1]) * factor, dimension


# 产地类别在需求里存的是 domestic / imported，人工复核只会写"国产/进口"。
ORIGIN_ALIASES = {"国产": "domestic", "国内": "domestic", "中国": "domestic",
                  "进口": "imported", "国外": "imported"}


def origin_key(value: Any) -> str:
    text = compact(str(value))
    return ORIGIN_ALIASES.get(text, text)


def compare(value: Any, operator: str, target: Any, value_unit=None, target_unit=None) -> bool | None:
    if value is None:
        return None
    if operator == "contains":
        return compact(str(target)) in compact(str(value))
    if operator == "range_contains":
        if not (isinstance(value, list) and isinstance(target, list) and len(value) == len(target) == 2):
            return None
        left = compare(value[0], "<=", target[0], value_unit, target_unit)
        right = compare(value[1], ">=", target[1], value_unit, target_unit)
        return None if left is None or right is None else left and right
    if isinstance(target, bool):
        return value == target if isinstance(value, bool) else None
    actual, expected = number(value, value_unit), number(target, target_unit)
    if actual and expected:
        if actual[1] != expected[1]:
            return None
        return {">=": actual[0] >= expected[0], "<=": actual[0] <= expected[0],
                "=": abs(actual[0] - expected[0]) < 1e-9}[operator]
    if operator == "=":
        return origin_key(value) == origin_key(target)
    return None


TRUE_WORDS = {"是", "有", "支持", "满足", "符合", "具备", "true", "yes", "y"}
FALSE_WORDS = {"否", "无", "没有", "不支持", "不满足", "不符合", "不具备", "false", "no", "n"}


def manual_state(fact: dict) -> bool | None:
    """人工录入的取值本身就是复核结论：非空即已提供，否定词才算不满足。

    "明确质保期限"这类要求只关心"有没有明确取值"，复核人填"3 年"就该判满足；
    若按布尔严格比较，"3 年"会被判成 unknown，人工填了等于白填。
    """
    value = fact.get("value")
    if isinstance(value, bool):
        return value
    text = str(value if value is not None else "").strip().casefold()
    if not text:
        return None
    if text in FALSE_WORDS:
        return False
    if text in TRUE_WORDS:
        return True
    return True


def evaluate(product: dict, criterion: dict) -> dict:
    # 人工复核录入的取值（manual）没有原文可定位，但由复核人留痕背书，可参与判定。
    facts = [fact for fact in product.get("facts", []) if
             compact(fact["name"]) == compact(criterion["name"])
             and (fact.get("evidence") or fact.get("manual"))]
    # 人工录入即最终结论：不参与"原文互相冲突"的比较，否则补值后反而判成冲突。
    manual_facts = [fact for fact in facts if fact.get("manual")]
    if manual_facts:
        facts = manual_facts
    states = [
        manual_state(fact) if fact.get("manual")
        else compare(fact["value"], criterion["operator"], criterion["target"],
                     fact.get("unit"), criterion.get("unit"))
        for fact in facts
    ]
    canonical_values = [number(f["value"], f.get("unit")) or (str(f["value"]), f.get("unit")) for f in facts]
    conflicting = len(set(canonical_values)) > 1
    status = "unknown"
    if states and not conflicting and all(v is True for v in states):
        status = "met"
    elif states and not conflicting and all(v is False for v in states):
        status = "not_met"
    score = criterion.get("max_score", 0) if status == "met" else 0
    if criterion.get("bands"):
        scores = [band["score"] for band in criterion["bands"] if facts and not conflicting and
                  compare(facts[0]["value"], band["operator"], band["target"],
                          facts[0].get("unit"), criterion.get("unit")) is True]
        score = max(scores, default=0)
    reason = ""
    if conflicting:
        reason = "同一要求存在互相矛盾的取值，需人工裁定"
    elif status == "unknown":
        if not facts:
            reason = f"资料中未找到「{criterion['name']}」的可核验原文"
        elif all(fact.get("value") in (None, "") for fact in facts):
            reason = "取值为空，需补充具体内容"
        else:
            reason = "取值与要求口径不同，无法直接比较"
    return {
        "name": criterion["name"], "status": status,
        "value": facts[0]["value"] if facts and not conflicting else None,
        "unit": facts[0].get("unit") if facts else None,
        "evidence": [ref for f in facts for ref in f["evidence"]],
        "reason": reason,
        "score": score,
    }


def requirement_criteria(requirement: dict) -> list[dict]:
    rows = [{**i, "category": "technical", "max_score": 1}
            for i in requirement.get("indicators", [])]
    for category, key in (("technical", "functions"), ("service", "service_requirements")):
        for name in requirement.get(key, []):
            if name not in {r["name"] for r in rows}:
                rows.append({"name": name, "operator": "=", "target": True,
                             "required": True, "category": category, "max_score": 1})
    origin = requirement.get("search_filters", {}).get("origin", "any")
    if origin != "any":
        rows.append({"name": "产地类别", "operator": "=", "target": origin,
                     "required": True, "category": "technical", "max_score": 0})
    return rows


def assess_products(products: list[dict], requirement: dict, criteria: list[dict], weights: dict) -> list[dict]:
    required = requirement_criteria(requirement)
    # User scoring rules cannot replace the procurement's mandatory requirements.
    checks = required + [c for c in criteria if c not in required]
    result = []
    for product in products:
        item = deepcopy(product)
        assessments = [{**evaluate(item, c), "required": c.get("required", False),
                        "category": c.get("category", "technical"),
                        # 前端据此把布尔型要求渲染成"是/否"，避免人工填成年限文本后无法判定。
                        "target": c.get("target"), "operator": c.get("operator"),
                        # 显式给出判定类型，旧任务没有 target 时前端也能正确渲染控件。
                        "kind": ("boolean" if c.get("target") is True and c.get("operator") == "="
                                 else "value")}
                       for c in checks]
        prices = [f for f in item.get("facts", [])
                  if f.get("category") == "price" and (f.get("evidence") or f.get("manual"))]
        amounts = [number(f.get("value"), f.get("unit") or "CNY") for f in prices]
        amounts = [a[0] for a in amounts if a and a[1] == "money" and a[0] > 0]
        price = amounts[0] if amounts and len(set(amounts)) == 1 else None
        item["price"] = price
        item["price_source"] = (
            next((f.get("price_source") for f in prices if f.get("price_source")),
                 "manual" if any(f.get("manual") for f in prices) else "current_quote")
            if price is not None else None
        )
        item["price_note"] = next(
            (f.get("price_note") for f in prices if f.get("price_note")), None) if price is not None else None
        budget = requirement.get("budget_max")
        if price is None and (budget is not None or weights.get("price", 0) > 0):
            assessments.append({"name": "价格", "required": True, "status": "unknown",
                                "reason": "缺少一致且有证据的参考价格", "evidence": []})
        elif budget is not None and price > budget:
            assessments.append({"name": "预算", "required": True, "status": "not_met",
                                "reason": "参考价格超过预算上限", "evidence": []})
        hard_states = [a["status"] for a in assessments if a["required"]]
        if not item.get("identity_supported"):
            assessments.append({"name": "厂商及型号", "required": True, "status": "unknown",
                                "reason": "来源原文或文件名未同时佐证厂商和型号", "evidence": []})
            hard_states.append("unknown")
        state = "not_met" if "not_met" in hard_states else "unknown" if "unknown" in hard_states else "met"
        item.update(verification_status=state, meets_required=state == "met", assessments=assessments)
        item["review_reason"] = "；".join(f"{a['name']}：{a.get('reason') or a['status']}"
                                        for a in assessments if a["status"] != "met")
        scoring_missing = []
        for category, field in (("technical", "performance_score"), ("service", "service_score")):
            group = [c for c in (criteria or required) if c.get("category", "technical") == category]
            total = sum(c.get("max_score", 0) for c in group)
            earned = sum(evaluate(item, c)["score"] for c in group)
            item[field] = round(earned / total * 100, 2) if total else 0
            weight = weights.get("performance" if category == "technical" else "service", 0)
            # 该类别没有任何可用分值（例如需求里没写服务条款）时无法区分产品，
            # 不能因为"空组"就永远判定评分不完整，否则这类需求永远排不出名次。
            if weight > 0 and total and any(evaluate(item, c)["status"] == "unknown" for c in group):
                scoring_missing.append(category)
        item["scoring_status"] = "incomplete" if scoring_missing else "complete"
        item["ranking_eligible"] = item["meets_required"] and not scoring_missing
        if scoring_missing:
            item["review_reason"] += "；缺少评分规则或评分证据：" + "、".join(scoring_missing)
        result.append(item)
    return result
