# 案例驱动的后端接口说明

本次调整对应便携式彩超案例中的独立输入、逐项证据、评分、院内模板和人工复核需求。
所有路径以 `/api/v1` 开头。原三个任务接口不变，新增结果包含 `schema_version: 2`。
前端尚未接入新增输入，先通过 Swagger `/docs` 或 API 调用。

## 文档与证据

- `POST /documents` 上传 DOCX、PDF、XLSX，返回文档 ID。
- `GET /documents/{id}/chunks?offset=0&limit=100` 获取文本、chunk_id、章节及 PDF 页码或工作表行位置。
- `POST /documents/{id}/reparse` 在启用 OCR 后重新解析，返回新文档 ID；原文档与原引用保留。
- DOC：配置 `LIBREOFFICE_PATH` 后自动转换；未配置时返回 422 并提示在 Word 中另存为 DOCX。
- 扫描 PDF：配置 `OCR_ENABLED=true`、`TESSERACT_PATH`、`PDFTOPPM_PATH`、`OCR_LANGUAGE=chi_sim+eng`。
  需要本机安装 Tesseract、中文语言包和 Poppler。未启用或失败页标记“未解析/OCR”，
  文档状态为 `needs_ocr`；可解析内容保留，但任务提示材料不完整。
- DOCX 定位使用段落和表格行，不虚构页码。XLSX 保留表名、行号、单元格地址。
  读取公式文本而不计算公式；Excel 图片中的证据须另行上传可解析文本或 PDF。

产品数据新增 `facts`，每项包含 `name`、`value`、`unit`、`category` 和 `evidence`。
引用必须有原文 `quote`，以及一个已上传 `document_id` 或已取证网页 `url`。
可附 `chunk_id`、`page_number`、`section`，后端检查其与文本位置是否一致。
引用原文或文件名应包含厂商及型号，避免误用另一型号的数据。

```json
{
  "product_name": "测试型号A",
  "vendor_name": "测试厂商A",
  "facts": [{
    "name": "质保期", "value": 36, "unit": "月", "category": "service",
    "evidence": [{
      "document_id": "替换为文档ID",
      "chunk_id": 1,
      "quote": "替换为该位置的真实原文"
    }]
  }]
}
```

以上为字段示意，不是已核实的产品。`meets_required=true` 和手填性能/服务总分保留接收兼容，
但不再直接授权合格或评分。原文可定位表示“来源支持”，不等于已确认厂商履约能力；
事实的解释仍需复核人核验。

## Agent 1 市场调研

`POST /tasks/market-research` 接收 `query` 自然语言或 `requirement` 结构化需求。
真实模型可结构化自然语言；mock 不编造抽取结果。

```json
{
  "requirement": {
    "title": "便携式彩超",
    "comparison_models": ["迈瑞 TE9", "华声 Carnation", "西门子 ACUSON Maple S"],
    "budget_max": 49.8, "budget_unit": "ten_thousand_CNY",
    "search_filters": {
      "origin": "domestic", "regions": ["江苏", "浙江", "上海"],
      "hospital_level": "三甲", "date_from": "2023-01-01"
    },
    "indicators": [
      {"name": "显示屏尺寸", "operator": ">=", "target": 20, "unit": "英寸"},
      {"name": "质保期", "operator": ">=", "target": 12, "unit": "月"}
    ]
  },
  "document_ids": [], "candidate_products": [],
  "weights": {"price": 0.4, "performance": 0.4, "service": 0.2},
  "scoring_criteria": [
    {"name": "显示屏尺寸", "operator": ">=", "target": 20, "unit": "英寸",
     "category": "technical", "required": false, "max_score": 100},
    {"name": "质保期", "operator": ">=", "target": 12, "unit": "月",
     "category": "service", "required": false, "max_score": 100}
  ]
}
```

预算统一转换为人民币元。地区、医院等级及时间范围用于优先检索，
不将搜索命中视为已核实的地区、医院等级或成交事实；国产指产品产地，不以品牌名判断。
产品资料分批抽取，只接受带原文引用的事实、成交和评价。市场占有率无依据时明确留缺。
成交保留数量和价格口径，历史合同总价不能直接作为当前单机报价。

输出 `candidate_products` 保留全部候选，`assessments` 逐项区分 `met/not_met/unknown`。
`scoring_status` 和 `ranking_eligible` 表示评分依据是否完整。
`products` 为有效排名，`top_three` 来自不同厂商。
`historical_transactions`、`market_analysis` 带证据；`market_analysis_missing` 列明缺项。
缺历史成交本身不淘汰产品；缺必达或评分证据则保留待核验，避免把未知当作低分。
厂商不足三家或有未解决材料问题时为 `needs_review`，已有有效排名仍保留。

## Agent 2 对比与采购需求

`POST /tasks/tender-generation` 支持：

1. `market_research_task_id` 承接调研，已有三家有效排名时选前三家。
2. `comparison_task_id` 承接已有参数对比，继续生成采购需求。
3. 独立传 `requirement`、`document_ids` 和可选 `candidate_products`。

`mode` 为 `comparison/document/both`。
`comparison_template_id` 选择 XLSX 对比模板，`procurement_template_id` 选择 DOCX 院内模板。
模板不能同时放进产品证据 `document_ids`。

```json
{
  "mode": "both",
  "requirement": {"title": "便携式彩超", "budget_max": 498000},
  "document_ids": [], "candidate_products": [],
  "technical_criteria": [{
    "name": "续航时间", "operator": ">=", "target": 2, "unit": "h",
    "required": false, "max_score": 4,
    "bands": [
      {"operator": ">=", "target": 2, "score": 2},
      {"operator": ">=", "target": 3, "score": 3},
      {"operator": ">=", "target": 4, "score": 4}
    ]
  }],
  "configuration_requirements": [
    {"name": "高频线阵探头", "operator": ">=", "target": 1, "unit": "把"}
  ],
  "evaluation_method": {"price_points": 40, "technical_points": 40, "business_points": 20},
  "project_info": {
    "purchaser": "江南大学附属医院", "department": "重症医学科（南）",
    "quantity": 1, "ceiling_price": 448000, "warranty_months": 36, "delivery_days": 30
  }
}
```

示例只有一条 4 分规则，会提示未分配完 40 分，需补齐其余条款。
`bands` 取满足条件的最高档分值，不累加；频率区间用 `range_contains` 和两个数值数组。
未给评分规则时真实模型可以提出中立条款，mock 只对照已输入需求。
`project_info` 还支持 `procurement_method`、`eligibility_requirements`、`business_terms`、
`business_scoring`（每项 name、max_score、standard）和 `contract_terms`。
缺失的院内条件留待确认，不继承示例项目的金额、部门、资格及商务条件。

`comparison.rows` 输出逐项标准、各产品状态、原文来源及得分；
`comparison.totals` 输出技术分和未知项数量；
`comparison.coverage` 统计同时满足全部必达参数与配置的不同厂商。
每行分别有三家，但不是同三家满足全部行时，不判定三家覆盖。
同一厂商多型号不重复计数；厂商别名和关联关系仍需人工核验。

输出 XLSX 参数对比表、DOCX 采购需求草案、PDF、JSON。
DOCX 保留模板页面及样式，重建院内章节和表格，并非任意模板的逐像素复刻。
三家响应和证据保存在内部对比材料，采购需求正文不直接插入供应商对比数据。
品牌目标分和分差要求只形成审查提示，不据此反推参数。

## Agent 3 检测

`POST /tasks/compliance-review` 保留 `generation_task_id` 或 `document_id` 二选一。
上传文件可另关联 `comparison_task_id`。`vendor_coverage_count` 仅保留兼容，
手填数量不能替代逐项证据。人工上传的最终文件还需确认与关联对比表版本一致。
`document_ids` 可提供辅助材料，语义检查仅将其作为背景，不作为被检招标正文或三家覆盖证明。

全文分块执行规则与语义检查，不截断为前 12000 字。
`findings` 包含位置、页码、原文、等级、依据和建议。
法规尚未建立核验知识库，依据明确标记内部规则或语义提示，不虚构法规条号。
`semantic_review_mode=rules_only` 表示 mock 只验证规则，不等同真实模型审查。

## 人工复核

先 `GET /tasks/{task_id}/reviews` 获取复核项 ID 和历史，再上传补证、读取文本位置，
随后 `POST /tasks/{task_id}/reviews`：

```json
{
  "reviewer": "复核人姓名", "reason": "补充官方质保材料",
  "decisions": [{
    "review_item_id": "替换为复核项ID",
    "decision": "accepted", "reason": "已核对原文"
  }],
  "document_ids": ["替换为补证文档ID"],
  "candidate_products": []
}
```

`decision` 支持 `accepted/rejected/needs_evidence`。
同一厂商型号的补证按参数名替换旧事实，其余已核验事实保留；冲突证据不会自动通过。
招标复核还可补充 `project_info`、`technical_criteria`、`configuration_requirements`。
合规复核可提交意见和辅助材料；产品事实应在关联对比任务中补证，再发起新检测。
修改最终招标正文需重新上传并创建检测任务，不通过复核意见覆盖原文件。
返回新 `task_id`；旧结果及产物保留，新结果通过 `parent_task_id` 关联。
审核记录持久化到 `review_decisions`，单纯接受提示不会跳过必达项检查。
复核后的调研不重复联网搜索，只处理已有结果和新材料；扩大搜索范围应提交新调研任务。

## 升级与验证

- 复用 `ai-job-agent` 环境；本轮声明的 openpyxl 3.1.5 已存在，不升级核心包。
- 开发启动自动新增审计表，不删除历史任务。Alembic 新增 `0002_review_decisions`。
- 已迁移到 0001 的数据库可执行 `python -m alembic upgrade head`。
  对历史 create_all 建表、尚未纳入 Alembic 的开发库，不要重跑初始迁移；
  可用启动自动建表，正式纳管前先备份核对 schema。
- 自动化测试使用隔离数据库及 mock/fake 模型，不消耗真实 API Token。
- 本轮仅修改后端；旧页面只填参数字典和总分的输入不能绕过新证据判定。
- 2026-10-27：33 项 pytest 通过，Ruff 通过；实际 Uvicorn HTTP 冒烟验证了
  调研缺证 → 人工补证 → 三产品排名 → 采购需求 → 合规检测，12 个文件下载成功。
- 可复现命令：`python scripts/smoke_backend_v2.py`。使用随机本地端口和隔离数据目录，
  强制 mock、禁用联网，运行结束自动停止临时服务器。
