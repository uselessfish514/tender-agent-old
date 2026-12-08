from __future__ import annotations

import hashlib
import math
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fastapi import UploadFile

from app.core.config import Settings
from app.models import KnowledgeEntry
from app.repositories.repository import Repository
from app.services.documents import KNOWLEDGE_SUFFIXES, DocumentService
from app.services.evidence import compact
from app.services.model_label import label_from_title, model_key, split_model_label

if TYPE_CHECKING:  # pragma: no cover
    from app.models import Document

CATEGORY_LABELS = {
    "product_spec": "产品彩页/说明书",
    "registration": "注册证/备案凭证",
    "transaction": "成交/中标公告",
    "vendor": "厂商资质/规模",
    "service": "售后/质保承诺",
    "price": "价格/报价资料",
    "policy": "政策法规",
    "other": "其他资料",
}
CATEGORY_TERMS = {
    "product_spec": ("产品", "型号", "技术参数", "彩页", "说明书"),
    "registration": ("注册证", "注册人", "备案"),
    "transaction": ("中标", "成交", "采购人", "公告"),
    "vendor": ("中小企业", "企业规模", "制造商", "营业执照"),
    "service": ("质保", "保修", "售后", "服务"),
    "price": ("价格", "报价", "单价", "售价"),
    "policy": ("办法", "规定", "通知", "政策"),
}
# Advisory field coverage: which information gaps the curated material can fill.
FIELD_PATTERNS = {
    "registration": r"[国沪粤苏浙京鲁川渝鄂豫皖赣闽湘冀辽吉黑桂云贵陕甘宁青新藏琼]械(?:注准|注进|备)\s*\d{8,}",
    "lifespan": r"(?:设计使用年限|预期使用年限|使用寿命)[^。\n]{0,24}\d+\s*年",
    "consumables": r"专机专用|专用耗材|专用试剂",
    "sme": r"中小企业声明函|企业规模|小型企业|微型企业|中型企业",
    "service": r"(?:质保|保修)[^。\n]{0,20}\d+\s*(?:年|个月)",
    "price": r"(?:单价|报价|售价|价格)[^。\n]{0,24}\d",
    "transaction": r"(?:中标|成交)(?:金额|价格|单价|公告|供应商)",
}
FIELD_TERMS = {
    "registration": ("注册证", "械注准", "注册人"),
    "lifespan": ("设计使用年限", "使用寿命"),
    "consumables": ("专机专用", "专用耗材", "专用试剂"),
    "sme": ("中小企业", "企业规模"),
    "service": ("质保", "保修", "售后服务"),
    "price": ("单价", "报价", "售价"),
    "transaction": ("中标", "成交"),
}
CERTIFICATE_PATTERN = FIELD_PATTERNS["registration"]
LIFESPAN_PATTERN = re.compile(
    r"(?:设计使用年限|预期使用年限|使用寿命)\s*[:：]?\s*(?:≥|>=|不少于|不低于)?\s*(\d{1,2})\s*年"
)
TITLE_STOPWORDS = (
    "采购项目", "采购需求", "采购公告", "采购", "公开招标", "招标", "论证", "调研", "需求",
    "项目", "设备", "仪器", "医院", "中心", "申请", "一批", "关于", "的",
)


class KnowledgeBaseService:
    """人工维护的知识库：入库、检索、缺口覆盖度与确定性事实抽取。"""

    def __init__(self, settings: Settings, repository: Repository, documents: DocumentService) -> None:
        self.settings = settings
        self.repository = repository
        self.documents = documents

    # ------------------------------------------------------------------ ingest
    async def ingest_file(
        self, upload: UploadFile, *, title: str | None = None, category: str | None = None,
        vendor: str | None = None, product_model: str | None = None, tags: str = "",
        note: str = "", priority: int = 0,
    ) -> tuple[KnowledgeEntry, bool]:
        """Returns (entry, duplicate). Identical content is not ingested twice."""
        limit = self.settings.max_upload_mb * 1024 * 1024
        content = await upload.read(limit + 1)
        if len(content) > limit:
            raise ValueError(f"文件不能超过 {self.settings.max_upload_mb} MB")
        if not content:
            raise ValueError("文件内容为空")
        existing = self.repository.get_knowledge_entry_by_sha256(hashlib.sha256(content).hexdigest())
        if existing:
            return existing, True
        filename = Path(upload.filename or "未命名文件").name
        document = self.documents.save_content(content, filename, allowed=KNOWLEDGE_SUFFIXES)
        digest = self._content_digest(document.id)
        # 同一份资料另存为 DOCX/PDF 后二进制必然变化，按正文判重才能拦住真实重复。
        duplicate = self.repository.get_knowledge_entry_by_content_sha256(digest)
        if duplicate:
            self._discard_document(document)
            return duplicate, True
        return self._create_entry(
            document, title=title or Path(filename).stem, category=category, vendor=vendor,
            product_model=product_model, tags=tags, note=note, source_kind="file", priority=priority,
            content_sha256=digest,
        ), False

    def ingest_text(
        self, *, title: str, content: str, category: str | None = None, vendor: str | None = None,
        product_model: str | None = None, tags: str = "", note: str = "", priority: int = 0,
    ) -> tuple[KnowledgeEntry, bool]:
        """Manual entry is stored as UTF-8 text so it stays downloadable and re-parsable."""
        title = (title or "").strip()
        body = (content or "").strip()
        if not title:
            raise ValueError("知识条目标题不能为空")
        if len(body) < 10:
            raise ValueError("知识条目正文至少 10 个字符")
        payload = f"{title}\n{body}".encode("utf-8")
        existing = self.repository.get_knowledge_entry_by_sha256(hashlib.sha256(payload).hexdigest())
        if existing:
            return existing, True
        safe_name = re.sub(r"[\\/:*?\"<>|]", "_", title)[:80]
        document = self.documents.save_content(payload, f"{safe_name}.txt",
                                               allowed=KNOWLEDGE_SUFFIXES)
        digest = self._content_digest(document.id)
        duplicate = self.repository.get_knowledge_entry_by_content_sha256(digest)
        if duplicate:
            self._discard_document(document)
            return duplicate, True
        return self._create_entry(
            document, title=title, category=category, vendor=vendor, product_model=product_model,
            tags=tags, note=note, source_kind="manual", priority=priority, guess_text=body,
            content_sha256=digest,
        ), False

    def _content_digest(self, document_id: str) -> str:
        """Hash of the parsed text, so a re-exported copy of the same file is a duplicate."""
        texts = [re.sub(r"\s+", "", chunk.content or "")
                 for chunk in self.repository.get_document_chunks(document_id)]
        return hashlib.sha256("\n".join(texts).encode("utf-8")).hexdigest()

    def _discard_document(self, document: "Document") -> None:
        Path(document.path).unlink(missing_ok=True)
        self.repository.delete_document(document.id)

    def _create_entry(
        self, document: "Document", *, title: str, category: str | None, vendor: str | None,
        product_model: str | None, tags: str, note: str, source_kind: str, priority: int,
        guess_text: str = "", content_sha256: str | None = None,
    ) -> KnowledgeEntry:
        chunk_count, _ = self.repository.document_chunk_stats(document.id)
        resolved = category if category in CATEGORY_LABELS else self.guess_category(
            f"{title} {document.filename} {guess_text[:600]}"
        )
        return self.repository.create_knowledge_entry(
            document_id=document.id, title=title.strip()[:255], category=resolved,
            vendor=(vendor or "").strip() or None, product_model=(product_model or "").strip() or None,
            tags=(tags or "").strip()[:500], note=(note or "").strip(), source_kind=source_kind,
            priority=max(0, min(priority, 9)), chunk_count=chunk_count,
            content_sha256=content_sha256,
        )

    @staticmethod
    def guess_category(text: str) -> str:
        lowered = text.casefold()
        rules = (
            ("registration", ("注册证", "注册人", "械注准", "械注进", "备案凭证")),
            ("transaction", ("中标", "成交", "结果公告", "采购人名称")),
            ("vendor", ("中小企业", "企业规模", "营业执照", "制造商")),
            ("service", ("质保", "保修", "售后服务", "服务承诺")),
            ("price", ("报价", "售价", "价格表", "单价")),
            ("policy", ("管理办法", "政策", "通知", "法规", "规定")),
            ("product_spec", ("彩页", "说明书", "技术参数", "规格参数", "brochure")),
        )
        for category, keywords in rules:
            if any(keyword in lowered for keyword in keywords):
                return category
        return "other"

    # ------------------------------------------------------------------ retrieve
    def retrieve(
        self, requirement: dict[str, Any], limit: int | None = None,
        extra_terms: tuple[str, ...] | list[str] = (),
    ) -> list[dict[str, Any]]:
        terms = self._terms(requirement, extra_terms)
        if not requirement.get("comparison_models"):
            terms = self._merge_terms(terms, self._derived_model_terms())
        limit = limit or self.settings.knowledge_top_k
        selected = self._fill_gaps(self._retrieve(terms, requirement, limit), terms, requirement)
        return self._cover_entries(selected, terms, limit)

    def entry_label(self, entry: KnowledgeEntry) -> str:
        """资料对应的产品标签：优先元数据，其次从标题推断（「迈瑞 TE9 技术白皮书」→「迈瑞 TE9」）。"""
        vendor = str(entry.vendor or "").strip()
        model = str(entry.product_model or "").strip()
        if vendor and model:
            return f"{vendor} {model}"
        if model:
            return model
        return label_from_title(entry.title)

    def _derived_model_terms(self) -> list[tuple[str, float]]:
        """需求没指定型号时，用知识库资料自带的型号当检索词。

        没有这一步，检索只会围绕需求标题（如"便携式彩超"）打分，命中的往往是段落最长、
        反复出现泛称的那一份资料，另外几家厂商的彩页根本进不了上下文。
        """
        weighted: dict[str, float] = {}
        for entry in self.repository.list_knowledge_entries(limit=500):
            label = self.entry_label(entry)
            if not label:
                continue
            vendor, model = split_model_label(label)
            for term, weight in ((label, 3.0), (vendor, 1.5), (model, 3.0)):
                term = str(term or "").strip()
                if len(term) < 2:
                    continue
                weighted[term] = max(weighted.get(term, 0.0), weight)
        return sorted(weighted.items(), key=lambda item: -item[1])

    @staticmethod
    def _merge_terms(base: list[tuple[str, float]],
                     extra: list[tuple[str, float]]) -> list[tuple[str, float]]:
        weighted: dict[str, float] = {}
        for term, weight in list(base) + list(extra):
            weighted[term] = max(weighted.get(term, 0.0), weight)
        return sorted(weighted.items(), key=lambda item: -item[1])

    def _cover_entries(self, selected: list[dict[str, Any]], terms: list[tuple[str, float]],
                       limit: int) -> list[dict[str, Any]]:
        """保证每份资料至少有一个片段进入上下文，产品对比才能覆盖多家厂商。"""
        if len(selected) >= limit:
            return selected
        entries = self.repository.list_knowledge_entries(limit=500)
        covered = {chunk["document_id"] for chunk in selected}
        missing = [entry for entry in entries
                   if entry.document_id not in covered and self.entry_label(entry)]
        if not missing:
            return selected
        budget = min(limit - len(selected), max(len(missing), 1))
        if budget <= 0:
            return selected
        taken = {chunk["chunk_id"] for chunk in selected}
        extra: list[dict[str, Any]] = []
        for entry in missing:
            best: tuple[float, list[str], Any] | None = None
            for chunk in self.repository.get_document_chunks(entry.document_id):
                if chunk.id in taken or str(chunk.section or "").startswith("未解析"):
                    continue
                score, matched = self._score(chunk.content, terms, entry)
                if best is None or (score, len(chunk.content)) > (best[0], len(best[2].content)):
                    best = (score, matched, chunk)
            if best is None:
                continue
            score, matched, chunk = best
            extra.append({
                "document_id": chunk.document_id, "chunk_id": chunk.id, "section": chunk.section,
                "page_number": chunk.page_number, "content": chunk.content, "score": round(score, 3),
                "matched_terms": matched, "filename": entry.title, "title": entry.title,
                "category": entry.category, "vendor": entry.vendor, "product_model": entry.product_model,
                "tags": entry.tags, "knowledge_entry_id": entry.id, "source": "knowledge_base",
                "source_type": "knowledge_base", "entry_cover": True,
            })
            taken.add(chunk.id)
            if len(extra) >= budget:
                break
        return selected + extra

    def search(self, query: str, limit: int | None = None) -> list[dict[str, Any]]:
        tokens = [part for part in re.split(r"[\s,，、；;：:]+", query or "") if len(part) >= 2]
        requirement = {"title": query, "comparison_models": [], "indicators": [], "functions": []}
        return self._retrieve(self._terms(requirement, tokens), requirement,
                              limit or self.settings.knowledge_top_k)

    def _fill_gaps(self, selected: list[dict[str, Any]], terms: list[tuple[str, float]],
                   requirement: dict[str, Any]) -> list[dict[str, Any]]:
        """补充命中"缺项字段/指标原文"的片段。

        相关度排序偏爱反复出现型号名的封面、版权页，而报告真正需要的注册证号、使用年限、
        质保或指标原文往往只在正文某几页。这里按字段正则定向补入，避免"资料里有却检索不到"。
        """
        budget = self.settings.knowledge_gap_chunks
        if budget <= 0:
            return selected
        models = [str(model) for model in requirement.get("comparison_models") or []]
        targets: list[tuple[str, str]] = list(FIELD_PATTERNS.items())
        probes: list[str] = [term for values in FIELD_TERMS.values() for term in values]
        for item in requirement.get("indicators") or []:
            name = item.get("name") if isinstance(item, dict) else item
            if name and 2 <= len(str(name)) <= 40:
                # 需求写"平板式屏幕"，资料里可能只写"平板"或"平板式"；
                # 只看全名会漏掉真正能证明该指标的正文页。
                for variant in self._probe_variants(str(name)):
                    targets.append(("indicator", re.escape(variant)))
                    probes.append(variant)
        for text in (requirement.get("functions") or [])[:8]:
            phrase = self._core_phrase(text)
            if phrase:
                for variant in self._probe_variants(phrase):
                    targets.append(("function", re.escape(variant)))
                    probes.append(variant)
        probes = [term for term in dict.fromkeys(probes) if 2 <= len(term) <= 40]
        if not targets or not probes:
            return selected
        entries = {entry.document_id: entry for entry in
                   self.repository.list_knowledge_entries(limit=5000)}
        candidates = self.repository.knowledge_chunk_candidates(probes, limit=1200)
        taken = {chunk["chunk_id"] for chunk in selected}
        extra: list[dict[str, Any]] = []
        for kind, pattern in targets:
            compiled = re.compile(pattern)
            best: tuple[tuple[int, int], Any, KnowledgeEntry] | None = None
            for chunk in candidates:
                if chunk.id in taken:
                    continue
                entry = entries.get(chunk.document_id)
                if entry is None or str(chunk.section or "").startswith("未解析"):
                    continue
                if models and not self._chunk_model(
                        {"content": chunk.content, "title": entry.title,
                         "product_model": entry.product_model}, models):
                    continue
                hits = compiled.findall(chunk.content)
                if not hits:
                    continue
                key = (len(hits), len(chunk.content))
                if best is None or key > best[0]:
                    best = (key, chunk, entry)
            if best is None:
                continue
            _, chunk, entry = best
            score, matched = self._score(chunk.content, terms, entry)
            extra.append({
                "document_id": chunk.document_id, "chunk_id": chunk.id, "section": chunk.section,
                "page_number": chunk.page_number, "content": chunk.content, "score": round(score, 3),
                "matched_terms": matched, "filename": entry.title, "title": entry.title,
                "category": entry.category, "vendor": entry.vendor, "product_model": entry.product_model,
                "tags": entry.tags, "knowledge_entry_id": entry.id, "source": "knowledge_base",
                "source_type": "knowledge_base", "gap_fill": kind,
            })
            taken.add(chunk.id)
            if len(extra) >= budget:
                break
        return selected + extra

    @staticmethod
    def _probe_variants(name: str) -> list[str]:
        """指标名的检索变体：全名 → 去掉量词后缀 → 去掉"式/型"。"""
        text = re.sub(r"[，。；、\s]+", "", name or "")
        variants = [text]
        for suffix in ("屏幕", "显示器", "功能", "能力", "要求", "指标", "系统",
                       "接口", "探头", "电池", "存储", "模块"):
            if text.endswith(suffix) and len(text) - len(suffix) >= 2:
                variants.append(text[: -len(suffix)])
        for variant in list(variants):
            if variant.endswith(("式", "型")) and len(variant) >= 3:
                variants.append(variant[:-1])
        return list(dict.fromkeys(item for item in variants if len(item) >= 2))

    @staticmethod
    def _core_phrase(text: str) -> str:
        """把"支持图像存储"这类需求句压成可检索的核心词"图像存储"。"""
        cleaned = re.sub(r"[，。；、\s]+", "", str(text or ""))
        cleaned = re.sub(r"^(?:需|应|要求|支持|具备|明确|提供|可以|能够|可)+", "", cleaned)
        cleaned = re.sub(r"(?:等)?(?:功能|能力|要求)$", "", cleaned)
        return cleaned if 3 <= len(cleaned) <= 40 else ""

    def _terms(self, requirement: dict[str, Any], extra_terms=()) -> list[tuple[str, float]]:
        weighted: dict[str, float] = {}

        def add(term: Any, weight: float) -> None:
            text = str(term or "").strip()
            if len(text) < 2 or len(text) > 80:
                return
            weighted[text] = max(weighted.get(text, 0.0), weight)

        models = requirement.get("comparison_models") or []
        for model in models:
            add(model, 4.0)
            vendor, model_part = split_model_label(model)
            if vendor:
                add(vendor, 2.5)
            if model_part:
                add(model_part, 4.0)
        for token in self._title_tokens(requirement.get("title") or ""):
            add(token, 2.0)
        for indicator in requirement.get("indicators") or []:
            add(indicator.get("name") if isinstance(indicator, dict) else indicator, 1.2)
        for item in requirement.get("functions") or []:
            add(item, 0.8)
        for items in FIELD_TERMS.values():
            for term in items:
                add(term, 0.5)
        for term in extra_terms:
            add(term, 1.5)
        return sorted(weighted.items(), key=lambda item: -item[1])

    @staticmethod
    def _title_tokens(title: str) -> list[str]:
        text = title
        for word in TITLE_STOPWORDS:
            text = text.replace(word, " ")
        tokens = [part.strip() for part in re.split(r"[^\w\u4e00-\u9fff]+", text) if len(part.strip()) >= 2]
        if 2 <= len(title.strip()) <= 24:
            tokens.append(title.strip())
        return tokens

    def _retrieve(self, terms: list[tuple[str, float]], requirement: dict[str, Any],
                  limit: int) -> list[dict[str, Any]]:
        if not terms or limit <= 0:
            return []
        entries = {entry.document_id: entry for entry in
                   self.repository.list_knowledge_entries(limit=5000)}
        if not entries:
            return []
        candidates = self.repository.knowledge_chunk_candidates([term for term, _ in terms[:26]])
        scored: list[dict[str, Any]] = []
        for chunk in candidates:
            entry = entries.get(chunk.document_id)
            if entry is None or str(chunk.section or "").startswith("未解析"):
                continue
            score, matched = self._score(chunk.content, terms, entry)
            if score < self.settings.knowledge_min_score:
                continue
            scored.append({
                "document_id": chunk.document_id, "chunk_id": chunk.id, "section": chunk.section,
                "page_number": chunk.page_number, "content": chunk.content, "score": round(score, 3),
                "matched_terms": matched, "filename": entry.title, "title": entry.title,
                "category": entry.category, "vendor": entry.vendor, "product_model": entry.product_model,
                "tags": entry.tags, "knowledge_entry_id": entry.id, "source": "knowledge_base",
                "source_type": "knowledge_base",
            })
        scored.sort(key=lambda item: (-item["score"], item["chunk_id"]))
        per_document = self.settings.knowledge_chunks_per_document
        used: dict[str, int] = {}
        selected: list[dict[str, Any]] = []
        for item in scored:
            if used.get(item["document_id"], 0) >= per_document:
                continue
            used[item["document_id"]] = used.get(item["document_id"], 0) + 1
            selected.append(item)
            if len(selected) >= limit:
                break
        return selected

    @staticmethod
    def _score(content: str, terms: list[tuple[str, float]],
               entry: KnowledgeEntry) -> tuple[float, list[str]]:
        total = 0.0
        matched: list[str] = []
        compacted: str | None = None
        for term, weight in terms:
            if " " in term:
                if compacted is None:
                    compacted = compact(content)
                count = compacted.count(compact(term))
            else:
                count = content.count(term)
            if not count:
                continue
            total += weight * (1 + math.log(count))
            if weight >= 1.0:
                matched.append(term)
        if not matched:
            return 0.0, []
        meta = compact(" ".join(filter(None, [entry.title, entry.vendor, entry.product_model, entry.tags])))
        for term, weight in terms:
            if weight >= 1.0 and compact(term) in meta:
                total += weight * 0.6
        total /= math.sqrt(max(len(content), 300) / 900)
        total *= 1 + min(max(entry.priority, 0), 5) * 0.04
        return total, matched

    # ------------------------------------------------------------------ gaps & facts
    def coverage(self, requirement: dict[str, Any], chunks: list[dict[str, Any]]) -> dict[str, Any]:
        """Report which missing workbook fields the delivered knowledge chunks can fill."""
        models = requirement.get("comparison_models") or []
        result: dict[str, Any] = {}
        for field, pattern in FIELD_PATTERNS.items():
            hits = []
            for chunk in chunks:
                if not re.search(pattern, chunk["content"]):
                    continue
                model = self._chunk_model(chunk, models)
                if models and not model:
                    continue
                hits.append({"document_id": chunk["document_id"], "chunk_id": chunk["chunk_id"],
                             "filename": chunk["filename"], "model": model,
                             "knowledge_entry_id": chunk["knowledge_entry_id"]})
            result[field] = {"covered": bool(hits), "label": self._field_label(field),
                             "hits": hits[:3]}
        return result

    @staticmethod
    def _field_label(field: str) -> str:
        return {
            "registration": "注册证号", "lifespan": "设计使用年限", "consumables": "专机专用耗材",
            "sme": "中小企业属性", "service": "质保年限", "price": "价格", "transaction": "成交记录",
        }.get(field, field)

    @staticmethod
    def _model_key(label: str) -> str:
        return model_key(label)

    @classmethod
    def _matching_model(cls, content: str, models: list[str]) -> str | None:
        haystack = compact(content)
        hits = [model for model in models if cls._model_key(model) and cls._model_key(model) in haystack]
        return hits[0] if len(hits) == 1 else None

    @classmethod
    def _chunk_model(cls, chunk: dict[str, Any], models: list[str]) -> str | None:
        """正文没写型号时，用资料自身的标题/型号元数据兜底归类。

        例如《华声 康乃馨 说明书》正文只写 Carnation，但整份资料就只对应一个型号，
        这份资料里的注册证号、使用年限可以合法归到该型号，否则这些事实永远检索不到。
        """
        model = cls._matching_model(str(chunk.get("content") or ""), models)
        if model:
            return model
        meta = compact(" ".join(str(chunk.get(key) or "")
                               for key in ("title", "filename", "product_model")))
        hits = [item for item in models if cls._model_key(item) and cls._model_key(item) in meta]
        return hits[0] if len(hits) == 1 else None

    def facts(self, requirement: dict[str, Any], chunks: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Deterministic recovery of closed-format facts (certificate / design lifespan).

        Only emits a fact when the chunk mentions exactly one requested model and the value is
        unambiguous, so a wrong manufacturer cannot be attached.
        """
        models = requirement.get("comparison_models") or []
        facts: list[dict[str, Any]] = []
        for chunk in chunks:
            content = chunk["content"]
            model = self._chunk_model(chunk, models) if models else label_from_title(
                str(chunk.get("title") or chunk.get("filename") or ""))
            if models and not model:
                continue
            reference = {"document_id": chunk["document_id"], "chunk_id": chunk["chunk_id"]}
            certificates = set(re.findall(CERTIFICATE_PATTERN, content))
            if len(certificates) == 1:
                certificate = next(iter(certificates)).replace(" ", "")
                line = next((line for line in content.splitlines() if certificate.replace(" ", "") in
                             line.replace(" ", "")), content[:200])
                facts.append({"model": model, "name": "注册证号", "value": certificate,
                              "category": "identity",
                              "evidence": [{**reference, "quote": line.strip() or content[:200]}]})
            lifespans = {match[1] for match in LIFESPAN_PATTERN.finditer(content)}
            if len(lifespans) == 1:
                years = next(iter(lifespans))
                line = next((line for line in content.splitlines() if "使用年限" in line
                             or "使用寿命" in line), content[:200])
                facts.append({"model": model, "name": "设计使用年限", "value": years, "unit": "年",
                              "category": "technical",
                              "evidence": [{**reference, "quote": line.strip() or content[:200]}]})
        return facts

    # ------------------------------------------------------------------ listing
    def stats(self) -> dict[str, Any]:
        return self.repository.knowledge_stats()

    def describe(self, entry: KnowledgeEntry) -> dict[str, Any]:
        document = self.repository.get_document(entry.document_id)
        return {
            "id": entry.id, "document_id": entry.document_id, "title": entry.title,
            "filename": document.filename if document else "", "category": entry.category,
            "category_label": CATEGORY_LABELS.get(entry.category, entry.category),
            "vendor": entry.vendor, "product_model": entry.product_model, "tags": entry.tags,
            "note": entry.note, "source_kind": entry.source_kind, "status": entry.status,
            "priority": entry.priority, "chunk_count": entry.chunk_count,
            "size_bytes": document.size_bytes if document else 0,
            "document_status": document.status if document else "missing",
            "created_at": entry.created_at, "updated_at": entry.updated_at,
        }
