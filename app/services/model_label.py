"""Split a "vendor + model" label into its two parts.

Users type model labels both with and without a space ("迈瑞 TE9" / "迈瑞TE9"),
and some labels carry a Latin sub-model ("西门子ACUSON Maple S"). Treating a
space as the only separator raised ``ValueError`` inside the research loop and
silently dropped products, so every caller now goes through these helpers.
"""

from __future__ import annotations

import re

# Leading CJK run is the vendor; the rest is the model. Parentheses stay with
# the vendor so "迈瑞（深圳）TE9" does not become the model name.
_VENDOR_PATTERN = re.compile(r"^([\u4e00-\u9fff（）()·]+)\s*(.+)$")


def split_model_label(label: str) -> tuple[str, str]:
    """Return ``(vendor, model)``; vendor is "" and model is the label when unknown."""
    text = str(label or "").strip()
    if not text:
        return "", ""
    match = _VENDOR_PATTERN.match(text)
    if match:
        vendor, model = match.group(1).strip(), match.group(2).strip()
        # 纯中文且没有分隔（"康乃馨"、"无效记录"）时正则会把最后一个字切给型号，
        # 只有存在空格或型号含拉丁字母/数字时才认为真的是"厂商 + 型号"。
        boundary = text[len(vendor):len(vendor) + 1]
        if boundary.isspace() or re.search(r"[A-Za-z0-9]", model):
            return vendor, model
        return "", text
    parts = text.split(maxsplit=1)
    if len(parts) == 2:
        return parts[0].strip(), parts[1].strip()
    return "", text


def model_key(label: str) -> str:
    """Comparison key for a model: the model part only, punctuation removed."""
    _, model = split_model_label(label)
    return re.sub(r"[^\w]", "", model or str(label or "")).casefold()


# 资料标题里的文种词，不属于型号
_DOC_TYPE_WORDS = (
    "技术白皮书", "产品白皮书", "产品规格书", "技术规格书", "技术参数表", "参数对比表",
    "产品彩页", "彩页", "使用说明书", "说明书", "技术参数", "技术规格", "参数",
    "超声诊断系统", "超声诊断仪", "彩色多普勒超声诊断仪", "便携式彩色多普勒超声系统",
    "便携式彩色多普勒超声", "便携式彩超", "彩超", "超声",
    "检测报告", "注册证", "招标文件", "采购需求", "技术需求", "需求参数",
)
# 只有描述意义、不能单独当型号的词
_GENERIC_WORDS = (
    "便携式", "台式", "推车式", "笔记本式", "掌上", "高端", "中端", "低端",
    "彩色", "黑白", "多普勒", "笔记本",
)


def label_from_title(title: str) -> str:
    """从资料标题推断"厂商 + 型号"标签，如「迈瑞 TE9 技术白皮书」→「迈瑞 TE9」。

    知识库里的资料是人工命名的，厂商与型号通常只写在标题上；没有这层推断，
    检索到的片段无法归到具体产品，多厂商资料也就凑不出一张对比表。
    """
    text = str(title or "").strip()
    if not text:
        return ""
    text = re.sub(r"^模板\s*[-－—_·]?\s*", "", text)
    text = re.sub(r"[（(][^）)]{0,20}[）)]", " ", text)
    text = re.sub(r"\.(?:docx?|pdf|xlsx?|pptx?|txt|md|csv)$", "", text, flags=re.IGNORECASE)
    changed = True
    while changed:
        changed = False
        for word in _DOC_TYPE_WORDS + _GENERIC_WORDS:
            stripped = text.strip(" -－—_·、")
            if stripped.endswith(word) and len(stripped) > len(word):
                text = stripped[: -len(word)].strip(" -－—_·、")
                changed = True
    text = re.sub(r"\s+", " ", text).strip(" -－—_·、")
    if not text:
        return ""
    compacted = re.sub(r"[^\w]", "", text).casefold()
    generic = {re.sub(r"[^\w]", "", word).casefold() for word in _DOC_TYPE_WORDS + _GENERIC_WORDS}
    if compacted in generic:
        return ""  # 纯文种词/描述词（参数对比表、便携式）不是型号
    return text
