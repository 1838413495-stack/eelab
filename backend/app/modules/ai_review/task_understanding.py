"""Provider-neutral prompt building and strict structured output parsing for #13."""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from pydantic import ValidationError

from app.core.ai import ChatMessage, ModelProviderError, ModelRequest
from app.core.ai_gateway import ModelGateway
from app.core.errors import AppError, ErrorCode
from app.modules.ai_review.task_schemas import (
    ModelTaskUnderstandingOutput,
    ParsedMaterialDocument,
)
from app.modules.experiments.errors import AiTaskErrorCode
from app.modules.experiments.models import SectionAnswerType, TaskFieldKind, TaskFieldStatus

TASK_UNDERSTANDING_OPERATION = "task.understand"

_SYSTEM_PROMPT = """你是高校电子信息类实验教学的结构化任务理解助手。
你的任务是根据已解析的实验指导材料块（不得猜测或编造未在材料中出现的事实），提取结构化实验任务并生成实验报告模板草案。

必须严格输出单个 JSON 对象（不要使用 Markdown 代码块，不要输出额外说明文字），顶层结构如下：
{
  "title": "实验任务名称（<=128字）",
  "summary": "简要摘要（<=500字，或 null）",
  "overall_confidence": 0.0到1.0之间小数,
  "fields": [
    {
      "field_kind": "PURPOSE|PRINCIPLE|OPERATION_REQUIREMENTS|...",
      "status": "PRESENT|MISSING|UNCERTAIN",
      "content": "当 status=PRESENT 时必填；当 status=MISSING 时必须为 null",
      "confidence": 0.0到1.0之间小数,
      "uncertainty_reason": "MISSING/UNCERTAIN 时必填；PRESENT 时可为 null",
      "evidences": [
        {
          "material_id": integer或null,
          "file_id": integer或null,
          "block_id": "输入块中的 block_id",
          "page": integer或null,
          "section_path": "章节路径或null",
          "start_offset": integer或null,
          "end_offset": integer或null,
          "bbox": {"x": 0..1, "y": 0..1, "w": 0..1, "h": 0..1} 或 null,
          "excerpt": "引用原文片段",
          "confidence": 0.0到1.0之间小数
        }
      ]
    }
  ],
  "template": {
    "name": "报告模板名称（<=128字）",
    "instructions": "报告编写总说明或 null",
    "sections": [
      {
        "key": "小写蛇形唯一标识，如 purpose",
        "title": "章节标题",
        "guidance": "作答指引或 null",
        "answer_type": "TEXT|FORMULA|DATA_TABLE|CIRCUIT_IMAGE|WAVEFORM_IMAGE|CODE|ATTACHMENT",
        "required": true或false,
        "sort_order": 从0开始的整数
      }
    ]
  }
}

硬性约束：
1. fields 必须不重不漏包含全部 6 种 field_kind：
   PURPOSE、PRINCIPLE、OPERATION_REQUIREMENTS、KEY_PARAMETERS、DATA_RECORDING、REPORT_REQUIREMENTS。
2. 材料中找不到依据的内容必须标记为 MISSING（content=null）或 UNCERTAIN，
   禁止脑补或猜测数值、器材参数、电路指标或要求。
3. 每条 PRESENT 字段至少附带一条 evidences，
   且 block_id/page/section_path/offset 等锚点必须忠实引用输入材料块。
"""


class StructuredOutputValidationError(AppError):
    """Raised when the model response cannot be parsed or validated against the schema."""

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(
            AiTaskErrorCode.AI_STRUCTURED_OUTPUT_INVALID.value,
            message,
            status_code=502,
            details=details,
        )


def build_task_understanding_request(
    materials: Sequence[ParsedMaterialDocument],
    *,
    experiment_title: str | None = None,
    model: str | None = None,
) -> ModelRequest:
    if not materials:
        raise ValueError("materials must not be empty")

    serialized_materials = [
        {
            "material_id": doc.material_id,
            "file_id": doc.file_id,
            "title": doc.title,
            "source_kind": doc.source_kind,
            "parser_version": doc.parser_version,
            "blocks": [block.model_dump(mode="json") for block in doc.blocks],
        }
        for doc in materials
    ]
    user_payload = {
        "experiment_title": experiment_title,
        "required_fields": [kind.value for kind in TaskFieldKind],
        "field_statuses": [status.value for status in TaskFieldStatus],
        "section_answer_types": [answer_type.value for answer_type in SectionAnswerType],
        "materials": serialized_materials,
    }
    return ModelRequest(
        messages=[
            ChatMessage(role="system", content=_SYSTEM_PROMPT),
            ChatMessage(
                role="user",
                content=json.dumps(user_payload, ensure_ascii=False, separators=(",", ":")),
            ),
        ],
        model=model,
        temperature=0.0,
    )


def parse_task_understanding_output(
    raw_content: str,
    materials: Sequence[ParsedMaterialDocument],
) -> ModelTaskUnderstandingOutput:
    stripped = raw_content.strip()
    if not stripped:
        raise StructuredOutputValidationError("模型返回为空，无法解析任务理解结构")

    try:
        parsed_json = json.loads(stripped)
    except json.JSONDecodeError as exc:
        raise StructuredOutputValidationError(
            "模型返回不是合法 JSON",
            details={"reason": str(exc)},
        ) from exc

    if not isinstance(parsed_json, dict):
        raise StructuredOutputValidationError("模型返回顶层必须是 JSON 对象")

    try:
        result = ModelTaskUnderstandingOutput.model_validate(parsed_json)
    except ValidationError as exc:
        raise StructuredOutputValidationError(
            "模型返回结构化字段校验失败",
            details={"errors": exc.errors(include_url=False)},
        ) from exc

    known_blocks = {block.block_id: block for document in materials for block in document.blocks}
    for field in result.fields:
        for evidence in field.evidences:
            if evidence.block_id is not None and evidence.block_id not in known_blocks:
                raise StructuredOutputValidationError(
                    "模型引用了不存在的材料块标识",
                    details={
                        "field_kind": field.field_kind.value,
                        "block_id": evidence.block_id,
                    },
                )
    return result


class TaskUnderstandingAnalyzer:
    """Builds prompts, invokes ModelGateway, and enforces strict structured outputs."""

    def __init__(self, gateway: ModelGateway) -> None:
        self.gateway = gateway

    def analyze(
        self,
        materials: Sequence[ParsedMaterialDocument],
        *,
        experiment_title: str | None = None,
        model: str | None = None,
        actor_user_id: int | None = None,
    ) -> ModelTaskUnderstandingOutput:
        request = build_task_understanding_request(
            materials,
            experiment_title=experiment_title,
            model=model,
        )
        try:
            response = self.gateway.complete(
                request,
                operation=TASK_UNDERSTANDING_OPERATION,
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

        return parse_task_understanding_output(response.content, materials)
