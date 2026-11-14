"""评阅流水线前置阶段（issue #11）：材料解析与报告证据提取。

挂接 ``steps.PIPELINE`` 的前两段：
- ``JobStage.MATERIAL_PARSE``：按实验任务拉取课件与指导材料并抽取结构化块。
- ``JobStage.EVIDENCE_EXTRACT``：按报告提交版本提取可定位候选证据（Unicode 码点偏移 +
  页码 + 0–1 归一化 ``bbox``），供下游 #13 任务理解与 #14 多模态核验消费。

所有数据库读取在短 ``session_scope()`` 内完成，对象存储拉取与解析均在会话之外执行。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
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
from app.modules.ai_review import steps
from app.modules.ai_review.models import JobStage
from app.modules.experiments.service import ExperimentService, MaterialSpec
from app.modules.files.service import FileObjectRef, FileService
from app.modules.reports.parsing import SECTIONS_KEY, section_plain_text
from app.modules.reports.service import ReportService, ReportStepSnapshot


@dataclass(frozen=True, slots=True)
class MaterialArtifact:
    material_id: int
    kind: str
    title: str
    file_id: int | None
    document: ParsedDocument | None


@dataclass(frozen=True, slots=True)
class CandidateEvidence:
    source: str
    kind: str
    report_version: int | None
    section_key: str | None
    file_id: int | None
    page: int | None
    start_offset: int | None
    end_offset: int | None
    locator: dict[str, Any] | None
    excerpt: str


_MATERIAL_ARTIFACTS: dict[tuple[int, int], tuple[MaterialArtifact, ...]] = {}
_EVIDENCE_ARTIFACTS: dict[tuple[int, int], tuple[CandidateEvidence, ...]] = {}


def parsed_materials_for(job_id: int, item_id: int) -> tuple[MaterialArtifact, ...]:
    return _MATERIAL_ARTIFACTS.get((job_id, item_id), ())


def candidate_evidences_for(job_id: int, item_id: int) -> tuple[CandidateEvidence, ...]:
    return _EVIDENCE_ARTIFACTS.get((job_id, item_id), ())


def clear_artifacts() -> None:
    """清空进程内解析产物缓存，只给测试用。"""
    _MATERIAL_ARTIFACTS.clear()
    _EVIDENCE_ARTIFACTS.clear()


def _runtime_storage(settings: Settings) -> StorageClient:
    return S3Storage.from_settings(settings)


def _runtime_parser(settings: Settings) -> CompositeDocumentParser:
    return CompositeDocumentParser.from_settings(settings)


def _load_materials_and_refs(
    experiment_id: int, storage: StorageClient
) -> tuple[tuple[MaterialSpec, ...], dict[int, FileObjectRef]]:
    with session_scope() as db:
        specs = ExperimentService(db).materials_for_experiment(experiment_id)
        file_service = FileService(db, storage)
        refs: dict[int, FileObjectRef] = {}
        for spec in specs:
            if spec.file_id is None:
                continue
            ref = file_service.object_ref(spec.file_id)
            if ref is not None:
                refs[spec.file_id] = ref
        return specs, refs


def _load_report_and_ref(
    report_id: int, version: int, storage: StorageClient
) -> tuple[ReportStepSnapshot | None, FileObjectRef | None]:
    with session_scope() as db:
        snap = ReportService(db).report_snapshot_for_step(report_id, version)
        if snap is None or snap.file_id is None:
            return snap, None
        ref = FileService(db, storage).object_ref(snap.file_id)
        return snap, ref


def _fetch_and_parse(
    storage: StorageClient,
    parser: CompositeDocumentParser,
    ref: FileObjectRef,
) -> ParsedDocument:
    try:
        raw_bytes = storage.get(ref.storage_key)
    except StorageUnavailable as exc:
        raise steps.StepTransientError(f"读取对象存储失败：{exc}") from exc
    except ObjectNotFound as exc:
        raise steps.StepPermanentError(
            "AI_FILE_MISSING", f"对象存储中找不到文件 {ref.storage_key}"
        ) from exc

    try:
        return parser.extract(raw_bytes, content_type=ref.content_type, filename=ref.name)
    except ParsingTransientError as exc:
        raise steps.StepTransientError(f"文档解析暂时失败：{exc}") from exc
    except ParsingPermanentError as exc:
        raise steps.StepPermanentError("AI_DOCUMENT_UNREADABLE", f"文档无法解析：{exc}") from exc


def _excerpt(text: str, limit: int = 200) -> str:
    compact = text.strip()
    if len(compact) <= limit:
        return compact
    return compact[: limit - 1] + "…"


def extract_evidences_from_content(
    content: Mapping[str, object],
    *,
    report_version: int,
    fallback_file_id: int | None = None,
) -> tuple[CandidateEvidence, ...]:
    """从结构化 ``report_versions.content`` 提取带定位锚点的候选证据。"""
    raw_sections = content.get(SECTIONS_KEY)
    entries: list[tuple[str, object]] = []
    if isinstance(raw_sections, Mapping):
        entries = [(str(k), v) for k, v in raw_sections.items()]
    elif isinstance(raw_sections, list):
        for item in raw_sections:
            if isinstance(item, Mapping) and "key" in item:
                entries.append((str(item["key"]), item))

    parsed_meta = content.get("parsed_meta")
    meta_file_id = (
        int(parsed_meta["file_id"])
        if isinstance(parsed_meta, Mapping) and isinstance(parsed_meta.get("file_id"), int)
        else fallback_file_id
    )

    items: list[CandidateEvidence] = []
    for section_key, section_node in entries:
        plain = section_plain_text(section_node)
        cursor = 0
        blocks = section_node.get("blocks") if isinstance(section_node, Mapping) else None
        if isinstance(blocks, list) and blocks:
            for raw_block in blocks:
                if not isinstance(raw_block, Mapping):
                    continue
                kind = str(raw_block.get("kind", "TEXT")).upper()
                text = str(raw_block.get("content", "") or "")
                block_id = raw_block.get("block_id")
                page = raw_block.get("page")
                raw_bbox = raw_block.get("bbox")
                locator: dict[str, Any] = {}
                if isinstance(block_id, str) and block_id:
                    locator["block_id"] = block_id
                if kind in {"TEXT", "FORMULA"}:
                    start_off: int | None = None
                    end_off: int | None = None
                    if text:
                        idx = plain.find(text, cursor)
                        if idx >= 0:
                            start_off = idx
                            end_off = idx + len(text)
                            cursor = end_off
                    items.append(
                        CandidateEvidence(
                            source="REPORT",
                            kind=kind,
                            report_version=report_version,
                            section_key=section_key,
                            file_id=meta_file_id if page is not None else None,
                            page=int(page) if isinstance(page, int) else None,
                            start_offset=start_off,
                            end_offset=end_off,
                            locator=locator or None,
                            excerpt=_excerpt(text),
                        )
                    )
                elif kind == "TABLE":
                    metadata = raw_block.get("metadata")
                    if isinstance(metadata, Mapping) and isinstance(metadata.get("rows"), list):
                        locator["row"] = 0
                    if isinstance(raw_bbox, Mapping):
                        locator["bbox"] = dict(raw_bbox)
                    items.append(
                        CandidateEvidence(
                            source="REPORT",
                            kind="TABLE",
                            report_version=report_version,
                            section_key=section_key,
                            file_id=meta_file_id if page is not None else None,
                            page=int(page) if isinstance(page, int) else None,
                            start_offset=None,
                            end_offset=None,
                            locator=locator or None,
                            excerpt=_excerpt(text),
                        )
                    )
                elif kind == "CODE":
                    line_count = max(1, len(text.splitlines()))
                    locator["line_from"] = 1
                    locator["line_to"] = line_count
                    items.append(
                        CandidateEvidence(
                            source="REPORT",
                            kind="CODE",
                            report_version=report_version,
                            section_key=section_key,
                            file_id=meta_file_id if page is not None else None,
                            page=int(page) if isinstance(page, int) else None,
                            start_offset=None,
                            end_offset=None,
                            locator=locator,
                            excerpt=_excerpt(text),
                        )
                    )
                elif kind == "IMAGE":
                    if isinstance(raw_bbox, Mapping):
                        locator["bbox"] = dict(raw_bbox)
                    else:
                        locator["bbox"] = None
                    items.append(
                        CandidateEvidence(
                            source="REPORT",
                            kind="IMAGE",
                            report_version=report_version,
                            section_key=section_key,
                            file_id=meta_file_id,
                            page=int(page) if isinstance(page, int) else None,
                            start_offset=None,
                            end_offset=None,
                            locator=locator,
                            excerpt=_excerpt(text or "[实验图片]"),
                        )
                    )
        elif plain:
            items.append(
                CandidateEvidence(
                    source="REPORT",
                    kind="TEXT",
                    report_version=report_version,
                    section_key=section_key,
                    file_id=None,
                    page=None,
                    start_offset=0,
                    end_offset=len(plain),
                    locator=None,
                    excerpt=_excerpt(plain),
                )
            )
    return tuple(items)


@steps.register(JobStage.MATERIAL_PARSE)
def parse_materials_step(ctx: steps.StepContext) -> None:
    """``MATERIAL_PARSE``：提取实验课件与指导材料结构化内容与位置。"""
    settings = get_settings()
    storage = _runtime_storage(settings)
    parser = _runtime_parser(settings)
    specs, refs = _load_materials_and_refs(ctx.experiment_id, storage)

    artifacts: list[MaterialArtifact] = []
    for spec in specs:
        doc: ParsedDocument | None = None
        if spec.file_id is not None:
            ref = refs.get(spec.file_id)
            if ref is None:
                raise steps.StepPermanentError(
                    "AI_FILE_MISSING", f"实验材料文件 {spec.file_id} 不存在或未就绪"
                )
            doc = _fetch_and_parse(storage, parser, ref)
        artifacts.append(
            MaterialArtifact(
                material_id=spec.material_id,
                kind=spec.kind,
                title=spec.title,
                file_id=spec.file_id,
                document=doc,
            )
        )
    _MATERIAL_ARTIFACTS[(ctx.job_id, ctx.item_id)] = tuple(artifacts)


@steps.register(JobStage.EVIDENCE_EXTRACT)
def extract_evidence_step(ctx: steps.StepContext) -> None:
    """``EVIDENCE_EXTRACT``：从提交版报告正文或原件提取带定位锚点的候选证据。"""
    settings = get_settings()
    storage = _runtime_storage(settings)
    parser = _runtime_parser(settings)
    snapshot, file_ref = _load_report_and_ref(ctx.report_id, ctx.report_version, storage)
    if snapshot is None:
        raise steps.StepPermanentError(
            "AI_REPORT_NOT_FOUND",
            f"报告 {ctx.report_id} v{ctx.report_version} 快照不存在",
        )

    evidences = extract_evidences_from_content(
        snapshot.content,
        report_version=snapshot.version,
        fallback_file_id=snapshot.file_id,
    )
    if not evidences and file_ref is not None:
        doc = _fetch_and_parse(storage, parser, file_ref)
        evidences = tuple(
            CandidateEvidence(
                source="REPORT",
                kind=block.kind,
                report_version=snapshot.version,
                section_key=None,
                file_id=snapshot.file_id,
                page=block.page,
                start_offset=None,
                end_offset=None,
                locator={
                    "block_id": block.block_id,
                    **({"bbox": block.bbox.to_dict()} if block.bbox else {}),
                },
                excerpt=_excerpt(block.content),
            )
            for block in doc.blocks
        )
    _EVIDENCE_ARTIFACTS[(ctx.job_id, ctx.item_id)] = evidences
