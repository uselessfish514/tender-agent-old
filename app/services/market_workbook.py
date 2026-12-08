"""Agent1's one-sheet procurement comparison, based on the supplied blank layout."""
from __future__ import annotations

import re
from copy import copy
from datetime import date, datetime, timedelta
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.comments import Comment


TEMPLATE = Path(__file__).resolve().parents[1] / "templates" / "market_research_reference_blank.xlsx"
REGIONS = ("江苏", "浙江", "上海", "南京", "苏州", "无锡", "常州", "南通", "扬州", "镇江",
           "盐城", "泰州", "宿迁", "徐州", "淮安", "连云港", "杭州", "宁波", "温州", "绍兴",
           "嘉兴", "湖州", "金华", "衢州", "舟山", "台州", "丽水")
MISSING = "待核验"


def _key(value: object) -> str:
    return re.sub(r"[^\w]", "", str(value or "")).casefold()


def _safe(value: object) -> object:
    return "'" + value if isinstance(value, str) and value.startswith(("=", "+", "-", "@")) else value


def _date(value: object) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    match = re.search(r"(20\d{2})[-年/.](\d{1,2})[-月/.](\d{1,2})", str(value or ""))
    if not match:
        return None
    try:
        return date(*(int(part) for part in match.groups()))
    except ValueError:
        return None


def _refs_comment(refs: list[dict]) -> Comment | None:
    notes = []
    for ref in refs:
        location = ref.get("url") or ref.get("filename") or ref.get("document_id")
        if location:
            notes.append(f"来源：{location}\n原文：{ref.get('quote', '')[:500]}")
    return Comment("\n\n".join(notes[:8]), "Agent1 证据来源") if notes else None


def _set(sheet, row: int, column: int, value: object, refs: list[dict] | None = None) -> None:
    cell = sheet.cell(row, column)
    cell.value = _safe(value)
    if refs:
        cell.comment = _refs_comment(refs)


def _fact(product: dict, *names: str) -> tuple[object, list[dict]]:
    for fact in product.get("facts", []):
        if fact.get("value") is None or not fact.get("evidence"):
            continue
        if any(name in _key(fact.get("name")) for name in names):
            return f"{fact['value']}{fact.get('unit') or ''}", fact["evidence"]
    return MISSING, []


def _transactions(result: dict, product: dict) -> list[dict]:
    return [item for item in result.get("historical_transactions", [])
            if _key(item.get("product_name")) == _key(product.get("product_name"))
            and item.get("transaction_price") and item.get("evidence")]


def _transaction_text(item: dict) -> str:
    when = _date(item.get("announcement_date"))
    year = f"{when.year}年，" if when else "日期待核，"
    purchaser = item.get("purchaser") or "采购单位待核"
    amount = f"{item['transaction_price'] / 10000:g}万"
    basis = "" if item.get("price_basis") == "unit_price" else "（成交金额，单价待核）"
    quotes = " ".join(ref.get("quote", "") for ref in item.get("evidence", []))
    warranty = re.search(r"(?:质保|保修)\s*(?:期|期限)?\s*[≥>=：:]?\s*(\d+(?:\.\d+)?)\s*年", quotes)
    warranty_text = f"，质保≥{warranty[1]}年" if warranty else ""
    return f"{year}{purchaser}，{amount}{basis}{warranty_text}。"


def _market_summary(result: dict, product: dict) -> tuple[str, list[dict]]:
    rows = sorted(_transactions(result, product),
                  key=lambda item: item.get("announcement_date") or "", reverse=True)
    lines = [f"{index}.{_transaction_text(item)}" for index, item in enumerate(rows, 1)]
    refs = [ref for item in rows for ref in item["evidence"]]
    price = product.get("price")
    price_facts = [fact for fact in product.get("facts", [])
                   if fact.get("category") == "price" and fact.get("evidence")]
    if price and price_facts:
        lines.append(f"当前公开参考价：{price / 10000:g}万（配置待核）。")
        refs.extend(price_facts[0]["evidence"])
    return "\n".join(lines) if lines else "未查到该型号可核验价格记录。", refs


def _regional_minimum(result: dict, product: dict) -> tuple[str, list[dict]]:
    end = date.today()
    start = end - timedelta(days=365 * 3 + 1)
    rows = [item for item in _transactions(result, product)
            if item.get("price_basis") == "unit_price"
            and (when := _date(item.get("announcement_date"))) and start <= when <= end
            and any(region in f"{item.get('region') or ''} {item.get('purchaser') or ''}" for region in REGIONS)]
    if not rows:
        return "未查询到该型号近三年江浙沪可核验成交记录。", []
    item = min(rows, key=lambda value: value["transaction_price"])
    note = _transaction_text(item)
    if not item.get("configuration_verified"):
        note += "（具体配置待核验）"
    return note, item["evidence"]


def _analysis(result: dict, product: dict) -> tuple[str, list[dict]]:
    rows = [item for item in result.get("market_analysis", [])
            if _key(item.get("product_name")) == _key(product.get("product_name"))
            and item.get("statement") and item.get("evidence")]
    if not rows:
        return "暂无可核验调研分析。", []
    return "\n".join(item["statement"] for item in rows), [ref for item in rows for ref in item["evidence"]]


def _prepare_rows(sheet, count: int) -> None:
    # Preserve the source's header, dimensions, print settings, fonts and borders.
    styles = {row: [copy(sheet.cell(row, col)._style) for col in range(1, 18)]
              for row in (2, 3, 5)}
    for merged in list(sheet.merged_cells.ranges):
        sheet.unmerge_cells(str(merged))
    sheet.delete_rows(2, 4)
    for index in range(count):
        row = index + 2
        style_row = 2 if index == 0 else 5 if index == count - 1 else 3
        for col, style in enumerate(styles[style_row], 1):
            sheet.cell(row, col)._style = copy(style)
        sheet.row_dimensions[row].height = 118.2
    for row in range(count + 2, 6):
        if row in sheet.row_dimensions:
            del sheet.row_dimensions[row]
    if count > 1:
        for col in range(1, 9):
            sheet.merge_cells(start_row=2, start_column=col, end_row=count + 1, end_column=col)
        for index in range(1, count):
            style_row = 5 if index == count - 1 else 3
            for col in range(1, 9):
                sheet.cell(index + 2, col)._style = copy(styles[style_row][col - 1])


def write_market_workbook(path: Path, result: dict) -> None:
    workbook = load_workbook(TEMPLATE)
    sheet = workbook.active
    requirement = result.get("requirement", {})
    products = result.get("candidate_products", [])
    _prepare_rows(sheet, max(1, len(products)))

    origin = {"domestic": "国产", "imported": "进口"}.get(
        requirement.get("search_filters", {}).get("origin"))
    quantity = requirement.get("quantity")
    unit_price = requirement.get("unit_price_ten_thousand")
    if unit_price is None and quantity in (None, 1) and requirement.get("budget_max") is not None:
        unit_price = requirement["budget_max"] / 10000
    total = requirement.get("total_amount_ten_thousand")
    if total is None and unit_price is not None and quantity is not None:
        total = round(unit_price * quantity, 4)
    for column, value in enumerate([
        requirement.get("sequence_number"), requirement.get("department"),
        requirement.get("title"), requirement.get("country") or origin,
        requirement.get("unit"), unit_price, quantity, total,
    ], 1):
        _set(sheet, 2, column, value)

    for index, product in enumerate(products, 2):
        _set(sheet, index, 9, product.get("vendor_name") or MISSING)
        _set(sheet, index, 10, product.get("product_name") or MISSING)
        for column, names in ((11, ("注册证号", "注册证编号")),
                              (12, ("设计使用年限", "使用年限")),
                              (13, ("专机专用耗材", "专机专用试剂")),
                              (14, ("中小企业",))):
            value, refs = _fact(product, *names)
            _set(sheet, index, column, "/" if column == 14 and value == MISSING else value, refs)
        for column, value_with_refs in ((15, _market_summary(result, product)),
                                        (16, _regional_minimum(result, product)),
                                        (17, _analysis(result, product))):
            _set(sheet, index, column, *value_with_refs)
    if not products:
        _set(sheet, 2, 9, "尚无可核验候选产品")
    workbook.save(path)
