from __future__ import annotations

from docx import Document

from app.services.tender_document import build_procurement_spec, write_procurement_docx


def sample_result() -> dict:
    rows = [
        {"name": "适用范围", "operator": "=", "target": "用于临床超声诊断检查", "unit": None,
         "required": True, "max_score": 0, "category": "technical", "responses": []},
        {"name": "原装平板式彩色显示器尺寸", "operator": ">=", "target": 20, "unit": "英寸",
         "required": True, "max_score": 0, "category": "technical", "responses": []},
        {"name": "具备AI智能识别教学功能", "operator": "=", "target": True, "unit": None,
         "required": False, "max_score": 4, "category": "technical",
         "bands": [{"operator": "=", "target": True, "score": 4}], "responses": []},
        {"name": "台车", "operator": ">=", "target": 1, "unit": "辆", "required": True,
         "max_score": 0, "category": "configuration", "responses": []},
    ]
    return {
        "agent_type": "tender_generation", "mode": "document",
        "requirement": {"title": "便携式彩超", "department": "重症医学科(南)", "unit": "台",
                        "functions": ["用于临床超声诊断检查。"], "budget_max": 498000, "country": "中国"},
        "project_info": {"purchaser": "江南大学附属医院", "department": "重症医学科(南)",
                         "managing_department": "医学工程科", "quantity": 1, "ceiling_price": 448000,
                         "procurement_method": "院内竞争性磋商", "warranty_months": 36, "delivery_days": 30,
                         "business_scoring": [{"name": "质保期", "max_score": 3,
                                               "standard": "原厂免费质保期3年为基准，每增加一年加1分。"}],
                         "contract_terms": ["按院内合同范本执行。"]},
        "evaluation_method": {"price_points": 40, "technical_points": 40, "business_points": 20},
        "comparison": {"rows": rows},
        "configuration_requirements": [{"name": "平板式彩色多普勒超声诊断仪主机", "operator": ">=",
                                        "target": 1, "unit": "台", "required": True},
                                       {"name": "台车", "operator": ">=", "target": 1, "unit": "辆",
                                        "required": True}],
        "sections": {},
        "review_items": [{"severity": "high", "category": "厂商覆盖性",
                          "message": "全部必达参数共同覆盖的已核验厂商不足三家。"}],
        "draft_notice": "草案，须经人工确认。",
    }


def test_spec_follows_hospital_procurement_layout():
    spec = build_procurement_spec(sample_result())
    text = "\n".join(str(block[1]) for block in spec if block[0] in {"title", "heading", "para", "small"})
    for marker in ("江南大学附属医院", "便携式彩超项目采购需求", "招标项目信息：", "1.项目使用部门：重症医学科(南)",
                   "3.项目预算：49.8万元/1台", "6.采购方式：", "☑竞争性磋商", "7.采购需求概况",
                   "8.合同履行期限：免费质保期至少3年", "投标人特定资格要求", "技术需求：项目配置、技术参数等",
                   "★项目配置（单套配置）：", "★备注：", "技术参数：", "★商务需求：", "有关说明",
                   "评分标准:", "（1）价格:40分", "（2）技术：40分", "（3）商务：20分", "合同格式："):
        assert marker in text, marker
    assert "★适用范围：用于临床超声诊断检查" in text
    assert "★原装平板式彩色显示器尺寸≥20英寸" in text
    assert "具备AI智能识别教学功能" in text
    assert "3.1质保期（3分）" in text


def test_docx_renders_configuration_and_scoring_tables(tmp_path):
    document = Document()
    write_procurement_docx(document, sample_result())
    path = tmp_path / "procurement.docx"
    document.save(path)
    loaded = Document(path)
    assert len(loaded.tables) == 2
    configuration, scoring = loaded.tables
    assert [cell.text for cell in configuration.rows[0].cells] == ["序号", "名称", "数量"]
    assert configuration.rows[1].cells[2].text == "1台"
    assert configuration.rows[2].cells[1].text == "台车"
    assert configuration.rows[2].cells[2].text == "1辆"
    assert scoring.rows[0].cells[0].text == "技术参数评分一览表"
    assert [cell.text for cell in scoring.rows[1].cells] == [
        "序号", "技术参数", "技术评分标准", "评分下限", "评分上限"]
    assert scoring.rows[2].cells[2].text == "必须满足，不满足即无效标书"


def test_template_clauses_are_reused_and_project_values_applied(tmp_path):
    template = Document()
    for line in ["投标人特定资格要求", "1.具备政府采购法第二十二条规定条件；",
                 "2.未被列入失信被执行人名单；", "3.具备特定条件：", "4.是否接受联合体投标：否",
                 "技术需求：项目配置、技术参数等", "★项目配置", "自动补药系统专用参数",
                 "★商务需求：", "1.维修保证：", "(1)原厂免费质保期≥ 5 年，以生产厂家出具证明为准。",
                 "2.交货时间：合同生效之日起90天内。", "有关说明",
                 "1.本次采购项目允许/拒绝进口产品参与。",
                 "评分标准:", "（4）政策性加分因素：2分", "合同格式："]:
        template.add_paragraph(line)
    source = tmp_path / "template.docx"
    template.save(source)

    result = sample_result()
    document = Document(source)
    texts = [p.text for p in document.paragraphs]
    for child in list(document.element.body):
        if child.tag.rsplit("}", 1)[-1] != "sectPr":
            document.element.body.remove(child)
    write_procurement_docx(document, result, texts)
    text = "\n".join(paragraph.text for paragraph in document.paragraphs)
    assert "原厂免费质保期≥ 3 年，以生产厂家出具证明为准。" in text
    assert "合同生效之日起30天内" in text
    assert "本次采购项目拒绝进口产品参与" in text
    assert "自动补药" not in text
    assert "具备政府采购法第二十二条规定条件；" in text
