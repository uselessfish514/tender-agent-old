from __future__ import annotations

from copy import deepcopy

from app.services.evidence import compact, evaluate, number, requirement_criteria


def normalize_requirement(requirement: dict) -> dict:
    result = deepcopy(requirement)
    if result.get("budget_unit") == "ten_thousand_CNY":
        for key in ("budget_min", "budget_max"):
            if result.get(key) is not None:
                result[key] *= 10000
    result["budget_unit"] = "CNY"
    return result


def merge_products(*groups: list[dict]) -> list[dict]:
    merged = {}
    for group in groups:
        for item in group:
            key = (compact(item["vendor_name"]), compact(item["product_name"]))
            if key not in merged:
                merged[key] = deepcopy(item)
            else:
                for fact in item.get("facts", []):
                    if fact not in merged[key].setdefault("facts", []):
                        merged[key]["facts"].append(deepcopy(fact))
    return list(merged.values())


def replace_reviewed_products(original: list[dict], updates: list[dict]) -> list[dict]:
    products = {(compact(p["vendor_name"]), compact(p["product_name"])): deepcopy(p) for p in original}
    for product in updates:
        key = (compact(product["vendor_name"]), compact(product["product_name"]))
        old = products.get(key, {})
        replaced_names = {compact(f["name"]) for f in product.get("facts", [])}
        facts = [f for f in old.get("facts", []) if compact(f["name"]) not in replaced_names]
        products[key] = {**old, **product, "facts": facts + product.get("facts", [])}
    return list(products.values())


def distinct_top_three(products: list[dict]) -> list[dict]:
    result, seen = [], set()
    for product in products:
        vendor = compact(product["vendor_name"])
        if vendor not in seen:
            result.append(product)
            seen.add(vendor)
        if len(result) == 3:
            break
    return result


def build_comparison(products: list[dict], requirement: dict, requested: list[dict],
                     configuration: list[dict], technical_points: float) -> dict:
    mandatory = [{**c, "max_score": 0} for c in requirement_criteria(requirement)]
    criteria = deepcopy(requested)
    signatures = {(c["name"], c["operator"], str(c["target"])) for c in criteria if c.get("required")}
    criteria = [c for c in mandatory if (c["name"], c["operator"], str(c["target"])) not in signatures] + criteria
    if not criteria and products:
        # Derive an intersection from supported values, rather than exact-string equality.
        names = {f["name"] for f in products[0].get("facts", []) if f.get("category") == "technical"}
        for name in sorted(names):
            facts = [next((f for f in p.get("facts", []) if f["name"] == name and f.get("evidence")), None)
                     for p in products]
            if not all(facts):
                continue
            values = [number(f["value"], f.get("unit")) for f in facts]
            if all(values) and len({v[1] for v in values}) == 1:
                # Keep original units from the smallest normalized value.
                index = min(range(len(values)), key=lambda i: values[i][0])
                criteria.append({"name": name, "operator": ">=", "target": facts[index]["value"],
                                 "unit": facts[index].get("unit"), "required": True, "max_score": 0,
                                 "category": "technical", "inferred": True})
            elif len({str(f["value"]) for f in facts}) == 1:
                criteria.append({"name": name, "operator": "=", "target": facts[0]["value"],
                                 "required": True, "max_score": 0, "category": "technical", "inferred": True})
    rows = []
    for index, criterion in enumerate(criteria + [
        {**c, "required": True, "category": "configuration", "max_score": 0} for c in configuration
    ], 1):
        rows.append({**criterion, "criterion_id": f"PARAM-{index:03d}", "responses": [
            {"product_name": p["product_name"], "vendor_name": p["vendor_name"], **evaluate(p, criterion)}
            for p in products
        ]})
    required_rows = [r for r in rows if r.get("required")]
    eligible = []
    for index, product in enumerate(products):
        met = product.get("identity_supported", False) and bool(required_rows) and all(
            r["responses"][index]["status"] == "met" for r in required_rows
        )
        if met:
            eligible.append(product)
    vendors = sorted({compact(p["vendor_name"]) for p in eligible})
    totals = [{"product_name": p["product_name"], "vendor_name": p["vendor_name"],
               "technical_score": round(sum(r["responses"][i]["score"] for r in rows
                                            if r.get("category", "technical") == "technical"), 4),
               "unknown_count": sum(r["responses"][i]["status"] == "unknown" for r in rows)}
              for i, p in enumerate(products)]
    allocated = sum(c.get("max_score", 0) for c in criteria if c.get("category", "technical") == "technical")
    return {
        "rows": rows, "totals": totals, "technical_points": technical_points,
        "allocated_technical_points": allocated,
        "scoring_complete": abs(allocated - technical_points) < 1e-6,
        "coverage": {"vendor_count": len(vendors), "vendors": vendors,
                     "required_row_count": len(required_rows),
                     "eligible_products": [{"product_name": p["product_name"], "vendor_name": p["vendor_name"]}
                                           for p in eligible]},
    }
