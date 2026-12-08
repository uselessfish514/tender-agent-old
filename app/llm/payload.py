from __future__ import annotations

import json
import re
from typing import Any


def extract_json_object(text: Any) -> dict[str, Any]:
    """从模型回复里取出 JSON 对象，容忍 ```json 围栏和前后说明文字。

    不同调用点（联网抽取、评分条款、合规检查）都会遇到模型附带解释文字的情况，
    共用一份解析逻辑，避免各自的容错程度不一致。
    """
    cleaned = str(text or "").strip()
    cleaned = re.sub(r"^```(?:json)?|```$", "", cleaned, flags=re.IGNORECASE).strip()
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("expected object")
    data = json.loads(cleaned[start:end + 1])
    if not isinstance(data, dict):
        raise ValueError("expected object")
    return data
