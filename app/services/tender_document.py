"""院内《采购需求》排版：按参考案例（案例1 便携式彩超）的固定栏目输出草案。

结构顺序与参考文档一致：
    采购人 / 项目名称+采购需求（封面两行）
    招标项目信息：1~8
    投标人特定资格要求及相关资格、资信证明文件
    技术需求：★项目配置表 + ★备注 + 技术参数 + ★商务需求
    有关说明
    评分标准：价格 / 技术（含技术参数评分一览表） / 商务 / 政策性加分
    合同格式
若上传了院内模板，则优先复用模板中的资格条件、商务需求、有关说明与政策性加分原文，
只把质保期、交货期、进口口径等项目级数值替换成本项目取值。
"""

from __future__ import annotations

import re
from typing import Any, Sequence

from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfbase.pdfmetrics import registerFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from xml.sax.saxutils import escape

FONT = "宋体"
BODY_SIZE = Pt(12)
TABLE_SIZE = Pt(10.5)

SYMBOLS = {">=": "≥", "<=": "≤", "range_contains": "覆盖", "contains": "包含"}

DEFAULT_INTRO = (
    "投标人所投内容必须满足以下★要求，不得有负偏离，并如实地在《投标偏离表》中按招标文件中"
    "“项目配置”“技术参数”“商务需求”内容逐条标明满足与否，并对其真实性负责。技术条款必须在投标文件中"
    "提供技术支持资料（如产品说明书、彩页、相关检测报告、医疗器械产品技术要求、白皮书、手册、实物照片等），"
    "未提供技术支持资料、或提供的技术支持资料不能佐证偏离表内容的，评审时不予认可，★号指标不满足即无效标书。"
)

DEFAULT_REMARK = (
    "★备注：所配硬件和软件为投标机型最新版本，所有软件及功能模块须全部开放（含选配）。"
    "（提供相关承诺并盖章，格式自拟）"
)

DEFAULT_SME = (
    "(□法律法规和国家有关政策明确规定优先或者应当面向事业单位、社会组织等非企业主体采购的   "
    "□因确需使用不可替代的专利、专有技术，基础设施限制，或者提供特定公共服务等原因，只能从中小企业之外的供应商处采购的   "
    "☑按规定预留采购份额无法确保充分供应、充分竞争，或者存在可能影响采购目标实现的情形  "
    "□框架协议采购项目  □省级以上人民政府财政部门规定的其他情形）"
)

DEFAULT_QUALIFICATION = [
    "具备《中华人民共和国政府采购法》第二十二条规定的条件；",
    "未被“信用中国”网站（www.creditchina.gov.cn）列入失信执行人、重大税收违法案件当事人名单、"
    "政府采购严重违法失信行为记录名单；",
    "具备以下特定条件：按医疗设备常规资质要求。",
]

DEFAULT_BUSINESS = [
    "请注明是否使用格式范本：☑是       □否",
    "1.维修保证：",
    "(1)原厂免费质保期≥ 3 年，以生产厂家（所投产品若为国产产品，由原厂商出具；"
    "所投产品若为进口产品，可由该产品的国内总代理出具）出具免费维保证明原件为准。",
    "(2)在保质期内，故障发生后，要求供方在接报后  2  小时之内响应，  12  小时之内到达现场排除故障；"
    "须提供故障不能排除时的解决方案；免费质保期后，设备终身维修，维修只收配件费，"
    "供方必须以低于市场价的  80   ％优惠提供。（提供承诺书，格式自拟，须加盖投标人公章）",
    "2.交货时间：合同生效之日起30天内。",
    "3.验收标准：",
    "供方提供的商品必须符合我国最新颁布的与之相关的技术规范与标准，同时必须满足招标书中所列全部规格、型号、"
    "具体配置、技术条件及功能要求和供方承诺的其他指标；要求进口产品到货日期距仪器生产日期不超过一年，"
    "国产产品不超过半年（以铭牌或说明书确认）。",
    "4.货物到达需方地址至验收合格期间，由供方负责保管，若因保管不当造成的质量问题，供方应负责修理，"
    "同时有关费用由供方承担；货物经验收合格后即由需方负责保管，若因保管不当造成的质量问题，"
    "供方应负责修理，但有关费用由需方承担。",
    "5.交货条件：",
    "产品交货时，包装完整无破损，还必须提供以下材料：",
    "(1) 装箱单",
    "(2) 产品质检合格证明",
    "(3) 若为进口产品，供方需要提供进口商品检验检疫证明和报关单",
    "(4) 使用说明书及操作手册（电子版、纸质版同时提供）",
    "(5) 单价10万元以上的设备需提供设备操作、保养的视频资料",
    "6.运输及到货地点：由供方负责办理运输及装卸，直接送至需方指定地点，所有费用由供方承担。",
    "7.安装、调试及售后服务：供方负责本次采购设备的免费安装、调试(安装、调试过程所需耗品应由供方免费提供)，"
    "保证培训人员正常操作该设备的各种功能。供方提供设备操作规范张贴设备上，提供设备操作规范电子档交于医院。",
    "8.付款方式：",
    "合同签订后，货到现场安装、调试、培训、初步验收试运行3个月后30日内付款90%，"
    "试运行12个月后30日内正式验收合格后无息支付10%余款。"
    "（如果中标人为中小企业，按《保障中小企业款项支付条例》(国令第 802号)相关要求执行。）",
    "9.设备随机耗材（试剂）要求：投标供应商应列明能确保设备正常使用的，所需耗材（试剂）、"
    "易耗品及维修配件的清单及价格（格式自拟）；未列其中的，视为维保范围内包含的免费材料。",
    "10.具备数字化接口的设备应承诺免费开放该接口，由供应商配合与医院信息系统（HIS，RIS，PACS，LIS等）"
    "相连接并承担相应费用(提供承诺书，格式自拟，须加盖投标人公章)。",
    "11.具有汉字字库、中文支持的系统及中文文档的设备应免费提供该系统，暂不具备的应承诺如日后具备此系统后"
    "免费向用户提供（提供承诺书，格式自拟，须加盖投标人公章）。",
    "12.设备使用年限内（本次所投产品的年限为  ≥10年），生产厂家应承诺保证配件、耗材的供应；"
    "若因设备升级等原因导致配件、耗材价格提高，或已无法正常供应配件、耗材时，"
    "医院有权要求生产厂家按折旧后的价格将设备回购（承诺函附后）。",
    "13.供应商承担设备与医院设备实时监控系统相连的相关费用，达到医院实时监控要求。"
    "支持DICOM通信协议；或主机具备HDMI、DVI、SDI等主流视频输出口；或开放文件共享端口，"
    "支持任意一项或多项通信协议，如：smb、ssh、ftp、http。",
]

DEFAULT_NOTES = [
    "本次采购项目允许/拒绝进口产品参与。注:进口产品是指通过中国海关报关验放进中国境内且产自关境外的产品。",
    "本项目投标总报价包括所投产品及其配件、包装、运杂、安装调试及售后服务等从项目中标起到项目正式交付"
    "以及质保期内所发生的一切费用。",
    "本项目中有政府强制采购节能产品的，只能选择财政部、国家发展改革委公布的现行《节能产品政府采购清单》"
    "中的产品进行报价。",
    "投标单位必须根据本招标文件“第三章、项目技术要求和有关说明”中规定的技术配置分别对自己所投产品进行报价，"
    "并如实地在《投标偏离表》中逐条标明满足与否，并对其真实性负责，如有偏离请于《投标偏离表》中说明。",
    "本项目实施地点具体以合同书为准。中标方必须按采购人要求将设备送到指定地点(包括可能的分布范围)，"
    "并分地实施安装调试。",
    "投标人必须在满足招标文件要求的基础上进行报价，如有技术正偏离请另列表说明。",
]

DEFAULT_POLICY = [
    "（4）政策性加分因素：2分",
    "①依据财政部、发展改革委发布的《节能产品政府采购品目清单》和财政部、生态环境部发布的"
    "《环境标志产品政府采购品目清单》，投标产品为政府采购节能（政府强制采购节能产品除外）、"
    "环保产品分别加0.5分（投标时须提供所投产品由国家确定的认证机构出具的、处于有效期之内的"
    "节能产品认证证书复印件、环境标志产品认证证书复印件，否则不得分）。",
]

PRICE_STANDARD = [
    "以进入评标程序、满足招标文件要求且报价最低的投标报价为评标基准价（须未超过采购预算价），"
    "其价格分为满分。其他投标人的价格分统一按照下列公式计算：",
    "投标报价得分=（评标基准价/投标报价）×价格权重分(保留两位小数）",
]

TECH_STANDARD = [
    "技术参数符合性：★号指标不满足即无效标书；技术参数的不满足不得改变该产品的性能和使用。"
    "评分详见《技术参数评分一览表》。",
    "注：投标人必须如实地在《投标偏离表》中逐条标明满足与否，并对其真实性负责。技术条款必须在投标文件中"
    "提供技术支持资料（如产品说明书、彩页、相关检测报告、医疗器械产品技术要求、白皮书、手册、实物照片等），"
    "未提供技术支持资料、或提供的技术支持资料不能佐证偏离表内容的，评审时不予认可。",
]

INSIDE_METHODS = ["公开招标", "邀请招标", "竞争性谈判", "询价", "单一来源", "竞争性磋商", "议价", "遴选"]
GOV_METHODS = ["公开招标", "邀请招标", "竞争性谈判", "竞争性磋商", "单一来源"]


# ---------------------------------------------------------------- 取值与格式化

def num_text(value: Any) -> str:
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, (int, float)):
        return f"{value:g}"
    if isinstance(value, (list, tuple)):
        return "~".join(num_text(v) for v in value)
    return str(value)


def param_text(row: dict) -> str:
    """参考文档写法：★适用范围：用于临床超声诊断检查 / 最大扫描深度≥35cm。"""
    name = row.get("name") or "待确认参数"
    target, unit = row.get("target"), row.get("unit") or ""
    operator = row.get("operator") or ">="
    mark = "★" if row.get("required") else ""
    if isinstance(target, bool):
        if target:
            body = name if name.startswith(("具备", "支持", "可")) else f"{name}：具备"
        else:
            body = f"{name}：不具备"
    elif operator == "=" and isinstance(target, str):
        body = f"{name}：{target}"
    else:
        body = f"{name}{SYMBOLS.get(operator, '')}{num_text(target)}{unit}"
    return f"{mark}{body}"


def band_text(row: dict) -> str:
    if row.get("bands"):
        parts = [f"{SYMBOLS.get(b.get('operator'), b.get('operator', ''))} {num_text(b.get('target'))}"
                 f"{row.get('unit') or ''} 得 {num_text(b.get('score'))} 分" for b in row["bands"]]
        return "；".join(parts) + "；取满足条件的最高档分值"
    if row.get("required"):
        return "必须满足，不满足即无效标书"
    return f"满足得{num_text(row.get('max_score', 0))}分，不满足不得分"


def wan(value: Any) -> str:
    if value is None:
        return "待确认"
    amount = float(value) / 10000
    text = f"{amount:.2f}".rstrip("0").rstrip(".")
    return f"{text}万元"


def _sentence(text: str) -> str:
    return text if text.endswith(("。", "；", ".", ";")) else text + "。"


def _budget_text(value: Any, quantity: Any, unit: str) -> str:
    return f"{wan(value)}/{quantity}{unit}" if value is not None else "待确认"


def warranty_years(months: Any) -> int | None:
    if not months:
        return None
    return max(1, round(float(months) / 12))


# ---------------------------------------------------------------- 模板复用

def _zone(texts: Sequence[str], start, end) -> list[str]:
    out, active = [], False
    for text in texts:
        line = text.strip()
        if not active:
            if start(line):
                active = True
            continue
        if line and end and end(line):
            break
        if line:
            out.append(line)
    return out


def template_blocks(texts: Sequence[str]) -> dict[str, list[str]]:
    """从上传的院内模板里抽出可复用的固定条款原文。"""
    texts = [t for t in (texts or []) if t and t.strip()]
    if not texts:
        return {}
    qualification = _zone(texts, lambda s: "投标人特定资格要求" in s,
                          lambda s: s.startswith("技术需求") or "技术需求：" in s[:8])
    qualification = [t for t in qualification if not t.startswith("4.是否接受联合体")]
    business = _zone(texts, lambda s: "商务需求" in s and len(s) < 20, lambda s: s.startswith("有关说明"))
    notes = _zone(texts, lambda s: s.startswith("有关说明"), lambda s: "评分标准" in s)
    policy = _zone(texts, lambda s: "评分标准" in s, lambda s: s.startswith("合同格式"))
    policy = [t for t in policy if t.startswith(("（4）", "(4)", "①", "②"))]
    return {"qualification": qualification, "business": business, "notes": notes, "policy": policy}


def _tune_business(lines: Sequence[str], years: int | None, days: int | None) -> list[str]:
    tuned = []
    for line in lines:
        if years:
            line = re.sub(r"免费质保期\s*[≥>]?\s*\d+\s*年", f"免费质保期≥ {years} 年", line)
        if days:
            line = re.sub(r"(合同生效之日起\s*)\d+(\s*天内)", rf"\g<1>{days}\g<2>", line)
        tuned.append(line)
    return tuned


def _import_line(lines: Sequence[str], country: str | None) -> list[str]:
    if not country:
        return [t.replace("允许/拒绝", "允许/拒绝（待人工确认）") for t in lines]
    stance = "拒绝" if any(w in country for w in ("中国", "国内", "国产")) else "允许"
    pattern = re.compile(r"本次采购项目(允许/拒绝|允许|拒绝)进口产品参与")
    return [pattern.sub(f"本次采购项目{stance}进口产品参与", t) for t in lines]


# ---------------------------------------------------------------- 采购方式勾选

def _box(label: str, method: str) -> str:
    return ("☑" if label and label in method else "□") + label


def method_lines(method: str) -> list[str]:
    hint_outside = any(w in method for w in ("院外", "政府", "国际", "工程"))
    inside = "院内" in method or not hint_outside
    outside = "（1）院外："
    lines = [
        outside,
        "国际招标：" + "  ".join(_box(m, method if not inside else "") for m in ("公开招标", "竞争性谈判", "其他")),
        "工程招标：" + "  ".join(_box(m, method if not inside else "") for m in ("公开招标", "其他")),
        "政府采购（□政府集中采购、□市卫健委集中采购、□第三方代理机构采购）：",
        "  ".join(_box(m, method if not inside else "") for m in GOV_METHODS) + "  □其他",
        "非政府采购（□第三方代理机构采购）：",
        "  ".join(_box(m, method if not inside else "") for m in GOV_METHODS) + "  □其他",
        "  （2）院内：",
        "  ".join(_box(m, method if inside else "") for m in INSIDE_METHODS[:5]),
        "  ".join(_box(m, method if inside else "") for m in INSIDE_METHODS[5:]) + "  □其他",
    ]
    return lines


# ---------------------------------------------------------------- 结构组装

def build_procurement_spec(result: dict, template_texts: Sequence[str] = ()) -> list[tuple]:
    req = result.get("requirement") or {}
    project = result.get("project_info") or {}
    sections = result.get("sections") or {}
    comparison = result.get("comparison") or {}
    marks = result.get("evaluation_method") or {}

    buyer = project.get("purchaser") or "采购人（待确认）"
    title = (req.get("title") or "采购项目").strip()
    title = re.sub(r"(项目)?采购需求$", "", title) or "采购项目"
    department = project.get("department") or req.get("department") or "待确认"
    manager = project.get("managing_department") or "待确认"
    quantity = project.get("quantity") or req.get("quantity") or 1
    unit = req.get("unit") or "台"
    method = project.get("procurement_method") or "待确认"
    budget, ceiling = req.get("budget_max"), project.get("ceiling_price")
    years = warranty_years(project.get("warranty_months"))
    days = project.get("delivery_days")

    blocks: list[tuple] = [("title", buyer), ("title", f"{title}项目采购需求")]

    blocks.append(("heading", "招标项目信息："))
    blocks.append(("para", f"1.项目使用部门：{department}"))
    blocks.append(("para", f"2.项目主管职能部门：{manager}"))
    blocks.append(("para", f"3.项目预算：{_budget_text(budget, quantity, unit)}     "
                           f"最高限价：{_budget_text(ceiling, quantity, unit)}"))
    blocks.append(("para", f"4.项目名称：{title}"))
    blocks.append(("para", "5.项目是否专门面向中小企业：□是      ☑否(如勾选否，请在下面勾选理由）"))
    blocks.append(("small", DEFAULT_SME))
    blocks.append(("para", "6.采购方式："))
    blocks.extend(("para", line) for line in method_lines(method))
    if not any(option in method for option in INSIDE_METHODS + GOV_METHODS):
        blocks.append(("para", f"注：本项目采购方式为“{method}”，请人工勾选适用渠道。"))
    elif "院" not in method:
        blocks.append(("para", f"注：采购方式“{method}”未说明院内/院外渠道，暂按院内勾选，请确认。"))
    overview = req.get("functions") or []
    overview = "；".join(str(x) for x in overview) if isinstance(overview, list) else str(overview)
    overview = overview or (sections.get("采购需求概况") if isinstance(sections.get("采购需求概况"), str) else "")
    blocks.append(("para", "7.采购需求概况（包括但不限于标的的名称、数量、简要技术需求或服务要求等）："))
    blocks.append(("para", overview or "待确认。"))
    blocks.append(("para", "8.合同履行期限：" + (f"免费质保期至少{years}年" if years else "免费质保期待确认")))

    blocks.append(("heading", "投标人特定资格要求(针对本项目特定要求）及相关资格、资信证明文件:"))
    reusable = template_blocks(template_texts)
    explicit = [str(x) for x in (project.get("eligibility_requirements") or [])]
    template_qualification = reusable.get("qualification") or []
    if explicit:
        qualification = [f"{index}.{item}" for index, item in enumerate(explicit, 1)]
    elif template_qualification:
        # 模板自带 1./2./3. 与 (1)(2)(3) 层级，原样保留编号，避免把子项重新编号。
        qualification = template_qualification
    else:
        qualification = [f"{index}.{item}" for index, item in enumerate(DEFAULT_QUALIFICATION, 1)]
    blocks.extend(("para", item) for item in qualification)
    numbers = [int(m.group(1)) for item in qualification if (m := re.match(r"^(\d+)[.、]", item))]
    blocks.append(("para", f"{max(numbers, default=len(qualification)) + 1}.是否接受联合体投标：□是      ☑否"))

    blocks.append(("heading", "技术需求：项目配置、技术参数等"))
    blocks.append(("para", DEFAULT_INTRO))
    blocks.append(("para", "★项目配置（单套配置）：", {"bold": True}))
    configuration = result.get("configuration_requirements") or sections.get("项目配置") or []
    blocks.append(("table", {
        "header": ["序号", "名称", "数量"],
        "rows": _configuration_rows(configuration, unit),
        "widths": [1.6, 11.0, 3.4],
    }))
    blocks.append(("para", DEFAULT_REMARK, {"bold": True}))

    blocks.append(("para", "技术参数：", {"bold": True}))
    rows = [r for r in comparison.get("rows", []) if r.get("category") != "configuration"]
    if not rows:
        rows = [r for r in sections.get("技术参数", []) if isinstance(r, dict)]
    for index, row in enumerate(rows, 1):
        blocks.append(("para", f"{index}. {_sentence(param_text(row))}"))

    blocks.append(("para", "★商务需求：", {"bold": True}))
    business = reusable.get("business") or DEFAULT_BUSINESS
    blocks.extend(("para", line) for line in _tune_business(business, years, days))

    blocks.append(("heading", "有关说明"))
    notes = reusable.get("notes") or DEFAULT_NOTES
    notes = _import_line(notes, req.get("country"))
    for index, line in enumerate(notes, 1):
        blocks.append(("para", f"{index}.{line.lstrip('0123456789.、 ')}"))

    blocks.append(("heading", "评分标准:"))
    blocks.append(("para", "请注明是否使用格式范本：☑是        □否"))
    blocks.append(("para", f"（1）价格:{num_text(marks.get('price_points', 40))}分", {"bold": True}))
    blocks.extend(("para", line) for line in PRICE_STANDARD)
    blocks.append(("para", f"（2）技术：{num_text(marks.get('technical_points', 40))}分", {"bold": True}))
    blocks.extend(("para", line) for line in TECH_STANDARD)
    blocks.append(("table", {
        "title": "技术参数评分一览表",
        "header": ["序号", "技术参数", "技术评分标准", "评分下限", "评分上限"],
        "rows": _scoring_rows(rows),
        "widths": [1.5, 6.9, 5.0, 1.4, 1.4],
    }))
    business_points = num_text(marks.get("business_points", 20))
    blocks.append(("para", f"（3）商务：{business_points}分", {"bold": True}))
    blocks.extend(("para", line) for line in _business_scoring(project.get("business_scoring")))
    policy = reusable.get("policy") or DEFAULT_POLICY
    blocks.extend(("para", line) for line in policy)

    blocks.append(("heading", "合同格式："))
    terms = project.get("contract_terms") or ["待确认院内合同范本及适用条款。"]
    blocks.append(("para", "请注明是否使用格式范本：☑是      □否"))
    blocks.extend(("para", str(line)) for line in terms)

    issues = result.get("review_items") or []
    if issues:
        blocks.append(("heading", "待人工复核（定稿前删除本节）"))
        for issue in issues:
            blocks.append(("small", f"[{issue.get('severity', 'medium')}] {issue.get('message', '')}"))
    blocks.append(("small", result.get("draft_notice") or "本文件为采购人侧草案，须经人工逐条确认后使用。"))
    return blocks


def _configuration_rows(configuration: Sequence[dict], unit: str) -> list[list[str]]:
    rows = []
    for index, item in enumerate(configuration, 1):
        if not isinstance(item, dict):
            rows.append([str(index), str(item), f"1{unit}"])
            continue
        target = item.get("target")
        if isinstance(target, (int, float)) and not isinstance(target, bool):
            count = f"{target:g}{item.get('unit') or unit}"
        elif isinstance(target, str) and target.strip():
            count = target.strip()
        else:
            count = item.get("unit") or f"1{unit}"
        rows.append([str(index), str(item.get("name") or "待确认"), count])
    return rows or [["1", "配置清单待确认", "—"]]


def _scoring_rows(rows: Sequence[dict]) -> list[list[str]]:
    table = []
    for index, row in enumerate(rows, 1):
        required = bool(row.get("required"))
        table.append([str(index), _sentence(param_text(row)), band_text(row),
                      "/" if required else "0", "/" if required else num_text(row.get("max_score", 0))])
    return table or [["1", "技术参数待确认", "待确认", "/", "/"]]


def _business_scoring(items: Sequence[dict]) -> list[str]:
    if not items:
        return ["商务评分细则待确认。"]
    lines = []
    for index, item in enumerate(items, 1):
        lines.append(f"3.{index}{item.get('name')}（{num_text(item.get('max_score', 0))}分）：{item.get('standard')}")
    return lines


# ---------------------------------------------------------------- docx 输出

def _set_font(run, size=BODY_SIZE, bold: bool | None = None, name: str = FONT):
    run.font.name = name
    run.font.size = size
    if bold is not None:
        run.bold = bold
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.append(rfonts)
    rfonts.set(qn("w:eastAsia"), name)


def _format_paragraph(paragraph, first_indent: bool = True, space_before: int = 0):
    fmt = paragraph.paragraph_format
    fmt.line_spacing = Pt(17.5)
    if first_indent:
        fmt.first_line_indent = Pt(24)
    if space_before:
        fmt.space_before = Pt(space_before)
        fmt.space_after = Pt(space_before)


def _borders(table):
    tbl_pr = table._tbl.tblPr
    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        element = OxmlElement(f"w:{edge}")
        element.set(qn("w:val"), "single")
        element.set(qn("w:sz"), "4")
        element.set(qn("w:space"), "0")
        element.set(qn("w:color"), "auto")
        borders.append(element)
    tbl_pr.append(borders)


def _write_table(document, spec: dict):
    table = document.add_table(rows=0, cols=len(spec["header"]))
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    try:
        table.style = document.styles["Table Grid"]
    except KeyError:
        _borders(table)
    widths = spec.get("widths") or []
    if widths:
        table.autofit = False
        for index, width in enumerate(widths):
            table.columns[index].width = Cm(width)
    if spec.get("title"):
        head = table.add_row().cells
        merged = head[0].merge(head[-1])
        merged.text = ""
        paragraph = merged.paragraphs[0]
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        _set_font(paragraph.add_run(spec["title"]), TABLE_SIZE, True)
    header = table.add_row().cells
    for index, (cell, label) in enumerate(zip(header, spec["header"])):
        cell.text = ""
        paragraph = cell.paragraphs[0]
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        _set_font(paragraph.add_run(str(label)), TABLE_SIZE, True)
        if widths:
            cell.width = Cm(widths[index])
    for values in spec["rows"]:
        cells = table.add_row().cells
        for index, (cell, value) in enumerate(zip(cells, values)):
            cell.text = ""
            paragraph = cell.paragraphs[0]
            _set_font(paragraph.add_run(str(value)), TABLE_SIZE)
            if index != 1 or len(spec["header"]) == 3:
                paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
            if widths:
                cell.width = Cm(widths[index])
    for row in table.rows:
        for cell in row.cells:
            for paragraph in cell.paragraphs:
                paragraph.paragraph_format.line_spacing = 1.0
    return table


def write_procurement_docx(document, result: dict, template_texts: Sequence[str] = ()):
    spec = build_procurement_spec(result, template_texts)
    title_count = 0
    for block in spec:
        kind = block[0]
        if kind == "title":
            paragraph = document.add_paragraph()
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
            paragraph.paragraph_format.line_spacing = 1.5
            _set_font(paragraph.add_run(block[1]), Pt(16), title_count > 0)
            title_count += 1
        elif kind == "heading":
            paragraph = document.add_paragraph()
            _format_paragraph(paragraph, first_indent=False, space_before=6)
            _set_font(paragraph.add_run(block[1]), BODY_SIZE, True)
        elif kind == "para":
            if not str(block[1]).strip():
                continue
            options = block[2] if len(block) > 2 else {}
            paragraph = document.add_paragraph()
            _format_paragraph(paragraph)
            _set_font(paragraph.add_run(block[1]), BODY_SIZE, options.get("bold"))
        elif kind == "small":
            paragraph = document.add_paragraph()
            _format_paragraph(paragraph)
            _set_font(paragraph.add_run(block[1]), Pt(10.5))
        elif kind == "table":
            _write_table(document, block[1])
            document.add_paragraph()
    return spec


# ---------------------------------------------------------------- PDF 输出

def write_procurement_pdf(path, result: dict, template_texts: Sequence[str] = ()):
    registerFont(UnicodeCIDFont("STSong-Light"))
    body = ParagraphStyle("body", fontName="STSong-Light", fontSize=9, leading=14, wordWrap="CJK",
                          firstLineIndent=18)
    title = ParagraphStyle("title", fontName="STSong-Light", fontSize=14, leading=20, alignment=1)
    heading = ParagraphStyle("heading", fontName="STSong-Light", fontSize=10.5, leading=16,
                             spaceBefore=8, spaceAfter=4)
    cell = ParagraphStyle("cell", fontName="STSong-Light", fontSize=8, leading=11, wordWrap="CJK")
    story = []
    for block in build_procurement_spec(result, template_texts):
        kind = block[0]
        if kind == "title":
            story.extend([Paragraph(escape(block[1]), title), Spacer(1, 4)])
        elif kind == "heading":
            story.append(Paragraph(escape(block[1]), heading))
        elif kind == "para":
            style = body if not (len(block) > 2 and block[2].get("bold")) else heading
            story.append(Paragraph(escape(block[1]), style))
        elif kind == "small":
            story.append(Paragraph(escape(block[1]), ParagraphStyle(
                "small", parent=cell, fontSize=8.5, leading=12)))
        elif kind == "table":
            spec = block[1]
            data = [[Paragraph(escape(str(v)), cell) for v in spec["header"]]]
            data += [[Paragraph(escape(str(v)), cell) for v in row] for row in spec["rows"]]
            if spec.get("title"):
                data.insert(0, [Paragraph(escape(spec["title"]), cell)] * len(spec["header"]))
            widths = [w * 28.35 for w in (spec.get("widths") or [])] or None
            table = Table(data, colWidths=widths, repeatRows=1 + bool(spec.get("title")))
            table.setStyle(TableStyle([
                ("GRID", (0, 0), (-1, -1), 0.5, colors.black),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("ALIGN", (0, 0), (0, -1), "CENTER"),
                ("ALIGN", (-2, 0), (-1, -1), "CENTER"),
                ("BACKGROUND", (0, 0), (-1, 0), colors.whitesmoke),
            ]))
            if spec.get("title"):
                table.setStyle(TableStyle([("SPAN", (0, 0), (-1, 0))]))
            story.extend([table, Spacer(1, 8)])
    SimpleDocTemplate(str(path), pagesize=A4, leftMargin=54, rightMargin=54,
                      topMargin=54, bottomMargin=54).build(story)
