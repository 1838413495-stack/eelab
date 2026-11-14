"""文档解析与 OCR 证据提取核心层（issue #11）。

架构边界：本文件位于 ``app/core``，严禁导入任何 ``app/modules``。

设计要点：
- **引擎可插拔与懒加载**：``Docling``、``PyMuPDF``、``PaddleOCR`` 在运行时按需探测，
  未安装或未配置 OCR sidecar 时平滑退回内置标准库解析（DOCX / TXT / 基础 PDF / 图片头），
  测试和 CI 不必拉起几 GB 的深度学习运行时即可跑通完整流程。
- **坐标全部归一化**：图片/PDF 区域框一律存 ``NormalizedBBox(x, y, w, h)``（相对页或图原始宽高、
  0–1 之间、左上角原点），保证不同缩放倍率下的定位一致。
- **失败分层**：网络/OCR 侧端超时与 5xx 抛 ``ParsingTransientError``（由任务层退避重试），
  文件损坏/加密/不支持抛 ``ParsingPermanentError``（直接落异常供人工处理）。
"""

from __future__ import annotations

import base64
import importlib
import io
import json
import re
import struct
import tempfile
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar, Literal, Protocol

from app.core.config import Settings

BlockKind = Literal["TEXT", "FORMULA", "TABLE", "CODE", "IMAGE"]


class ParsingError(Exception):
    """文档或图片解析失败基类。"""


class ParsingTransientError(ParsingError):
    """瞬时失败（OCR sidecar 超时或 5xx），值得退避重试。"""


class ParsingPermanentError(ParsingError):
    """永久失败（文件损坏、加密、空文件或格式不受支持）。"""


@dataclass(frozen=True, slots=True)
class NormalizedBBox:
    """归一化边界框（0–1，左上角原点）。"""

    x: float
    y: float
    w: float
    h: float

    def __post_init__(self) -> None:
        for name, val in (("x", self.x), ("y", self.y), ("w", self.w), ("h", self.h)):
            if not 0.0 <= val <= 1.0:
                raise ValueError(f"归一化坐标 {name}={val} 必须在 [0, 1] 之间")

    def to_dict(self) -> dict[str, float]:
        return {
            "x": round(self.x, 6),
            "y": round(self.y, 6),
            "w": round(self.w, 6),
            "h": round(self.h, 6),
        }

    @classmethod
    def from_xyxy(
        cls, x0: float, y0: float, x1: float, y1: float, *, width: float, height: float
    ) -> NormalizedBBox | None:
        if width <= 0 or height <= 0:
            return None
        nx0 = max(0.0, min(1.0, x0 / width))
        ny0 = max(0.0, min(1.0, y0 / height))
        nx1 = max(nx0, min(1.0, x1 / width))
        ny1 = max(ny0, min(1.0, y1 / height))
        return cls(x=nx0, y=ny0, w=max(0.0, nx1 - nx0), h=max(0.0, ny1 - ny0))


@dataclass(frozen=True, slots=True)
class ParsedBlock:
    block_id: str
    kind: BlockKind
    content: str
    page: int | None = None
    bbox: NormalizedBBox | None = None
    section_hint: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "block_id": self.block_id,
            "kind": self.kind,
            "content": self.content,
            "page": self.page,
            "bbox": self.bbox.to_dict() if self.bbox is not None else None,
        }
        if self.section_hint is not None:
            data["section_hint"] = self.section_hint
        if self.metadata:
            data["metadata"] = dict(self.metadata)
        return data


@dataclass(frozen=True, slots=True)
class ParsedDocument:
    title: str | None
    source_format: str
    page_count: int
    blocks: tuple[ParsedBlock, ...]
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class OcrResult:
    text: str
    kind: BlockKind = "TEXT"
    bbox: NormalizedBBox | None = None
    confidence: float | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


class OcrEngine(Protocol):
    name: str

    def recognize(
        self, image_bytes: bytes, *, content_type: str | None = None
    ) -> tuple[OcrResult, ...]: ...


class DocumentExtractor(Protocol):
    name: str

    def extract(
        self, data: bytes, *, content_type: str, filename: str | None = None
    ) -> ParsedDocument: ...


# ------------------------------------------------------------------ OCR 引擎实现


class NullOcrEngine:
    """无本地 PaddleOCR 且未配置 OCR sidecar 时的空实现。"""

    name = "none"

    def recognize(
        self, image_bytes: bytes, *, content_type: str | None = None
    ) -> tuple[OcrResult, ...]:
        return ()


class PaddleOcrEngine:
    """PaddleOCR 懒加载适配器。"""

    name = "paddleocr"

    def __init__(self, *, lang: str = "ch") -> None:
        self._lang = lang
        self._ocr: Any = None

    @classmethod
    def is_available(cls) -> bool:
        try:
            importlib.import_module("paddleocr")
            return True
        except ImportError:
            return False

    def _client(self) -> Any:
        if self._ocr is None:
            try:
                module = importlib.import_module("paddleocr")
            except ImportError as exc:
                raise ParsingPermanentError("PaddleOCR 未安装") from exc
            self._ocr = module.PaddleOCR(use_angle_cls=True, lang=self._lang, show_log=False)
        return self._ocr

    def recognize(
        self, image_bytes: bytes, *, content_type: str | None = None
    ) -> tuple[OcrResult, ...]:
        dims = inspect_image_size(image_bytes)
        with tempfile.NamedTemporaryFile(suffix=".png") as tmp:
            tmp.write(image_bytes)
            tmp.flush()
            raw = self._client().ocr(tmp.name, cls=True)
        if not raw:
            return ()
        lines = raw[0] if isinstance(raw[0], list) else raw
        results: list[OcrResult] = []
        for entry in lines or ():
            if not isinstance(entry, (list, tuple)) or len(entry) < 2:
                continue
            quad, text_info = entry[0], entry[1]
            text = str(text_info[0]).strip() if isinstance(text_info, (list, tuple)) else ""
            if not text:
                continue
            conf = (
                float(text_info[1])
                if isinstance(text_info, (list, tuple)) and len(text_info) > 1
                else None
            )
            bbox = _quad_to_bbox(quad, dims)
            results.append(OcrResult(text=text, kind="TEXT", bbox=bbox, confidence=conf))
        return tuple(results)


class HttpOcrEngine:
    """HTTP OCR sidecar 适配器（对接独立部署的 PaddleOCR / 公式表格识别服务）。"""

    name = "http"

    def __init__(self, *, endpoint: str, timeout_s: float = 30.0) -> None:
        self._endpoint = endpoint.rstrip("/")
        self._timeout_s = timeout_s

    def recognize(
        self, image_bytes: bytes, *, content_type: str | None = None
    ) -> tuple[OcrResult, ...]:
        if not self._endpoint:
            return ()
        payload = json.dumps(
            {
                "content_type": content_type or "image/png",
                "image_base64": base64.b64encode(image_bytes).decode("ascii"),
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            f"{self._endpoint}/ocr",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self._timeout_s) as resp:
                data = json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            if exc.code == 429 or exc.code >= 500:
                raise ParsingTransientError(f"OCR 服务暂时不可用（HTTP {exc.code}）") from exc
            raise ParsingPermanentError(f"OCR 请求被拒（HTTP {exc.code}）") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise ParsingTransientError(f"OCR 服务连接失败：{exc}") from exc
        except json.JSONDecodeError as exc:
            raise ParsingTransientError(f"OCR 响应不是合法 JSON：{exc}") from exc

        items = data.get("items", []) if isinstance(data, dict) else []
        results: list[OcrResult] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            text = str(item.get("text", "")).strip()
            if not text:
                continue
            raw_kind = str(item.get("kind", "TEXT")).upper()
            kind: BlockKind = (
                raw_kind if raw_kind in {"TEXT", "FORMULA", "TABLE", "CODE", "IMAGE"} else "TEXT"  # type: ignore[assignment]
            )
            raw_box = item.get("bbox")
            bbox = None
            if isinstance(raw_box, dict) and {"x", "y", "w", "h"} <= set(raw_box):
                bbox = NormalizedBBox(
                    x=float(raw_box["x"]),
                    y=float(raw_box["y"]),
                    w=float(raw_box["w"]),
                    h=float(raw_box["h"]),
                )
            conf = float(item["confidence"]) if item.get("confidence") is not None else None
            raw_meta = item.get("metadata")
            meta: dict[str, Any] = dict(raw_meta) if isinstance(raw_meta, dict) else {}
            results.append(
                OcrResult(text=text, kind=kind, bbox=bbox, confidence=conf, metadata=meta)
            )
        return tuple(results)


# ------------------------------------------------------------------ 文档提取器


class DoclingExtractor:
    """Docling 懒加载适配器（适合带复杂版面、公式和跨页表格的 PDF/Word）。"""

    name = "docling"

    @classmethod
    def is_available(cls) -> bool:
        try:
            importlib.import_module("docling.document_converter")
            return True
        except ImportError:
            return False

    def extract(
        self, data: bytes, *, content_type: str, filename: str | None = None
    ) -> ParsedDocument:
        try:
            conv_mod = importlib.import_module("docling.document_converter")
        except ImportError as exc:
            raise ParsingPermanentError("Docling 未安装") from exc

        suffix = _suffix_for(content_type, filename)
        with tempfile.NamedTemporaryFile(suffix=suffix) as tmp:
            tmp.write(data)
            tmp.flush()
            converter = conv_mod.DocumentConverter()
            result = converter.convert(tmp.name)

        doc = result.document
        blocks: list[ParsedBlock] = []
        current_section: str | None = None
        page_count = 1

        if hasattr(doc, "pages") and getattr(doc, "pages", None):
            page_count = max(1, len(doc.pages))

        for idx, item in enumerate(getattr(doc, "texts", ()) or (), start=1):
            text = str(getattr(item, "text", "") or "").strip()
            if not text:
                continue
            label = str(getattr(item, "label", "")).lower()
            if "heading" in label or "title" in label:
                current_section = text
            kind: BlockKind = (
                "FORMULA" if "formula" in label else ("CODE" if "code" in label else "TEXT")
            )
            page_no, bbox = _docling_prov(item, doc)
            blocks.append(
                ParsedBlock(
                    block_id=f"docling-t-{idx}",
                    kind=kind,
                    content=text,
                    page=page_no,
                    bbox=bbox,
                    section_hint=current_section,
                )
            )

        for idx, table in enumerate(getattr(doc, "tables", ()) or (), start=1):
            rows = _docling_table_rows(table, doc)
            text = (
                _rows_to_markdown(rows)
                if rows
                else str(getattr(table, "export_to_markdown", lambda: "")())
            )
            page_no, bbox = _docling_prov(table, doc)
            blocks.append(
                ParsedBlock(
                    block_id=f"docling-tbl-{idx}",
                    kind="TABLE",
                    content=text,
                    page=page_no,
                    bbox=bbox,
                    section_hint=current_section,
                    metadata={"rows": rows} if rows else {},
                )
            )

        if not blocks and hasattr(doc, "export_to_markdown"):
            md = str(doc.export_to_markdown() or "").strip()
            if md:
                return PlainTextExtractor().extract(
                    md.encode("utf-8"), content_type="text/markdown"
                )

        return ParsedDocument(
            title=getattr(doc, "name", None),
            source_format="docling",
            page_count=page_count,
            blocks=tuple(blocks),
        )


class PyMuPDFExtractor:
    """PyMuPDF (fitz) PDF 提取器：按页提取文字块、图片区域并对无文本页/图片调用 OCR。"""

    name = "pymupdf"

    def __init__(self, *, ocr_engine: OcrEngine | None = None) -> None:
        self._ocr = ocr_engine or NullOcrEngine()

    @classmethod
    def is_available(cls) -> bool:
        try:
            importlib.import_module("fitz")
            return True
        except ImportError:
            return False

    def extract(
        self, data: bytes, *, content_type: str, filename: str | None = None
    ) -> ParsedDocument:
        try:
            fitz = importlib.import_module("fitz")
        except ImportError as exc:
            raise ParsingPermanentError("PyMuPDF (fitz) 未安装") from exc

        try:
            pdf = fitz.open(stream=data, filetype="pdf")
        except Exception as exc:
            raise ParsingPermanentError(f"无法打开 PDF 文件：{exc}") from exc

        try:
            if getattr(pdf, "needs_pass", False):
                raise ParsingPermanentError("PDF 已加密，无法自动解析")
            blocks: list[ParsedBlock] = []
            current_section: str | None = None
            counter = 0
            for page_idx in range(len(pdf)):
                page = pdf[page_idx]
                page_no = page_idx + 1
                width = float(page.rect.width or 1.0)
                height = float(page.rect.height or 1.0)
                text_dict = page.get_text("dict")
                page_has_text = False
                for raw_block in text_dict.get("blocks", ()):
                    btype = raw_block.get("type")
                    x0, y0, x1, y1 = raw_block.get("bbox", (0, 0, 0, 0))
                    bbox = NormalizedBBox.from_xyxy(x0, y0, x1, y1, width=width, height=height)
                    if btype == 0:
                        lines_text: list[str] = []
                        for line in raw_block.get("lines", ()):
                            spans = [str(s.get("text", "")) for s in line.get("spans", ())]
                            joined = "".join(spans).strip()
                            if joined:
                                lines_text.append(joined)
                        text = "\n".join(lines_text).strip()
                        if not text:
                            continue
                        page_has_text = True
                        if _looks_like_heading(text):
                            current_section = text
                        counter += 1
                        blocks.append(
                            ParsedBlock(
                                block_id=f"pdf-p{page_no}-{counter}",
                                kind="TEXT",
                                content=text,
                                page=page_no,
                                bbox=bbox,
                                section_hint=current_section,
                            )
                        )
                    elif btype == 1:
                        counter += 1
                        img_bytes = raw_block.get("image")
                        ocr_texts: list[str] = []
                        if isinstance(img_bytes, bytes) and img_bytes:
                            for ocr_item in self._ocr.recognize(img_bytes):
                                ocr_texts.append(ocr_item.text)
                        blocks.append(
                            ParsedBlock(
                                block_id=f"pdf-img-p{page_no}-{counter}",
                                kind="IMAGE",
                                content="\n".join(ocr_texts) if ocr_texts else "[图片区域]",
                                page=page_no,
                                bbox=bbox,
                                section_hint=current_section,
                                metadata={"ocr_texts": ocr_texts} if ocr_texts else {},
                            )
                        )
                if not page_has_text:
                    pix = page.get_pixmap(dpi=150)
                    for ocr_item in self._ocr.recognize(
                        pix.tobytes("png"), content_type="image/png"
                    ):
                        counter += 1
                        blocks.append(
                            ParsedBlock(
                                block_id=f"pdf-ocr-p{page_no}-{counter}",
                                kind=ocr_item.kind,
                                content=ocr_item.text,
                                page=page_no,
                                bbox=ocr_item.bbox,
                                section_hint=current_section,
                                metadata={"ocr": True, **ocr_item.metadata},
                            )
                        )
            return ParsedDocument(
                title=None,
                source_format="pdf",
                page_count=max(1, len(pdf)),
                blocks=tuple(blocks),
            )
        finally:
            pdf.close()


class BuiltinPdfExtractor:
    """纯标准库 PDF 提取器（在未安装 PyMuPDF/Docling 时作为保底实现）。"""

    name = "builtin-pdf"

    _STREAM_RE = re.compile(rb"stream\r?\n(.*?)\r?\nendstream", re.S)
    _PAGE_RE = re.compile(rb"/Type\s*/Page\b(?!s\b)")
    _IMAGE_RE = re.compile(rb"/Subtype\s*/Image\b")

    def extract(
        self, data: bytes, *, content_type: str, filename: str | None = None
    ) -> ParsedDocument:
        if not data.lstrip().startswith(b"%PDF-"):
            raise ParsingPermanentError("不是有效的 PDF 文件头")
        if b"/Encrypt" in data:
            raise ParsingPermanentError("PDF 已加密，无法自动解析")

        page_count = max(1, len(self._PAGE_RE.findall(data)))
        image_count = len(self._IMAGE_RE.findall(data))
        blocks: list[ParsedBlock] = []
        current_section: str | None = None
        idx = 0

        for stream_match in self._STREAM_RE.finditer(data):
            raw_stream = stream_match.group(1)
            decoded = raw_stream
            if b"BT" not in raw_stream and b"Tj" not in raw_stream and b"TJ" not in raw_stream:
                try:
                    decoded = zlib.decompress(raw_stream)
                except zlib.error:
                    continue
            for line in _extract_pdf_text_operators(decoded):
                if _looks_like_heading(line):
                    current_section = line
                idx += 1
                blocks.append(
                    ParsedBlock(
                        block_id=f"pdf-raw-{idx}",
                        kind="TEXT",
                        content=line,
                        page=min(page_count, 1 + (idx - 1) // 20),
                        bbox=None,
                        section_hint=current_section,
                    )
                )

        if image_count > 0 and not blocks:
            blocks.append(
                ParsedBlock(
                    block_id="pdf-img-1",
                    kind="IMAGE",
                    content="[扫描图片页，建议启用 PaddleOCR / PyMuPDF 识别]",
                    page=1,
                    bbox=NormalizedBBox(0.0, 0.0, 1.0, 1.0),
                )
            )
        if not blocks:
            raise ParsingPermanentError("PDF 中未能提取出可识别的文本或图片区域")

        return ParsedDocument(
            title=None,
            source_format="pdf",
            page_count=page_count,
            blocks=tuple(blocks),
        )


class DocxExtractor:
    """纯标准库 DOCX 提取器（段落、标题样式、表格与内嵌图片）。"""

    name = "docx"
    _NS: ClassVar[dict[str, str]] = {
        "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    }

    def __init__(self, *, ocr_engine: OcrEngine | None = None) -> None:
        self._ocr = ocr_engine or NullOcrEngine()

    def extract(
        self, data: bytes, *, content_type: str, filename: str | None = None
    ) -> ParsedDocument:
        try:
            zf = zipfile.ZipFile(io.BytesIO(data))
        except zipfile.BadZipFile as exc:
            raise ParsingPermanentError("DOCX 文件损坏（非合法 ZIP 容器）") from exc

        with zf:
            if "word/document.xml" not in zf.namelist():
                raise ParsingPermanentError("DOCX 缺少 word/document.xml")
            try:
                root = ET.fromstring(zf.read("word/document.xml"))
            except ET.ParseError as exc:
                raise ParsingPermanentError(f"DOCX XML 解析失败：{exc}") from exc

            body = root.find("w:body", self._NS)
            if body is None:
                raise ParsingPermanentError("DOCX 正文为空")

            blocks: list[ParsedBlock] = []
            current_section: str | None = None
            counter = 0

            for child in body:
                tag = child.tag.rsplit("}", 1)[-1]
                if tag == "p":
                    text = "".join(
                        node.text or "" for node in child.findall(".//w:t", self._NS)
                    ).strip()
                    if not text:
                        continue
                    style_el = child.find("./w:pPr/w:pStyle", self._NS)
                    style_val = (
                        style_el.attrib.get(f"{{{self._NS['w']}}}val", "")
                        if style_el is not None
                        else ""
                    )
                    if style_val.lower().startswith("heading") or _looks_like_heading(text):
                        current_section = text
                    counter += 1
                    blocks.append(
                        ParsedBlock(
                            block_id=f"docx-p-{counter}",
                            kind="TEXT",
                            content=text,
                            page=None,
                            bbox=None,
                            section_hint=current_section,
                            metadata={"style": style_val} if style_val else {},
                        )
                    )
                elif tag == "tbl":
                    rows: list[list[str]] = []
                    for tr in child.findall("./w:tr", self._NS):
                        row_cells: list[str] = []
                        for tc in tr.findall("./w:tc", self._NS):
                            cell_text = "".join(
                                node.text or "" for node in tc.findall(".//w:t", self._NS)
                            ).strip()
                            row_cells.append(cell_text)
                        if any(row_cells):
                            rows.append(row_cells)
                    if rows:
                        counter += 1
                        blocks.append(
                            ParsedBlock(
                                block_id=f"docx-tbl-{counter}",
                                kind="TABLE",
                                content=_rows_to_markdown(rows),
                                page=None,
                                bbox=None,
                                section_hint=current_section,
                                metadata={"rows": rows},
                            )
                        )

            for media_name in sorted(zf.namelist()):
                if not media_name.startswith("word/media/"):
                    continue
                img_bytes = zf.read(media_name)
                dims = inspect_image_size(img_bytes)
                ocr_items = self._ocr.recognize(img_bytes)
                ocr_text = "\n".join(item.text for item in ocr_items).strip()
                counter += 1
                meta: dict[str, Any] = {"media_name": Path(media_name).name}
                if dims is not None:
                    meta["width"], meta["height"] = dims
                if ocr_text:
                    meta["ocr_text"] = ocr_text
                blocks.append(
                    ParsedBlock(
                        block_id=f"docx-img-{counter}",
                        kind="IMAGE",
                        content=ocr_text or f"[内嵌图片：{Path(media_name).name}]",
                        page=None,
                        bbox=NormalizedBBox(0.0, 0.0, 1.0, 1.0),
                        section_hint=current_section,
                        metadata=meta,
                    )
                )

        if not blocks:
            raise ParsingPermanentError("DOCX 文档没有可提取的内容")
        return ParsedDocument(
            title=None,
            source_format="docx",
            page_count=1,
            blocks=tuple(blocks),
        )


class PlainTextExtractor:
    """纯文本 / Markdown 解析器（识别标题分节、代码块、公式块与表格）。"""

    name = "plaintext"

    def extract(
        self, data: bytes, *, content_type: str, filename: str | None = None
    ) -> ParsedDocument:
        if not data.strip():
            raise ParsingPermanentError("文本文件内容为空")
        text = _decode_text(data)
        lines = text.splitlines()
        blocks: list[ParsedBlock] = []
        current_section: str | None = None
        counter = 0
        i = 0

        while i < len(lines):
            line = lines[i]
            stripped = line.strip()
            if not stripped:
                i += 1
                continue

            if stripped.startswith("#"):
                heading = stripped.lstrip("#").strip()
                if heading:
                    current_section = heading
                    counter += 1
                    blocks.append(
                        ParsedBlock(
                            block_id=f"txt-{counter}",
                            kind="TEXT",
                            content=heading,
                            section_hint=current_section,
                            metadata={"heading": True},
                        )
                    )
                i += 1
                continue

            if stripped.startswith("```"):
                lang = stripped[3:].strip()
                code_lines: list[str] = []
                i += 1
                while i < len(lines) and not lines[i].strip().startswith("```"):
                    code_lines.append(lines[i])
                    i += 1
                i += 1
                counter += 1
                blocks.append(
                    ParsedBlock(
                        block_id=f"txt-code-{counter}",
                        kind="CODE",
                        content="\n".join(code_lines),
                        section_hint=current_section,
                        metadata={"language": lang} if lang else {},
                    )
                )
                continue

            if stripped.startswith("$$"):
                formula_lines: list[str] = []
                if stripped.endswith("$$") and len(stripped) > 4:
                    formula_lines.append(stripped[2:-2].strip())
                    i += 1
                else:
                    i += 1
                    while i < len(lines) and not lines[i].strip().endswith("$$"):
                        formula_lines.append(lines[i])
                        i += 1
                    i += 1
                counter += 1
                blocks.append(
                    ParsedBlock(
                        block_id=f"txt-math-{counter}",
                        kind="FORMULA",
                        content="\n".join(formula_lines).strip(),
                        section_hint=current_section,
                    )
                )
                continue

            if stripped.startswith("|") and "|" in stripped[1:]:
                table_lines: list[str] = []
                while i < len(lines) and lines[i].strip().startswith("|"):
                    table_lines.append(lines[i].strip())
                    i += 1
                rows = _parse_markdown_table(table_lines)
                counter += 1
                blocks.append(
                    ParsedBlock(
                        block_id=f"txt-tbl-{counter}",
                        kind="TABLE",
                        content="\n".join(table_lines),
                        section_hint=current_section,
                        metadata={"rows": rows} if rows else {},
                    )
                )
                continue

            para_lines: list[str] = []
            while i < len(lines):
                cur = lines[i].strip()
                if not cur or cur.startswith(("#", "```", "$$", "|")):
                    break
                para_lines.append(lines[i].rstrip())
                i += 1
            para = "\n".join(para_lines).strip()
            if para:
                if _looks_like_heading(para):
                    current_section = para
                counter += 1
                blocks.append(
                    ParsedBlock(
                        block_id=f"txt-{counter}",
                        kind="TEXT",
                        content=para,
                        section_hint=current_section,
                    )
                )

        if not blocks:
            raise ParsingPermanentError("文本文件没有可提取的内容")
        return ParsedDocument(
            title=None,
            source_format="text",
            page_count=1,
            blocks=tuple(blocks),
        )


class ImageExtractor:
    """图片解析器：先用标准库读取宽高，再调用 OCR 引擎提取文字/表格/公式区域。"""

    name = "image"

    def __init__(self, *, ocr_engine: OcrEngine | None = None) -> None:
        self._ocr = ocr_engine or NullOcrEngine()

    def extract(
        self, data: bytes, *, content_type: str, filename: str | None = None
    ) -> ParsedDocument:
        dims = inspect_image_size(data)
        if dims is None:
            raise ParsingPermanentError("无法识别的图片格式或图片已损坏")
        width, height = dims
        blocks: list[ParsedBlock] = [
            ParsedBlock(
                block_id="img-1",
                kind="IMAGE",
                content=filename or "[实验图片]",
                page=1,
                bbox=NormalizedBBox(0.0, 0.0, 1.0, 1.0),
                metadata={"width": width, "height": height, "content_type": content_type},
            )
        ]
        ocr_items = self._ocr.recognize(data, content_type=content_type)
        for idx, item in enumerate(ocr_items, start=1):
            meta = dict(item.metadata)
            if item.confidence is not None:
                meta["confidence"] = item.confidence
            blocks.append(
                ParsedBlock(
                    block_id=f"img-ocr-{idx}",
                    kind=item.kind,
                    content=item.text,
                    page=1,
                    bbox=item.bbox,
                    metadata=meta,
                )
            )
        return ParsedDocument(
            title=filename,
            source_format="image",
            page_count=1,
            blocks=tuple(blocks),
        )


# ------------------------------------------------------------------ 组合入口


class CompositeDocumentParser:
    """按文件类型与配置后端分派的总入口。"""

    def __init__(
        self,
        *,
        doc_backend: str = "auto",
        ocr_engine: OcrEngine | None = None,
    ) -> None:
        self.doc_backend = doc_backend
        self.ocr_engine: OcrEngine = ocr_engine or NullOcrEngine()

    @classmethod
    def from_settings(cls, settings: Settings) -> CompositeDocumentParser:
        ocr = build_ocr_engine(settings)
        return cls(doc_backend=settings.parsing_doc_backend, ocr_engine=ocr)

    def extract(
        self, data: bytes, *, content_type: str, filename: str | None = None
    ) -> ParsedDocument:
        if not data:
            raise ParsingPermanentError("文件内容为空")
        fmt = _detect_format(data, content_type=content_type, filename=filename)

        if fmt == "pdf":
            return self._extract_pdf(data, content_type=content_type, filename=filename)
        if fmt == "docx":
            if self.doc_backend == "docling" or (
                self.doc_backend == "auto" and DoclingExtractor.is_available()
            ):
                return DoclingExtractor().extract(
                    data, content_type=content_type, filename=filename
                )
            return DocxExtractor(ocr_engine=self.ocr_engine).extract(
                data, content_type=content_type, filename=filename
            )
        if fmt == "image":
            return ImageExtractor(ocr_engine=self.ocr_engine).extract(
                data, content_type=content_type, filename=filename
            )
        if fmt == "text":
            return PlainTextExtractor().extract(data, content_type=content_type, filename=filename)
        raise ParsingPermanentError(f"暂不支持自动解析的文件格式：{content_type}")

    def _extract_pdf(
        self, data: bytes, *, content_type: str, filename: str | None
    ) -> ParsedDocument:
        backend = self.doc_backend
        if backend == "docling":
            return DoclingExtractor().extract(data, content_type=content_type, filename=filename)
        if backend == "pymupdf":
            return PyMuPDFExtractor(ocr_engine=self.ocr_engine).extract(
                data, content_type=content_type, filename=filename
            )
        if backend == "builtin":
            return BuiltinPdfExtractor().extract(data, content_type=content_type, filename=filename)
        if DoclingExtractor.is_available():
            return DoclingExtractor().extract(data, content_type=content_type, filename=filename)
        if PyMuPDFExtractor.is_available():
            return PyMuPDFExtractor(ocr_engine=self.ocr_engine).extract(
                data, content_type=content_type, filename=filename
            )
        return BuiltinPdfExtractor().extract(data, content_type=content_type, filename=filename)


def build_ocr_engine(settings: Settings) -> OcrEngine:
    backend = settings.parsing_ocr_backend
    if backend == "none":
        return NullOcrEngine()
    if backend == "paddleocr":
        return PaddleOcrEngine()
    if backend == "http":
        return HttpOcrEngine(
            endpoint=settings.parsing_ocr_endpoint, timeout_s=settings.parsing_timeout_s
        )
    if settings.parsing_ocr_endpoint:
        return HttpOcrEngine(
            endpoint=settings.parsing_ocr_endpoint, timeout_s=settings.parsing_timeout_s
        )
    if PaddleOcrEngine.is_available():
        return PaddleOcrEngine()
    return NullOcrEngine()


# ------------------------------------------------------------------ 格式与图像头工具


def inspect_image_size(data: bytes) -> tuple[int, int] | None:
    """用标准库读取 PNG / JPEG / GIF / WEBP 原始宽高，无法识别返回 ``None``。"""
    if len(data) < 10:
        return None
    if data.startswith(b"\x89PNG\r\n\x1a\n") and len(data) >= 24:
        w, h = struct.unpack(">II", data[16:24])
        return (w, h) if w > 0 and h > 0 else None
    if data[:6] in (b"GIF87a", b"GIF89a"):
        w, h = struct.unpack("<HH", data[6:10])
        return (w, h) if w > 0 and h > 0 else None
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP" and len(data) >= 30:
        chunk = data[12:16]
        if chunk == b"VP8X" and len(data) >= 30:
            w = 1 + int.from_bytes(data[24:27], "little")
            h = 1 + int.from_bytes(data[27:30], "little")
            return (w, h)
        if chunk == b"VP8 " and len(data) >= 30:
            w, h = struct.unpack("<HH", data[26:30])
            return (w & 0x3FFF, h & 0x3FFF)
    if data.startswith(b"\xff\xd8"):
        return _jpeg_size(data)
    return None


def _jpeg_size(data: bytes) -> tuple[int, int] | None:
    idx = 2
    n = len(data)
    while idx + 4 <= n:
        if data[idx] != 0xFF:
            idx += 1
            continue
        while idx < n and data[idx] == 0xFF:
            idx += 1
        if idx >= n:
            break
        marker = data[idx]
        idx += 1
        if marker in (0xD8, 0xD9, 0x00) or 0xD0 <= marker <= 0xD7:
            continue
        if idx + 2 > n:
            break
        seg_len = int.from_bytes(data[idx : idx + 2], "big")
        if marker in (0xC0, 0xC1, 0xC2, 0xC3) and idx + 7 <= n:
            h, w = struct.unpack(">HH", data[idx + 3 : idx + 7])
            return (w, h) if w > 0 and h > 0 else None
        idx += seg_len
    return None


def _detect_format(data: bytes, *, content_type: str, filename: str | None) -> str:
    ct = content_type.split(";", 1)[0].strip().lower()
    ext = Path(filename).suffix.lower() if filename else ""
    if data.lstrip().startswith(b"%PDF-") or ct == "application/pdf" or ext == ".pdf":
        return "pdf"
    if (
        ct == "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        or ext == ".docx"
    ):
        return "docx"
    if ct.startswith("image/") or ext in {".png", ".jpg", ".jpeg", ".webp", ".gif"}:
        return "image"
    if ct.startswith("text/") or ext in {".txt", ".md", ".csv"}:
        return "text"
    return "unknown"


def _decode_text(data: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _looks_like_heading(text: str) -> bool:
    s = text.strip()
    if not s or len(s) > 40 or "\n" in s:
        return False
    return bool(re.match(r"^(?:[一二三四五六七八九十]+[、.]|[0-9]+(?:\.[0-9]+)*[、.\s])\s*\S+", s))


def _rows_to_markdown(rows: list[list[str]]) -> str:
    if not rows:
        return ""
    lines = ["| " + " | ".join(rows[0]) + " |"]
    lines.append("| " + " | ".join("---" for _ in rows[0]) + " |")
    for row in rows[1:]:
        lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines)


def _parse_markdown_table(lines: list[str]) -> list[list[str]]:
    rows: list[list[str]] = []
    for line in lines:
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if all(re.fullmatch(r":?-+:?", c) for c in cells if c):
            continue
        rows.append(cells)
    return rows


def _extract_pdf_text_operators(stream: bytes) -> list[str]:
    text = stream.decode("latin-1", errors="ignore")
    chunks: list[str] = []
    for block in re.findall(r"BT(.*?)ET", text, re.S):
        parts: list[str] = []
        for match in re.finditer(r"\(((?:\\.|[^\\)])*)\)\s*Tj|\[(.*?)\]\s*TJ", block, re.S):
            if match.group(1) is not None:
                parts.append(_unescape_pdf_str(match.group(1)))
            elif match.group(2) is not None:
                inner = re.findall(r"\(((?:\\.|[^\\)])*)\)", match.group(2))
                parts.append("".join(_unescape_pdf_str(item) for item in inner))
        joined = "".join(parts).strip()
        if joined:
            chunks.append(joined)
    return chunks


def _unescape_pdf_str(value: str) -> str:
    return (
        value.replace("\\(", "(")
        .replace("\\)", ")")
        .replace("\\\\", "\\")
        .replace("\\n", "\n")
        .replace("\\r", "")
        .replace("\\t", "\t")
    )


def _quad_to_bbox(quad: Any, dims: tuple[int, int] | None) -> NormalizedBBox | None:
    if dims is None or not isinstance(quad, (list, tuple)) or len(quad) < 4:
        return None
    try:
        xs = [float(pt[0]) for pt in quad]
        ys = [float(pt[1]) for pt in quad]
    except (TypeError, ValueError, IndexError):
        return None
    return NormalizedBBox.from_xyxy(
        min(xs), min(ys), max(xs), max(ys), width=float(dims[0]), height=float(dims[1])
    )


def _suffix_for(content_type: str, filename: str | None) -> str:
    if filename and Path(filename).suffix:
        return Path(filename).suffix
    if "pdf" in content_type:
        return ".pdf"
    if "wordprocessingml" in content_type:
        return ".docx"
    return ".bin"


def _docling_prov(item: Any, doc: Any) -> tuple[int | None, NormalizedBBox | None]:
    provs = getattr(item, "prov", None) or ()
    if not provs:
        return None, None
    prov = provs[0]
    page_no = getattr(prov, "page_no", None)
    raw_box = getattr(prov, "bbox", None)
    if raw_box is None:
        return page_no, None
    pages = getattr(doc, "pages", None) or {}
    page_obj = pages.get(page_no) if isinstance(pages, dict) else None
    size = getattr(page_obj, "size", None)
    width = float(getattr(size, "width", 0.0) or 0.0)
    height = float(getattr(size, "height", 0.0) or 0.0)
    if width <= 0 or height <= 0:
        return page_no, None
    left = float(getattr(raw_box, "l", 0.0))
    right = float(getattr(raw_box, "r", 0.0))
    top = float(getattr(raw_box, "t", 0.0))
    bottom = float(getattr(raw_box, "b", 0.0))
    y0, y1 = min(top, bottom), max(top, bottom)
    return page_no, NormalizedBBox.from_xyxy(left, y0, right, y1, width=width, height=height)


def _docling_table_rows(table: Any, doc: Any) -> list[list[str]]:
    if hasattr(table, "export_to_dataframe"):
        try:
            df = table.export_to_dataframe(doc)
            header = [str(col) for col in df.columns]
            body = [[str(cell) for cell in row] for row in df.values.tolist()]
            return [header, *body]
        except Exception:
            return []
    return []
