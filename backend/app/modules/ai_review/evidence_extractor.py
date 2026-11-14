"""多模态证据抽取器：构造 provider-neutral 请求、经 ModelGateway 调用并严格校验输出。"""

from __future__ import annotations

import json
from collections.abc import Sequence
from decimal import Decimal
from typing import Any

from pydantic import ValidationError

from app.core.ai import ChatMessage, ContentBlock, ModelProviderError, ModelRequest
from app.core.ai_gateway import ModelGateway
from app.core.errors import AppError, ErrorCode
from app.modules.ai_review.errors import AiReviewErrorCode
from app.modules.ai_review.evidence_schemas import (
    ArtifactMediaKind,
    EvidenceAnchor,
    ExtractedUncertaintySignal,
    ImageBBox,
    ModelEvidenceExtractionOutput,
    ParsedReportArtifact,
    ParsedReportBlock,
    TheoreticalTargetSpec,
)
from app.modules.ai_review.models import EvidenceKind, UncertaintySeverity

EVIDENCE_EXTRACT_OPERATION = "evidence.extract"

_SYSTEM_PROMPT = """你是高校电子信息类实验报告的多模态证据抽取助手。
你的职责是从固定版本实验报告的结构化块（正文、表格、公式、电路图、Multisim 截图、示波器波形图）
中提取可核查的客观事实与证据锚点，禁止直接输出评分或捏造未出现的观测。

必须严格输出单个 JSON 对象（不要使用 Markdown 代码块或附加说明），格式如下：
{
  "summary": "报告多模态证据摘要（<=1000字）",
  "circuits": [
    {
      "block_id": "来源输入块 block_id",
      "topology_label": "电路拓扑/方案名称，例如 RC低通滤波器 / 反相比例放大器",
      "components": {"R1": "10kohm"},
      "operating_conditions": {"Vin_pp": "2V"},
      "notes": "可观察电路特征或 null",
      "confidence": 0.0到1.0之间小数,
      "anchors": [EvidenceAnchor]
    }
  ],
  "measurements": [
    {
      "measurement_key": "对应目标键或测量量标识",
      "quantity_name": "物理量名称",
      "value": 数值或 null,
      "unit": "单位或 null",
      "raw_text": "原始读数文本",
      "condition_tags": {"freq": "1kHz"},
      "confidence": 0.0到1.0之间小数,
      "anchors": [EvidenceAnchor]
    }
  ],
  "formulas": [
    {
      "formula_key": "公式标识",
      "expression": "公式表达式",
      "variables": {"R": "10kohm"},
      "confidence": 0.0到1.0之间小数,
      "anchors": [EvidenceAnchor]
    }
  ],
  "waveforms": [
    {
      "block_id": "来源输入块 block_id",
      "channel": "CH1",
      "metrics": {"Vpp": "2.0V", "freq": "1.0kHz"},
      "confidence": 0.0到1.0之间小数,
      "anchors": [EvidenceAnchor]
    }
  ],
  "uncertainties": [
    {
      "code": "UNCERTAINTY_CODE",
      "reason": "无法可靠识别或缺失依据的说明",
      "severity": "LOW|MEDIUM|HIGH",
      "dimension_key": "相关维度 key 或 null",
      "block_id": "相关 block_id 或 null",
      "anchors": [EvidenceAnchor]
    }
  ]
}

EvidenceAnchor 结构：
{
  "block_id": "必须来自输入 blocks[].block_id",
  "source": "REPORT|MATERIAL",
  "kind": "TEXT|FORMULA|TABLE|CODE|IMAGE",
  "section_key": "章节键或 null",
  "file_id": integer或null,
  "page": integer或null,
  "start_offset": integer或null,
  "end_offset": integer或null,
  "bbox": {"x": 0..1, "y": 0..1, "w": 0..1, "h": 0..1} 或 null,
  "table_cell": {"row": 0, "column": 0, "header": "列名"} 或 null,
  "code_range": {"line_from": 1, "line_to": 5} 或 null,
  "excerpt": "忠实截取的原文/单元格/识别片段"
}

硬性原则：
1. 每条观测事实必须携带至少一条忠实引用输入 block_id 与位置锚点的 EvidenceAnchor。
2. 对清晰度不足、截断或无法识别的电路图/波形图，必须记录 uncertainties，禁止猜测读数。
3. 不输出最终得分，也不把单一参考电路作为唯一正确拓扑。
"""


class EvidenceStructuredOutputError(AppError):
    """模型返回无法解析、不符合 schema 或缺少有效证据锚点时抛出。"""

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(
            AiReviewErrorCode.AI_STRUCTURED_OUTPUT_INVALID.value,
            message,
            status_code=502,
            details=details,
        )


def build_multimodal_content_blocks(
    artifact: ParsedReportArtifact,
    targets: Sequence[TheoreticalTargetSpec],
) -> tuple[list[ContentBlock], list[ParsedReportBlock]]:
    """将解析块转换为供应商无关的多模态内容块，同时分离不可识别图片。"""
    unreadable_blocks: list[ParsedReportBlock] = []
    blocks_metadata: list[dict[str, Any]] = []
    image_blocks: list[ContentBlock] = []

    for block in artifact.blocks:
        if block.unreadable:
            unreadable_blocks.append(block)

        blocks_metadata.append(
            {
                "block_id": block.block_id,
                "source": block.source.value,
                "media_kind": block.media_kind.value,
                "section_key": block.section_key,
                "file_id": block.file_id,
                "page": block.page,
                "start_offset": block.start_offset,
                "end_offset": block.end_offset,
                "bbox": block.bbox.model_dump(mode="json") if block.bbox else None,
                "table_headers": block.table_headers,
                "table_rows": block.table_rows,
                "code_range": (
                    block.code_range.model_dump(mode="json") if block.code_range else None
                ),
                "text": block.text,
                "formula_latex": block.formula_latex,
                "ocr_confidence": (
                    str(block.ocr_confidence) if block.ocr_confidence is not None else None
                ),
                "unreadable": block.unreadable,
                "unreadable_reason": block.unreadable_reason,
            }
        )

        if (
            block.media_kind
            in {
                ArtifactMediaKind.CIRCUIT_IMAGE,
                ArtifactMediaKind.MULTISIM_IMAGE,
                ArtifactMediaKind.OSCILLOSCOPE_IMAGE,
                ArtifactMediaKind.IMAGE,
            }
            and block.image_ref
            and not block.unreadable
        ):
            image_blocks.append(
                {
                    "type": "image",
                    "image_ref": block.image_ref,
                    "mime_type": block.image_mime_type,
                    "block_id": block.block_id,
                    "media_kind": block.media_kind.value,
                    "page": block.page,
                    "bbox": block.bbox.model_dump(mode="json") if block.bbox else None,
                }
            )

    context_payload = {
        "report_id": artifact.report_id,
        "report_version": artifact.report_version,
        "parser_version": artifact.parser_version,
        "targets": [
            {
                "target_key": target.target_key,
                "quantity_name": target.quantity_name,
                "expected_unit": target.expected_unit,
                "allowed_topologies": target.allowed_topologies,
                "required_conditions": target.required_conditions,
            }
            for target in targets
        ],
        "blocks": blocks_metadata,
    }
    content_blocks: list[ContentBlock] = [
        {
            "type": "text",
            "text": json.dumps(context_payload, ensure_ascii=False, separators=(",", ":")),
        },
        *image_blocks,
    ]
    return content_blocks, unreadable_blocks


def build_evidence_extraction_request(
    artifact: ParsedReportArtifact,
    targets: Sequence[TheoreticalTargetSpec],
    *,
    model: str | None = None,
) -> tuple[ModelRequest, list[ParsedReportBlock]]:
    content_blocks, unreadable_blocks = build_multimodal_content_blocks(artifact, targets)
    request = ModelRequest(
        messages=[
            ChatMessage(role="system", content=_SYSTEM_PROMPT),
            ChatMessage(role="user", content=content_blocks),
        ],
        model=model,
        temperature=0.0,
    )
    return request, unreadable_blocks


def parse_and_validate_extraction_output(
    raw_content: str,
    artifact: ParsedReportArtifact,
) -> ModelEvidenceExtractionOutput:
    stripped = raw_content.strip()
    if not stripped:
        raise EvidenceStructuredOutputError("模型返回为空，无法解析多模态证据")

    try:
        parsed_json = json.loads(stripped)
    except json.JSONDecodeError as exc:
        raise EvidenceStructuredOutputError(
            "模型返回不是合法 JSON",
            details={"reason": str(exc)},
        ) from exc

    if not isinstance(parsed_json, dict):
        raise EvidenceStructuredOutputError("模型返回顶层必须是 JSON 对象")

    try:
        output = ModelEvidenceExtractionOutput.model_validate(parsed_json)
    except ValidationError as exc:
        raise EvidenceStructuredOutputError(
            "模型返回多模态证据结构校验失败",
            details={"errors": exc.errors(include_url=False)},
        ) from exc

    known_blocks = {block.block_id: block for block in artifact.blocks}
    _validate_all_anchors(output, known_blocks)
    return output


def _validate_all_anchors(
    output: ModelEvidenceExtractionOutput,
    known_blocks: dict[str, ParsedReportBlock],
) -> None:
    anchor_groups: list[tuple[str, Sequence[EvidenceAnchor]]] = []
    for circuit in output.circuits:
        if circuit.block_id not in known_blocks:
            raise EvidenceStructuredOutputError(
                "电路观察引用了不存在的块标识",
                details={"block_id": circuit.block_id},
            )
        anchor_groups.append(("circuits", circuit.anchors))
    for measurement in output.measurements:
        anchor_groups.append(("measurements", measurement.anchors))
    for formula in output.formulas:
        anchor_groups.append(("formulas", formula.anchors))
    for waveform in output.waveforms:
        if waveform.block_id not in known_blocks:
            raise EvidenceStructuredOutputError(
                "波形观察引用了不存在的块标识",
                details={"block_id": waveform.block_id},
            )
        anchor_groups.append(("waveforms", waveform.anchors))
    for uncertainty in output.uncertainties:
        if uncertainty.block_id is not None and uncertainty.block_id not in known_blocks:
            raise EvidenceStructuredOutputError(
                "不确定项引用了不存在的块标识",
                details={"block_id": uncertainty.block_id},
            )
        anchor_groups.append(("uncertainties", uncertainty.anchors))

    for category, anchors in anchor_groups:
        for anchor in anchors:
            block = known_blocks.get(anchor.block_id)
            if block is None:
                raise EvidenceStructuredOutputError(
                    "证据锚点引用了不存在的块标识",
                    details={"category": category, "block_id": anchor.block_id},
                )
            if anchor.source is not block.source:
                raise EvidenceStructuredOutputError(
                    "证据锚点来源与输入解析块不一致",
                    details={
                        "block_id": anchor.block_id,
                        "expected_source": block.source.value,
                        "actual_source": anchor.source.value,
                    },
                )
            expected_kind = _expected_evidence_kind(block.media_kind)
            if anchor.kind is not expected_kind:
                raise EvidenceStructuredOutputError(
                    "证据类型与输入解析块不一致",
                    details={
                        "block_id": anchor.block_id,
                        "expected_kind": expected_kind.value,
                        "actual_kind": anchor.kind.value,
                    },
                )
            _validate_anchor_coordinates(anchor, block, category=category)


def _expected_evidence_kind(media_kind: ArtifactMediaKind) -> EvidenceKind:
    return {
        ArtifactMediaKind.TEXT: EvidenceKind.TEXT,
        ArtifactMediaKind.TABLE: EvidenceKind.TABLE,
        ArtifactMediaKind.FORMULA: EvidenceKind.FORMULA,
        ArtifactMediaKind.CODE: EvidenceKind.CODE,
        ArtifactMediaKind.CIRCUIT_IMAGE: EvidenceKind.IMAGE,
        ArtifactMediaKind.MULTISIM_IMAGE: EvidenceKind.IMAGE,
        ArtifactMediaKind.OSCILLOSCOPE_IMAGE: EvidenceKind.IMAGE,
        ArtifactMediaKind.IMAGE: EvidenceKind.IMAGE,
    }[media_kind]


def _validate_anchor_coordinates(
    anchor: EvidenceAnchor,
    block: ParsedReportBlock,
    *,
    category: str,
) -> None:
    fields = (
        ("section_key", anchor.section_key, block.section_key),
        ("file_id", anchor.file_id, block.file_id),
        ("page", anchor.page, block.page),
    )
    for field_name, actual, expected in fields:
        if actual is not None and actual != expected:
            raise EvidenceStructuredOutputError(
                "证据锚点位置与输入解析块不一致",
                details={
                    "category": category,
                    "block_id": block.block_id,
                    "field": field_name,
                    "expected": expected,
                    "actual": actual,
                },
            )

    if anchor.start_offset is not None or anchor.end_offset is not None:
        if block.start_offset is None or block.end_offset is None:
            raise EvidenceStructuredOutputError(
                "证据锚点提供了输入块没有的文本 offset",
                details={"category": category, "block_id": block.block_id},
            )
        if (
            anchor.start_offset is None
            or anchor.end_offset is None
            or anchor.start_offset < block.start_offset
            or anchor.end_offset > block.end_offset
        ):
            raise EvidenceStructuredOutputError(
                "证据文本 offset 不在输入解析块范围内",
                details={
                    "category": category,
                    "block_id": block.block_id,
                    "expected_range": [block.start_offset, block.end_offset],
                    "actual_range": [anchor.start_offset, anchor.end_offset],
                },
            )

    if anchor.code_range is not None and (
        block.code_range is None
        or anchor.code_range.line_from < block.code_range.line_from
        or anchor.code_range.line_to > block.code_range.line_to
    ):
        raise EvidenceStructuredOutputError(
            "证据代码行范围不在输入解析块范围内",
            details={"category": category, "block_id": block.block_id},
        )

    if anchor.bbox is not None and (
        block.bbox is None or not _bbox_contains(block.bbox, anchor.bbox)
    ):
        raise EvidenceStructuredOutputError(
            "证据图片框不在输入解析块范围内",
            details={"category": category, "block_id": block.block_id},
        )
    if block.media_kind is ArtifactMediaKind.TABLE and anchor.table_cell is None:
        raise EvidenceStructuredOutputError(
            "表格证据必须携带 table_cell 定位",
            details={"category": category, "block_id": block.block_id},
        )


def _bbox_contains(outer: ImageBBox, inner: ImageBBox) -> bool:
    return (
        inner.x >= outer.x
        and inner.y >= outer.y
        and inner.x + inner.w <= outer.x + outer.w
        and inner.y + inner.h <= outer.y + outer.h
    )


def collect_extraction_uncertainties(
    output: ModelEvidenceExtractionOutput,
    artifact: ParsedReportArtifact,
    *,
    low_confidence_threshold: Decimal,
) -> list[ExtractedUncertaintySignal]:
    signals = list(output.uncertainties)
    blocks_by_id = {block.block_id: block for block in artifact.blocks}

    for block in artifact.blocks:
        if block.unreadable:
            signals.append(
                ExtractedUncertaintySignal(
                    code="IMAGE_UNREADABLE",
                    reason=block.unreadable_reason or f"解析块 {block.block_id} 内容不可识别",
                    severity=UncertaintySeverity.HIGH,
                    block_id=block.block_id,
                    anchors=[_anchor_from_block(block, excerpt="不可识别内容")],
                )
            )
        if (
            block.ocr_confidence is not None
            and block.ocr_confidence < low_confidence_threshold
        ):
            signals.append(
                ExtractedUncertaintySignal(
                    code="OCR_LOW_CONFIDENCE",
                    reason=(
                        f"解析块 {block.block_id} OCR 置信度 {block.ocr_confidence} "
                        f"低于阈值 {low_confidence_threshold}"
                    ),
                    severity=UncertaintySeverity.MEDIUM,
                    block_id=block.block_id,
                    anchors=[
                        _anchor_from_block(
                            block,
                            excerpt=(block.text or block.formula_latex or block.block_id)[:200],
                        )
                    ],
                )
            )

    for circuit in output.circuits:
        if circuit.confidence < low_confidence_threshold:
            signals.append(
                ExtractedUncertaintySignal(
                    code="CIRCUIT_LOW_CONFIDENCE",
                    reason=(
                        f"电路识别 {circuit.topology_label} 置信度 {circuit.confidence} "
                        f"低于阈值 {low_confidence_threshold}"
                    ),
                    severity=UncertaintySeverity.MEDIUM,
                    block_id=circuit.block_id,
                    anchors=circuit.anchors,
                )
            )

    for measurement in output.measurements:
        if measurement.confidence < low_confidence_threshold:
            signals.append(
                ExtractedUncertaintySignal(
                    code="MEASUREMENT_LOW_CONFIDENCE",
                    reason=(
                        f"测量项 {measurement.quantity_name} 置信度 {measurement.confidence} "
                        f"低于阈值 {low_confidence_threshold}"
                    ),
                    severity=UncertaintySeverity.MEDIUM,
                    block_id=measurement.anchors[0].block_id if measurement.anchors else None,
                    anchors=measurement.anchors,
                )
            )

    for waveform in output.waveforms:
        if waveform.confidence < low_confidence_threshold:
            waveform_block = blocks_by_id.get(waveform.block_id)
            anchors = waveform.anchors or (
                [_anchor_from_block(waveform_block, excerpt="低置信波形图")]
                if waveform_block is not None
                else []
            )
            signals.append(
                ExtractedUncertaintySignal(
                    code="WAVEFORM_LOW_CONFIDENCE",
                    reason=(
                        f"示波器波形 {waveform.channel} 置信度 {waveform.confidence} "
                        f"低于阈值 {low_confidence_threshold}"
                    ),
                    severity=UncertaintySeverity.MEDIUM,
                    block_id=waveform.block_id,
                    anchors=anchors,
                )
            )

    return signals


def _anchor_from_block(block: ParsedReportBlock, *, excerpt: str) -> EvidenceAnchor:
    kind_map = {
        ArtifactMediaKind.TEXT: EvidenceKind.TEXT,
        ArtifactMediaKind.TABLE: EvidenceKind.TABLE,
        ArtifactMediaKind.FORMULA: EvidenceKind.FORMULA,
        ArtifactMediaKind.CODE: EvidenceKind.CODE,
        ArtifactMediaKind.CIRCUIT_IMAGE: EvidenceKind.IMAGE,
        ArtifactMediaKind.MULTISIM_IMAGE: EvidenceKind.IMAGE,
        ArtifactMediaKind.OSCILLOSCOPE_IMAGE: EvidenceKind.IMAGE,
        ArtifactMediaKind.IMAGE: EvidenceKind.IMAGE,
    }
    return EvidenceAnchor(
        block_id=block.block_id,
        source=block.source,
        kind=kind_map[block.media_kind],
        section_key=block.section_key,
        file_id=block.file_id,
        page=block.page,
        start_offset=block.start_offset,
        end_offset=block.end_offset,
        bbox=block.bbox,
        code_range=block.code_range,
        excerpt=excerpt,
    )


class MultimodalEvidenceExtractor:
    """Builds provider-neutral multimodal requests and enforces strict extraction output."""

    def __init__(self, gateway: ModelGateway) -> None:
        self.gateway = gateway

    def extract(
        self,
        artifact: ParsedReportArtifact,
        targets: Sequence[TheoreticalTargetSpec],
        *,
        model: str | None = None,
        actor_user_id: int | None = None,
    ) -> ModelEvidenceExtractionOutput:
        request, _ = build_evidence_extraction_request(artifact, targets, model=model)
        try:
            response = self.gateway.complete(
                request,
                operation=EVIDENCE_EXTRACT_OPERATION,
                actor_user_id=actor_user_id,
            )
        except ModelProviderError as exc:
            code = (
                ErrorCode.AI_PROVIDER_TIMEOUT
                if exc.error_code == ErrorCode.AI_PROVIDER_TIMEOUT.value
                else ErrorCode.AI_PROVIDER_UNAVAILABLE
            )
            raise AppError(
                code,
                "模型服务暂不可用，请稍后重试",
                status_code=503,
            ) from exc

        return parse_and_validate_extraction_output(response.content, artifact)
