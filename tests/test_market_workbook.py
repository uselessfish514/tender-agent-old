from __future__ import annotations

from openpyxl import load_workbook

from app.services.market_workbook import TEMPLATE, write_market_workbook


def test_reference_style_summary_keeps_budget_history_and_region_separate(tmp_path):
    url = "https://www.ccgp.gov.cn/announcement"
    result = {
        "agent_type": "market_research",
        "requirement": {"title": "便携式彩超", "budget_max": 498000,
                        "sequence_number": 6, "department": "重症医学科(南)",
                        "country": "国产", "unit": "台", "quantity": 1,
                        "search_filters": {"regions": ["江苏", "浙江", "上海"]}},
        "candidate_products": [
            {"vendor_name": "迈瑞", "product_name": "TE9", "price": None, "facts": [{
                "name": "注册证号", "value": "粤械注准20212060876", "category": "identity",
                "evidence": [{"url": url, "quote": "注册证号：粤械注准20212060876"}],
            }]},
            {"vendor_name": "华声", "product_name": "Carnation", "price": None, "facts": []},
            {"vendor_name": "西门子", "product_name": "ACUSON Maple S", "price": None, "facts": []},
        ],
        "historical_transactions": [
            {"product_name": "TE9", "transaction_price": 398000, "price_basis": "unit_price",
             "announcement_date": "2025-06-01", "region": "浙江省", "purchaser": "温州市中医院",
             "evidence": [{"url": url, "quote": "TE9 单价 398000 元"}]},
            {"product_name": "Carnation", "transaction_price": 650000, "price_basis": "unit_price",
             "announcement_date": "2025-12-24", "region": "吉林省", "purchaser": "吉林大学第一医院",
             "evidence": [{"url": url, "quote": "Carnation 单价 650000 元"}]},
        ],
        "market_analysis": [], "products": [],
    }
    path = tmp_path / "report.xlsx"
    write_market_workbook(path, result)
    workbook = load_workbook(path, data_only=True)
    assert workbook.sheetnames == ["2026年度报名"]
    summary = workbook.worksheets[0]
    assert [summary.cell(1, col).value for col in range(1, 18)] == [
        "序号", "申请科室", "设备名称", "国别", "单位", "单价(万元)", "数量", "金额(万元)",
        "品牌", "型号", "注册证号", "设备厂家设计使用年限", "有无专机专用耗材/试剂",
        "是否为中小企业", "市场价格调研汇总", "江浙沪查询到的近三年最低价", "调研分析",
    ]
    assert summary.max_column == 17
    assert summary.max_row == 4
    assert summary["A2"].value == 6
    assert summary["B2"].value == "重症医学科(南)"
    assert summary["G2"].value == 1
    assert summary["H2"].value == 49.8
    assert summary["F2"].value == 49.8
    assert summary["O2"].value.startswith("1.2025年，温州市中医院，39.8万")
    assert "39.8万" in summary["P2"].value
    assert "65万" in summary["O3"].value
    assert "未查询到" in summary["P3"].value
    assert summary["K2"].value == "粤械注准20212060876"
    assert len(summary.merged_cells.ranges) == 8
    assert summary["K2"].comment and url in summary["K2"].comment.text
    assert summary["O3"].comment and url in summary["O3"].comment.text
    assert summary.freeze_panes == "D2"
    assert summary.column_dimensions["O"].width == 24.77734375
    assert summary["O2"].style_id == summary["O3"].style_id
    workbook.close()


def test_scoring_does_not_change_reference_comparison_layout(tmp_path):
    result = {"agent_type": "market_research", "requirement": {"title": "设备"},
              "candidate_products": [{"vendor_name": "厂商", "product_name": "型号", "facts": []}],
              "historical_transactions": [], "market_analysis": [],
              "products": [{"rank": 1, "vendor_name": "厂商", "product_name": "型号",
                            "score_breakdown": {"price": 80}, "performance_score": 90,
                            "service_score": 75, "total_score": 83}]}
    path = tmp_path / "report.xlsx"
    write_market_workbook(path, result)
    workbook = load_workbook(path, data_only=True)
    assert workbook.sheetnames == ["2026年度报名"]
    assert workbook.active["J2"].value == "型号"
    assert workbook.active["Q2"].value == "暂无可核验调研分析。"
    workbook.close()


def test_four_product_layout_matches_blank_reference_cell_styles(tmp_path):
    result = {"requirement": {"title": "便携式彩超"},
              "candidate_products": [{"vendor_name": name, "product_name": f"型号{i}", "facts": []}
                                     for i, name in enumerate(("甲", "乙", "丙", "丁"), 1)],
              "historical_transactions": [], "market_analysis": []}
    path = tmp_path / "report.xlsx"
    write_market_workbook(path, result)
    reference = load_workbook(TEMPLATE)
    generated = load_workbook(path)
    source, sheet = reference.active, generated.active
    assert source.title == sheet.title
    assert sorted(map(str, source.merged_cells.ranges)) == sorted(map(str, sheet.merged_cells.ranges))
    assert sheet.max_row == 5 and sheet.max_column == 17
    for row in range(1, 6):
        assert source.row_dimensions[row].height == sheet.row_dimensions[row].height
        for col in range(1, 18):
            assert source.cell(row, col)._style == sheet.cell(row, col)._style
    for col in "ABCDEFGHIJKLMNOPQ":
        assert source.column_dimensions[col].width == sheet.column_dimensions[col].width
    assert sheet["K5"].value == "待核验"
    assert sheet["O5"].value == "未查到该型号可核验价格记录。"
    reference.close()
    generated.close()
