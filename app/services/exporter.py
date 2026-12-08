from __future__ import annotations

import json
from copy import copy
from pathlib import Path
from xml.sax.saxutils import escape

from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfbase.pdfmetrics import registerFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

from app.services.market_workbook import write_market_workbook
from app.services.tender_document import write_procurement_docx, write_procurement_pdf


STATE_LABELS = {"met": "满足", "not_met": "不满足", "unknown": "待核验"}


def display(value):
    if value is None or value == "" or value == []:
        return "待确认"
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def section_lines(content):
    labels = {"price_points": "价格分", "technical_points": "技术分", "business_points": "商务分"}
    if isinstance(content, dict):
        for key, value in content.items():
            if key == "商务评分" and isinstance(value, list):
                yield "商务评分细则："
                for item in value:
                    yield f"{item['name']}（{item['max_score']}分）：{item['standard']}"
            else:
                yield f"{labels.get(key, key)}：{display(value)}"
    elif isinstance(content, list):
        yield from (display(item) for item in content)
    else:
        yield display(content)


def citations(refs):
    return "\n".join(
        f"{r.get('filename') or r.get('document_id') or r.get('url')} "
        f"{('第' + str(r['page_number']) + '页') if r.get('page_number') else r.get('section') or ''}：{r.get('quote', '')}"
        for r in refs
    ) or "待补证"


def criterion_text(row):
    return f"{'必达：' if row.get('required') else ''}{row['name']} {row.get('operator', '')} {display(row.get('target'))}{row.get('unit') or ''}"


def scoring_text(row):
    if row.get("bands"):
        return "；".join(f"{b['operator']} {display(b['target'])}{row.get('unit') or ''} 得 {b['score']} 分"
                        for b in row["bands"]) + "；取满足条件的最高档分值"
    return "必须满足" if row.get("required") else f"满足得{row.get('max_score', 0)}分，不满足不得分"


def report_blocks(result):
    blocks = []
    if result.get("summary"):
        blocks.append(("text", result["summary"]))
    if result["agent_type"] == "tender_generation" and result.get("mode") != "comparison":
        for title, content in result["sections"].items():
            blocks.append(("heading", title))
            if title in {"技术参数", "项目配置"}:
                blocks.extend(("text", criterion_text(row) + ("；" + scoring_text(row) if title == "技术参数" else ""))
                              for row in content)
                if not content:
                    blocks.append(("text", "待确认"))
            else:
                blocks.extend(("text", line) for line in section_lines(content))
    if result.get("comparison") and result.get("mode") == "comparison":
        blocks.append(("heading", "技术参数评分及证据"))
        for row in result["comparison"]["rows"]:
            blocks.append(("text", f"{criterion_text(row)}；分值 {row.get('max_score', 0)}"))
            for response in row["responses"]:
                blocks.append(("text", f"{response['vendor_name']} {response['product_name']}："
                               f"{display(response['value'])}；{STATE_LABELS[response['status']]}；得分 {response['score']}"))
                blocks.append(("text", citations(response["evidence"])))
        blocks.append(("text", f"同时满足全部必达参数及配置的厂商数：{result['vendor_coverage_count']}"))
    if result["agent_type"] == "market_research":
        blocks.append(("heading", "产品调研对比"))
        for row in result.get("candidate_comparison", []):
            history = "、".join(f"{p['amount_cny']:,.0f} 元（历史单价，仅供参考）"
                               for p in row.get("historical_unit_prices", [])) or "无可核验记录"
            blocks.append(("text", f"{row['vendor_name']} {row['product_name']}："
                           f"核验状态 {row['verification_status']}；当前报价 "
                           f"{display(row.get('current_price_cny'))}；历史单价 {history}；"
                           f"待补充 {row['review_reason']}"))
        blocks.append(("heading", "逐项参数与来源"))
        for p in result["candidate_products"]:
            blocks.append(("heading", f"{p['vendor_name']} {p['product_name']}"))
            for fact in p["facts"]:
                blocks.append(("text", f"{fact['name']}：{display(fact['value'])}{fact.get('unit') or ''}；{citations(fact['evidence'])}"))
        blocks.append(("heading", "历史采购案例"))
        for row in result["historical_transactions"]:
            blocks.append(("text", f"{row['product_name']}；{row.get('purchaser')}；{row.get('announcement_date')}；"
                           f"金额 {row.get('transaction_price')}；口径 {row.get('price_basis')}；{citations(row['evidence'])}"))
        if not result["historical_transactions"]:
            blocks.append(("text", "暂无可核验成交记录。"))
        blocks.append(("heading", "市场调研评价"))
        blocks.extend(("text", f"{r['product_name']} / {r['aspect']}：{r['statement']}；{citations(r['evidence'])}")
                      for r in result["market_analysis"])
        blocks.extend(("text", text) for text in result["market_analysis_missing"])
        if result.get("products"):
            blocks.append(("heading", "综合评分"))
            blocks.extend(("text", f"{p['rank']}. {p['vendor_name']} {p['product_name']}；"
                           f"参考价 {p['price']} 元；综合分 {p['total_score']}")
                          for p in result["products"])
    for finding in result.get("findings", []):
        blocks.append(("heading", f"{finding['severity']} / {finding['category']} / {finding['location']}"))
        blocks.extend(("text", display(finding.get(key))) for key in ("original_text", "basis", "explanation", "suggestion"))
    blocks.append(("heading", "待人工复核"))
    blocks.extend(("text", item["message"]) for item in result.get("review_items", []))
    return blocks


def _style_defaults(document, procurement: bool):
    font, size = ("宋体", 12) if procurement else ("Microsoft YaHei", 10.5)
    document.styles["Normal"].font.name = font
    document.styles["Normal"].font.size = Pt(size)
    rpr = document.styles["Normal"].element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.append(rfonts)
    rfonts.set(qn("w:eastAsia"), font)
    for name, heading_size in (("Title", 18), ("Heading 1", 13)):
        if name not in document.styles:
            style = document.styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
            style.base_style = document.styles["Normal"]
            style.font.name = font
            style.font.size = Pt(heading_size)
            style.font.bold = True


def _template_texts(path):
    if not path or Path(path).suffix.lower() != ".docx":
        return []
    try:
        return [p.text for p in Document(path).paragraphs]
    except Exception:  # noqa: BLE001 - 模板不可读时退回内置条款
        return []


class ArtifactExporter:
    def __init__(self, artifact_dir: Path, repository=None):
        self.artifact_dir = artifact_dir
        self.repository = repository

    def _template(self, result, key):
        doc = self.repository.get_document(result[key]) if self.repository and result.get(key) else None
        return doc.path if doc else None

    def export(self, task_id: str, title: str, result: dict) -> dict[str, Path]:
        folder = self.artifact_dir / task_id
        folder.mkdir(parents=True, exist_ok=True)
        paths = {kind: folder / f"{'result' if kind == 'json' else 'report'}.{kind}"
                 for kind in ("json", "docx", "pdf", "xlsx")}
        paths["json"].write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        if result["agent_type"] == "tender_generation":
            title = result["requirement"].get("title", "采购项目") + (
                "参数对比表" if result.get("mode") == "comparison" else "采购需求草案"
            )
        blocks = report_blocks(result)
        procurement = result["agent_type"] == "tender_generation" and result.get("mode") != "comparison"
        template = self._template(result, "procurement_template_id")
        self._docx(paths["docx"], title, blocks, template, result, procurement)
        if procurement:
            write_procurement_pdf(paths["pdf"], result, _template_texts(template))
        else:
            self._pdf(paths["pdf"], title, blocks)
        self._xlsx(paths["xlsx"], result, self._template(result, "comparison_template_id"))
        return paths

    @staticmethod
    def _docx(path, title, blocks, template, result, procurement=False):
        document = Document(template) if template else Document()
        template_texts = [p.text for p in document.paragraphs] if template else []
        if template:
            # Retain styles, page geometry and section settings, not another project's facts.
            for child in list(document.element.body):
                if child.tag.rsplit("}", 1)[-1] != "sectPr":
                    document.element.body.remove(child)
            for section in document.sections:
                for container in (section.header, section.footer):
                    for paragraph in container.paragraphs:
                        paragraph.text = ""
        _style_defaults(document, procurement)
        if procurement:
            write_procurement_docx(document, result, template_texts)
            document.save(path)
            return
        document.add_heading(title, level=0)
        document.add_paragraph("草案，须经人工核验后使用。")
        for kind, text in blocks:
            if kind == "heading":
                document.add_heading(text, level=1)
            else:
                document.add_paragraph(text)
        if result.get("comparison") and not procurement:
            ArtifactExporter._scoring_table(document, result["comparison"]["rows"])
            document.add_heading("项目配置清单", level=1)
            ArtifactExporter._configuration_table(document, result["sections"].get("项目配置", []))
        document.save(path)

    @staticmethod
    def _scoring_table(document, rows):
        document.add_heading("技术参数评分一览表", level=1)
        table = document.add_table(rows=1, cols=5)
        for cell, label in zip(table.rows[0].cells, ["序号", "技术参数", "评分标准", "最低分", "最高分"]):
            cell.text = label
        for index, row in enumerate(rows, 1):
            values = [str(index), criterion_text(row), scoring_text(row), "0", str(row.get("max_score", 0))]
            for cell, text in zip(table.add_row().cells, values):
                cell.text = text

    @staticmethod
    def _configuration_table(document, rows):
        table = document.add_table(rows=1, cols=3)
        for cell, label in zip(table.rows[0].cells, ["序号", "配置", "数量或要求"]):
            cell.text = label
        for index, row in enumerate(rows, 1):
            for cell, text in zip(table.add_row().cells, [str(index), row["name"], display(row["target"])]):
                cell.text = text

    @staticmethod
    def _pdf(path, title, blocks):
        registerFont(UnicodeCIDFont("STSong-Light"))
        styles = {
            "text": ParagraphStyle("body", fontName="STSong-Light", fontSize=9, leading=14, wordWrap="CJK"),
            "heading": ParagraphStyle("heading", fontName="STSong-Light", fontSize=12, leading=18, spaceBefore=12, wordWrap="CJK"),
        }
        story = [Paragraph(escape(title), styles["heading"]), Spacer(1, 10),
                 Paragraph("草案，须经人工核验后使用。", styles["text"])]
        for kind, text in blocks:
            story.extend([Paragraph(escape(text).replace("\n", "<br/>"), styles[kind]), Spacer(1, 4)])
        SimpleDocTemplate(str(path)).build(story)

    @staticmethod
    def _xlsx(path, result, template):
        if result["agent_type"] == "market_research":
            write_market_workbook(path, result)
            return
        workbook = load_workbook(template) if template else Workbook()
        sheet = workbook.active
        sheet.title = "参数对比"
        for other in list(workbook.worksheets):
            if other is not sheet:
                workbook.remove(other)
        style = copy(sheet["B3"]._style)
        for merged in list(sheet.merged_cells.ranges):
            sheet.unmerge_cells(str(merged))
        sheet.delete_rows(1, sheet.max_row)
        sheet._images.clear()
        sheet._charts.clear()
        if result.get("comparison"):
            products = result["candidate_products"]
            sheet.append(["序号", "招标参数", "评分标准", "分值"] +
                         [value for p in products for value in [p["vendor_name"] + " " + p["product_name"], "", ""]])
            sheet.append(["", "", "", ""] + [v for _ in products for v in ["参数及状态", "佐证来源", "得分"]])
            for i in range(len(products)):
                sheet.merge_cells(start_row=1, start_column=5 + i * 3, end_row=1, end_column=7 + i * 3)
            for i, row in enumerate(result["comparison"]["rows"], 1):
                values = [i, criterion_text(row), scoring_text(row),
                          row.get("max_score", 0)]
                for response in row["responses"]:
                    values.extend([f"{display(response['value'])} / {STATE_LABELS[response['status']]}",
                                   citations(response["evidence"]), response["score"] if response["status"] != "unknown" else "待核验"])
                sheet.append(values)
            sheet.append(["", "技术总分", "", result["comparison"]["technical_points"]] +
                         [v for p in result["comparison"]["totals"] for v in ["", "", p["technical_score"]]])
        else:
            sheet.title = "风险清单"
            sheet.append(["风险级别", "类别", "位置", "原文", "依据", "说明", "修改建议"])
            for f in result["findings"]:
                sheet.append([f["severity"], f["category"], f["location"], f["original_text"], f["basis"], f["explanation"], f["suggestion"]])
        review = workbook.create_sheet("待复核")
        review.append(["类别", "级别", "待确认事项"])
        for issue in result.get("review_items", []):
            review.append([issue["category"], issue["severity"], issue["message"]])
        for ws in workbook:
            ws.freeze_panes = "E3" if ws is sheet and result.get("comparison") else "A2"
            ws.sheet_view.showGridLines = False
            for row in ws:
                for cell in row:
                    if cell.__class__.__name__ == "MergedCell":
                        continue
                    if cell.row > 2 and style:
                        cell._style = copy(style)
                    if isinstance(cell.value, str) and cell.value.startswith(("=", "+", "-", "@")):
                        cell.value = "'" + cell.value
                    cell.alignment = Alignment(vertical="top", wrap_text=True)
                    cell.font = Font(name="Microsoft YaHei", size=10)
                    if cell.row == 1:
                        cell.fill = PatternFill("solid", fgColor="225B4C")
                        cell.font = Font(name="Microsoft YaHei", color="FFFFFF", bold=True, size=10)
            for column in range(1, ws.max_column + 1):
                ws.column_dimensions[get_column_letter(column)].width = 28 if column > 1 else 18
            ws.auto_filter.ref = ws.dimensions if ws.max_row > 1 and not ws.merged_cells.ranges else "A1"
            ws.sheet_properties.pageSetUpPr.fitToPage = True
            ws.page_setup.orientation = "landscape"
            ws.page_setup.paperSize = ws.PAPERSIZE_A3
            ws.page_setup.fitToWidth = 1
            ws.page_setup.fitToHeight = 0
        workbook.save(path)
