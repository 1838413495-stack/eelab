"""导入报告原件解析器（issue #11）：将 PDF/Word/图片/文本还原为可定位的结构化正文。

按来源登记在 ``reports.parsing``（``@register(ReportSource.IMPORTED)``）：
- 在短事务内按 ``ctx.file_id`` 取对象存储键与 MIME，下载与文档解析均在会话之外执行，
  避免长时间占用数据库连接池。
- 对象存储抖动或 OCR sidecar 超时返回 ``retryable=True``；原件丢失、损坏或不支持
  返回 ``retryable=False``，报告进 ``AWAITING_REVIEW`` 并带异常行。
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from app.core.config import Settings, get_settings
from app.core.doc_parser import (
    CompositeDocumentParser,
    ParsedDocument,
    ParsingPermanentError,
    ParsingTransientError,
)
from app.core.storage import ObjectNotFound, S3Storage, StorageClient, StorageUnavailable
from app.db.session import session_scope
from app.modules.experiments.service import SectionSpec
from app.modules.files.service import FileObjectRef, FileService
from app.modules.reports.errors import ParseFailure
from app.modules.reports.models import ReportSource
from app.modules.reports.parsing import (
    SECTIONS_KEY,
    ParseContext,
    ParseOutcome,
    register,
    structural_errors,
)


def _runtime_storage(settings: Settings) -> StorageClient:
    return S3Storage.from_settings(settings)


def _runtime_parser(settings: Settings) -> CompositeDocumentParser:
    return CompositeDocumentParser.from_settings(settings)


def _load_file_ref(file_id: int, storage: StorageClient) -> FileObjectRef | None:
    with session_scope() as db:
        return FileService(db, storage).object_ref(file_id)


def _match_section_key(hint: str | None, sections: Sequence[SectionSpec], fallback_key: str) -> str:
    if not sections:
        return fallback_key
    if hint:
        normalized = hint.strip().lower()
        for spec in sections:
            if spec.key.lower() == normalized or spec.title.lower() == normalized:
                return spec.key
        for spec in sections:
            if spec.title.lower() in normalized or normalized in spec.title.lower():
                return spec.key
    return fallback_key


def map_document_to_sections(
    doc: ParsedDocument,
    sections: Sequence[SectionSpec],
    *,
    file_id: int,
) -> dict[str, object]:
    """把解析出的块列表按模板章节组织成 ``report_versions.content`` 结构。

    保留每块的 ``block_id``、``kind``、``page`` 与归一化 ``bbox``，下游 #14 提取证据时
    能直接对齐到原件位置，#22/#29 前端也能按块渲染与高亮。
    """
    ordered_keys = [spec.key for spec in sections] if sections else ["body"]
    fallback_key = ordered_keys[0]
    buckets: dict[str, list[dict[str, Any]]] = {key: [] for key in ordered_keys}

    for block in doc.blocks:
        target_key = _match_section_key(block.section_hint, sections, fallback_key)
        entry = block.to_dict()
        buckets.setdefault(target_key, []).append(entry)

    # 若部分必填章节在原件中没有单独命中标题，但在文档中确实没有匹配到独立分段，
    # 仍保证章节键存在（空 blocks 数组表示"已按模板建锚点但原件未单列该节"），
    # 让结构校验通过而由 #13/#15 在评阅中判断内容是否缺失。
    section_payload: dict[str, object] = {}
    for key, block_dicts in buckets.items():
        text_joined = "\n".join(
            str(b.get("content", "")).strip()
            for b in block_dicts
            if str(b.get("content", "")).strip()
        )
        section_payload[key] = {
            "blocks": block_dicts,
            "text": text_joined,
        }

    return {
        SECTIONS_KEY: section_payload,
        "parsed_meta": {
            "source_format": doc.source_format,
            "page_count": doc.page_count,
            "file_id": file_id,
            "warnings": list(doc.warnings),
        },
    }


@register(ReportSource.IMPORTED)
def parse_imported(ctx: ParseContext) -> ParseOutcome:
    """导入报告解析入口：取原件字节 → 文档/OCR 提取 → 映射回模板章节并校验。"""
    if ctx.file_id is None:
        return ParseOutcome.failed(
            ParseFailure.FILE_UNREADABLE,
            "导入报告缺少关联的原件 file_id",
            retryable=False,
        )

    settings = get_settings()
    storage = _runtime_storage(settings)
    file_ref = _load_file_ref(ctx.file_id, storage)
    if file_ref is None:
        return ParseOutcome.failed(
            ParseFailure.FILE_UNREADABLE,
            f"原件文件 {ctx.file_id} 不存在或尚未上传就绪",
            retryable=False,
        )

    try:
        raw_bytes = storage.get(file_ref.storage_key)
    except StorageUnavailable as exc:
        return ParseOutcome.failed(
            ParseFailure.FILE_UNREADABLE,
            f"读取原件失败（可重试）：{exc}",
            retryable=True,
        )
    except ObjectNotFound:
        return ParseOutcome.failed(
            ParseFailure.FILE_UNREADABLE,
            f"对象存储中找不到原件 {file_ref.storage_key}",
            retryable=False,
        )

    parser = _runtime_parser(settings)
    try:
        parsed_doc = parser.extract(
            raw_bytes,
            content_type=file_ref.content_type,
            filename=file_ref.name,
        )
    except ParsingTransientError as exc:
        return ParseOutcome.failed(
            ParseFailure.FILE_UNREADABLE,
            f"解析服务暂时不可用（可重试）：{exc}",
            retryable=True,
        )
    except ParsingPermanentError as exc:
        return ParseOutcome.failed(
            ParseFailure.FILE_UNREADABLE,
            f"原件无法解析：{exc}",
            retryable=False,
        )

    if not parsed_doc.blocks:
        return ParseOutcome.failed(
            ParseFailure.INVALID_CONTENT,
            "原件未提取出任何有效文本、表格或图片内容",
            retryable=False,
        )

    structured = map_document_to_sections(parsed_doc, ctx.sections, file_id=ctx.file_id)
    check_ctx = ParseContext(
        report_id=ctx.report_id,
        version=ctx.version,
        source=ctx.source,
        content=structured,
        file_id=ctx.file_id,
        sections=ctx.sections,
    )
    errors = structural_errors(check_ctx)
    if errors:
        return ParseOutcome.failed(ParseFailure.INVALID_CONTENT, "；".join(errors), retryable=False)

    return ParseOutcome(ok=True, content=structured)
