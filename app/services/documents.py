from __future__ import annotations

import csv
import hashlib
import io
import subprocess
import tempfile
from pathlib import Path
from uuid import uuid4

from docx import Document as WordDocument
from docx.table import Table
from fastapi import UploadFile
from openpyxl import load_workbook
from pypdf import PdfReader

from app.core.config import Settings
from app.models import Document
from app.repositories.repository import Repository


ALLOWED_SUFFIXES = {".docx", ".pdf", ".xlsx", ".doc"}
# 知识库允许更广的资料格式；任务上传仍保持原有契约。
KNOWLEDGE_SUFFIXES = ALLOWED_SUFFIXES | {".xls", ".txt", ".md", ".csv"}
CONTENT_TYPES = {
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".pdf": "application/pdf",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".doc": "application/msword",
    ".xls": "application/vnd.ms-excel",
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".csv": "text/csv",
}
TEXT_SUFFIXES = {".txt", ".md"}
READING_ENCODINGS = ("utf-8-sig", "utf-8", "gb18030")


def _chunk_text(text: str, size: int = 1200, overlap: int = 150) -> list[str]:
    normalized = "\n".join(line.strip() for line in text.splitlines() if line.strip())
    if not normalized:
        return []
    chunks: list[str] = []
    start = 0
    while start < len(normalized):
        end = min(len(normalized), start + size)
        chunks.append(normalized[start:end])
        if end == len(normalized):
            break
        start = end - overlap
    return chunks


def ocr_page(path: Path, page_number: int, settings: Settings) -> str:
    with tempfile.TemporaryDirectory(prefix="tender-ocr-") as folder:
        prefix = Path(folder) / "page"
        subprocess.run(
            [settings.pdftoppm_path, "-f", str(page_number), "-l", str(page_number),
             "-singlefile", "-r", "180", "-png", str(path), str(prefix)],
            capture_output=True, check=True, timeout=settings.document_tool_timeout_seconds,
        )
        result = subprocess.run(
            [settings.tesseract_path, str(prefix.with_suffix(".png")), "stdout", "-l", settings.ocr_language],
            capture_output=True, check=True, timeout=settings.document_tool_timeout_seconds,
        )
        return result.stdout.decode("utf-8", errors="replace")


def _convert_legacy(path: Path, target_suffix: str, settings: Settings) -> list[dict[str, object]]:
    """Convert .doc/.xls through LibreOffice because python parsers need the new format."""
    if not settings.libreoffice_path:
        raise ValueError(
            f"{path.suffix.upper()} 为旧版格式，需配置 LIBREOFFICE_PATH 自动转换，"
            f"或先另存为 {target_suffix.upper()} 后上传"
        )
    with tempfile.TemporaryDirectory(prefix="tender-convert-") as folder:
        profile = (Path(folder) / "profile").as_uri()
        subprocess.run(
            [settings.libreoffice_path, f"-env:UserInstallation={profile}", "--headless",
             "--convert-to", target_suffix.lstrip("."), "--outdir", folder, str(path)],
            capture_output=True, check=True, timeout=settings.document_tool_timeout_seconds,
        )
        converted = Path(folder) / f"{path.stem}{target_suffix}"
        if not converted.exists():
            raise ValueError(f"{path.suffix.upper()} 转换失败，请另存为 {target_suffix.upper()} 后上传")
        return parse_file(converted, settings)


def _parse_csv(path: Path) -> list[dict[str, object]]:
    text = _read_text(path)
    rows = [row for row in csv.reader(io.StringIO(text)) if any(cell.strip() for cell in row)]
    if not rows:
        return []
    header = [cell.strip() for cell in rows[0]]
    chunks: list[dict[str, object]] = []
    for row_number, row in enumerate(rows[1:], start=2):
        if len(header) > 1 and len(row) > 1:
            content = " | ".join(
                f"{header[index] or f'列{index + 1}'}={cell.strip()}"
                for index, cell in enumerate(row) if cell.strip()
            )
        else:
            content = " | ".join(cell.strip() for cell in row if cell.strip())
        if content:
            chunks.append({"section": f"行{row_number}", "page_number": None, "content": content})
    return chunks


def _read_text(path: Path) -> str:
    for encoding in READING_ENCODINGS:
        try:
            return path.read_text(encoding=encoding)
        except UnicodeDecodeError:
            continue
    raise ValueError("文本编码无法识别，请另存为 UTF-8 后上传")


def parse_file(path: Path, settings: Settings | None = None) -> list[dict[str, object]]:
    settings = settings or Settings()
    suffix = path.suffix.lower()
    if suffix == ".doc":
        return _convert_legacy(path, ".docx", settings)
    if suffix == ".xls":
        return _convert_legacy(path, ".xlsx", settings)
    if suffix in TEXT_SUFFIXES:
        text = _read_text(path)
        return [{"section": f"正文/{index}", "page_number": None, "content": part}
                for index, part in enumerate(_chunk_text(text), start=1)]
    if suffix == ".csv":
        return _parse_csv(path)
    if suffix == ".xlsx":
        workbook = load_workbook(path, read_only=True, data_only=False)
        chunks = []
        for sheet in workbook:
            for row_number, row in enumerate(sheet.iter_rows(), start=1):
                cells = [f"{cell.coordinate}={cell.value}" for cell in row if cell.value is not None]
                if cells:
                    chunks.append({"section": f"{sheet.title}!{row_number}:{row_number}",
                                   "page_number": None, "content": " | ".join(cells)})
        workbook.close()
        return chunks
    if path.suffix.lower() == ".docx":
        document = WordDocument(path)
        chunks: list[dict[str, object]] = []
        section = "正文"
        for index, block in enumerate(document.iter_inner_content(), start=1):
            if isinstance(block, Table):
                for row_index, row in enumerate(block.rows, start=1):
                    text = " | ".join(cell.text.strip() for cell in row.cells)
                    if text.strip(" |"):
                        chunks.append({"section": f"{section}/表格块{index}/行{row_index}",
                                       "page_number": None, "content": text})
            else:
                text = block.text.strip()
                if block.style and block.style.name.startswith("Heading"):
                    section = text or section
                for part in _chunk_text(text):
                    chunks.append({"section": f"{section}/段落{index}", "page_number": None,
                                   "content": part})
        return chunks

    reader = PdfReader(str(path))
    chunks = []
    for page_number, page in enumerate(reader.pages, start=1):
        text = page.extract_text() or ""
        resources = page.get("/Resources")
        resources = resources.get_object() if resources else {}
        needs_ocr = len(text.strip()) < 20 and bool(resources.get("/XObject"))
        if needs_ocr and settings.ocr_enabled:
            try:
                text = ocr_page(path, page_number, settings)
                needs_ocr = not text.strip()
            except (OSError, subprocess.SubprocessError):
                needs_ocr = True
        if needs_ocr:
            chunks.append({"section": f"未解析/OCR/第{page_number}页", "page_number": page_number,
                           "content": "该页需要 OCR；启用 OCR 并安装中文语言包后调用重新解析接口。"})
        for part in _chunk_text(text):
            chunks.append(
                {"section": f"第 {page_number} 页", "page_number": page_number, "content": part}
            )
    return chunks


class DocumentService:
    def __init__(self, settings: Settings, repository: Repository) -> None:
        self.settings = settings
        self.repository = repository

    def save_content(self, content: bytes, filename: str,
                     allowed: set[str] | None = None) -> Document:
        """Store and parse raw bytes; shared by uploads and knowledge base ingestion."""
        allowed = allowed or ALLOWED_SUFFIXES
        suffix = Path(filename or "").suffix.lower()
        if suffix not in allowed:
            supported = "、".join(sorted(item.lstrip(".").upper() for item in allowed))
            raise ValueError(f"仅支持 {supported}；其他格式请先转换后上传")
        if not content:
            raise ValueError("文件内容为空")
        target = self.settings.upload_dir / f"{uuid4()}{suffix}"
        target.write_bytes(content)
        try:
            chunks = parse_file(target, self.settings)
            if not chunks:
                raise ValueError("未能从文件中提取有效文本")
            return self.repository.create_document(
                filename=Path(filename or target.name).name,
                content_type=CONTENT_TYPES[suffix],
                path=target,
                sha256=hashlib.sha256(content).hexdigest(),
                size_bytes=len(content),
                chunks=chunks,
                status="needs_ocr" if any(str(c["section"]).startswith("未解析") for c in chunks) else "parsed",
            )
        except Exception:
            target.unlink(missing_ok=True)
            raise

    async def save_upload(self, upload: UploadFile) -> Document:
        content = await upload.read(self.settings.max_upload_mb * 1024 * 1024 + 1)
        if len(content) > self.settings.max_upload_mb * 1024 * 1024:
            raise ValueError(f"文件不能超过 {self.settings.max_upload_mb} MB")
        return self.save_content(content, upload.filename or "未命名文件")

    def reparse(self, document_id: str) -> Document:
        document = self.repository.get_document(document_id)
        if not document:
            raise ValueError("文档不存在")
        chunks = parse_file(Path(document.path), self.settings)
        if not chunks:
            raise ValueError("未能提取有效文本")
        status = "needs_ocr" if any(str(c["section"]).startswith("未解析") for c in chunks) else "parsed"
        return self.repository.create_document(
            filename=document.filename, content_type=document.content_type,
            path=Path(document.path), sha256=document.sha256, size_bytes=document.size_bytes,
            chunks=chunks, status=status,
        )

