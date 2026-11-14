"""量规评分的纯逻辑（issue #15）：提示词构造、严格解析、确定性聚合。

三条口径来自 docs/evidence-schema.md 第 1/4 节与建设目标 5，实现时别凭感觉改：

- **模型只出维度判断，总分由服务端按权重重算**。模型自报的"总分"不存在这条链路上，
  聚合公式（比例 × 权重）在这里是唯一实现点，#16/#17 读的都是落库后的结果。
- **置信度阈值与证据约束在服务端强制执行**。模型即便给出高分，缺证据或低于阈值一律降为
  ``NEEDS_HUMAN_REVIEW`` 并补封闭集内的不确定项——AI 不许无依据地判断，也不许把没把握的
  分数留给前端去"看着办"。
- 结构性违约（未知维度键、重复评分、非法 JSON、verdict/score 配对错误）整行拒收：
  这说明输出根本不在契约上，逐维降级反而会拼出一个谁也解释不了的"部分结果"。
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from pydantic import ValidationError

from app.core.ai import ChatMessage, ModelRequest
from app.modules.ai_review.models import ScoreVerdict, UncertaintySeverity
from app.modules.ai_review.rubric_schemas import (
    ModelDimensionScore,
    ModelScoringOutput,
    ModelUncertaintySignal,
)

#: 一次调用最多带这么多条候选证据；再多提示词就比报告还长了。
MAX_PROMPT_EVIDENCES = 200

_TWO_PLACES = Decimal("0.01")
_FOUR_PLACES = Decimal("0.0001")
_HUNDRED = Decimal("100")

SYSTEM_PROMPT = (
    "你是高校电子类实验报告的评分助手。依据教师确认的评分量规，对报告做维度级评价。\n"
    "规则：\n"
    "1. 只输出一个 JSON 对象，不要输出任何其他文字、不要用代码块包裹。\n"
    "2. scores 必须覆盖给定的每一个维度 key，且各出现一次。\n"
    "3. score 是 0 到该维度 max_score 之间的数值（两位小数）；无法可靠判断时"
    " verdict 用 NEEDS_HUMAN_REVIEW 且 score 为 null。\n"
    "4. 每个 SUGGEST 维度必须在 evidence_indexes 里引用至少一条给定证据的 index；"
    "引不出证据就不要给分，改用 NEEDS_HUMAN_REVIEW。\n"
    "5. confidence 是 0 到 1 的小数；把握不足宁低勿高。\n"
    "6. rationale 用中文说明评分依据，不超过 200 字，不得编造证据之外的内容。\n"
    "7. uncertainties 的 code 只能取：UNREADABLE_IMAGE, UNRECOGNIZED_CIRCUIT, VALUE_MISMATCH, "
    "DATA_CONTRADICTION, CONDITION_MISSING, SECTION_MISSING, EVIDENCE_MISSING, "
    "CRITERIA_AMBIGUOUS, LOW_CONFIDENCE。学生采用合理但未预设的方案时用 CRITERIA_AMBIGUOUS，"
    "不要当成扣分理由。\n"
    "8. 你的输出只是建议，最终分数由教师确认。"
)


class ScoringContractError(Exception):
    """模型输出不在契约上。``details`` 只装可安全入库的诊断，不装模型原文。"""

    def __init__(self, message: str, details: Mapping[str, object] | None = None) -> None:
        super().__init__(message)
        self.details: dict[str, object] = dict(details or {})


@dataclass(frozen=True, slots=True)
class ScoringDimension:
    """``MODEL_CALL`` 时点对生效量规版本的快照，SCORING 复用同一份保证不跨事务漂移。"""

    id: int
    key: str
    name: str
    description: str | None
    weight_percent: Decimal
    max_score: Decimal | None
    sort_order: int


@dataclass(frozen=True, slots=True)
class GeneratedUncertainty:
    code: str
    reason: str
    severity: UncertaintySeverity
    dimension_key: str | None


@dataclass(frozen=True, slots=True)
class DimensionOutcome:
    dimension: ScoringDimension
    verdict: ScoreVerdict
    score: Decimal | None
    confidence: Decimal | None
    rationale: str
    evidence_indexes: tuple[int, ...]
    uncertainties: tuple[GeneratedUncertainty, ...]


@dataclass(frozen=True, slots=True)
class ScoringAggregation:
    summary: str
    outcomes: tuple[DimensionOutcome, ...]
    suggested_total_score: Decimal | None
    overall_confidence: Decimal | None


def build_scoring_request(
    *,
    total_score: Decimal,
    dimensions: Sequence[ScoringDimension],
    check_items: Mapping[str, Sequence[Mapping[str, object]]],
    evidence_payload: Sequence[Mapping[str, object]],
    min_confidence: Decimal,
    model: str | None = None,
) -> ModelRequest:
    """维度定义 + 编号证据清单 → 用户消息。清单顺序即 ``evidence_indexes`` 的编号。"""
    truncated = list(evidence_payload[:MAX_PROMPT_EVIDENCES])
    user_payload = {
        "task": "score_report_by_rubric",
        "rubric_total_score": _num(total_score),
        "min_confidence": _num(min_confidence),
        "dimensions": [
            {
                "key": dim.key,
                "name": dim.name,
                "description": dim.description,
                "weight_percent": _num(dim.weight_percent),
                "max_score": _num(dim.max_score) if dim.max_score is not None else None,
                "check_items": [dict(entry) for entry in check_items.get(dim.key, ())],
            }
            for dim in dimensions
        ],
        "evidences": truncated,
        "evidence_truncated": len(evidence_payload) > len(truncated),
        "output_contract": {
            "summary": "string",
            "scores": [
                {
                    "dimension_key": "string",
                    "verdict": "SUGGEST | NEEDS_HUMAN_REVIEW",
                    "score": "number | null",
                    "confidence": "number | null",
                    "rationale": "string",
                    "evidence_indexes": ["int"],
                }
            ],
            "uncertainties": [
                {
                    "code": "string",
                    "reason": "string",
                    "severity": "LOW | MEDIUM | HIGH",
                    "dimension_key": "string | null",
                }
            ],
        },
    }
    return ModelRequest(
        messages=[
            ChatMessage(role="system", content=SYSTEM_PROMPT),
            ChatMessage(
                role="user",
                content=json.dumps(user_payload, ensure_ascii=False, separators=(",", ":")),
            ),
        ],
        model=model,
        temperature=0.0,
    )


def parse_scoring_output(content: str) -> ModelScoringOutput:
    """从模型文本里取 JSON 并按严格契约校验。"""
    snippet = _extract_json_object(content)
    try:
        raw = json.loads(snippet)
    except json.JSONDecodeError as exc:
        raise ScoringContractError("模型输出不是合法 JSON", {"stage": "json_decode"}) from exc
    try:
        return ModelScoringOutput.model_validate(raw)
    except ValidationError as exc:
        problems = [
            {"field": ".".join(str(part) for part in item["loc"]), "type": item["type"]}
            for item in exc.errors()[:10]
        ]
        raise ScoringContractError("模型输出不符合评分契约", {"problems": problems}) from exc


def _extract_json_object(content: str) -> str:
    text = content.strip()
    if text.startswith("```"):
        # 有些模型无视"别用代码块"，围栏剥掉再解析，不值得为排版烧一次重试。
        lines = text.splitlines()
        if len(lines) >= 2:
            text = "\n".join(lines[1:-1] if lines[-1].strip().startswith("```") else lines[1:])
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ScoringContractError("模型输出里找不到 JSON 对象", {"stage": "locate"})
    return text[start : end + 1]


def aggregate_dimension_scores(
    output: ModelScoringOutput,
    *,
    dimensions: Sequence[ScoringDimension],
    total_score: Decimal,
    min_confidence: Decimal,
    evidence_count: int,
) -> ScoringAggregation:
    """校验维度覆盖与取值范围，执行阈值/证据硬约束，重算总分。"""
    dims_by_key = {dim.key: dim for dim in dimensions}
    scores_by_key = {item.dimension_key: item for item in output.scores}

    unknown = sorted(set(scores_by_key) - set(dims_by_key))
    if unknown:
        raise ScoringContractError(
            "模型给量规之外的维度打了分", {"unknown_dimension_keys": unknown}
        )

    model_uncertainties: dict[str, list[ModelUncertaintySignal]] = {}
    for signal in output.uncertainties:
        key = signal.dimension_key if signal.dimension_key in dims_by_key else None
        model_uncertainties.setdefault(key or "", []).append(signal)

    outcomes: list[DimensionOutcome] = []
    for dim in dimensions:
        outcomes.append(
            _resolve_dimension(
                dim,
                scores_by_key.get(dim.key),
                model_uncertainties.get(dim.key, []),
                total_score=total_score,
                min_confidence=min_confidence,
                evidence_count=evidence_count,
            )
        )

    total = _weighted_total(outcomes, total_score=total_score)
    confidences = [item.confidence for item in outcomes if item.confidence is not None]
    overall = (
        (sum(confidences, Decimal("0")) / Decimal(len(confidences))).quantize(
            _FOUR_PLACES, rounding=ROUND_HALF_UP
        )
        if confidences
        else None
    )
    return ScoringAggregation(
        summary=output.summary,
        outcomes=tuple(outcomes),
        suggested_total_score=total,
        overall_confidence=overall,
    )


def _resolve_dimension(
    dim: ScoringDimension,
    item: ModelDimensionScore | None,
    signals: Sequence[ModelUncertaintySignal],
    *,
    total_score: Decimal,
    min_confidence: Decimal,
    evidence_count: int,
) -> DimensionOutcome:
    # max_score 缺省按权重从量规总分推导：权重是唯一真相，缺列不免责。
    dim_max = dim.max_score if dim.max_score is not None else _derive_max_score(dim, total_score)
    if item is None:
        return DimensionOutcome(
            dimension=dim,
            verdict=ScoreVerdict.NEEDS_HUMAN_REVIEW,
            score=None,
            confidence=None,
            rationale="模型未对该维度输出评分，需人工复核。",
            evidence_indexes=(),
            uncertainties=(
                GeneratedUncertainty(
                    code="EVIDENCE_MISSING",
                    reason=f"模型未输出维度「{dim.name}」的评分与依据。",
                    severity=UncertaintySeverity.HIGH,
                    dimension_key=dim.key,
                ),
            ),
        )

    in_range = [i for i in item.evidence_indexes if 0 <= i < evidence_count]
    valid_indexes = tuple(sorted(set(in_range)))
    # 越界或重复的编号都算"引用了不存在的证据"——去重后少一条就说明有账对不上。
    dropped_invalid = len(set(item.evidence_indexes)) != len(valid_indexes) or len(in_range) != len(
        item.evidence_indexes
    )
    extra = [
        GeneratedUncertainty(
            code=s.code,
            reason=s.reason,
            severity=s.severity,
            dimension_key=dim.key,
        )
        for s in signals
    ]

    if item.verdict is ScoreVerdict.NEEDS_HUMAN_REVIEW:
        uncertainties: list[GeneratedUncertainty] = list(extra)
        if not uncertainties and not valid_indexes:
            # 模型自己判了"要人看"却没说为什么：给 #16 的疑点队列留一条可点的记录。
            uncertainties.append(
                GeneratedUncertainty(
                    code="CRITERIA_AMBIGUOUS",
                    reason=f"模型认为维度「{dim.name}」无法可靠判断，未给出具体原因。",
                    severity=UncertaintySeverity.MEDIUM,
                    dimension_key=dim.key,
                )
            )
        return DimensionOutcome(
            dimension=dim,
            verdict=ScoreVerdict.NEEDS_HUMAN_REVIEW,
            score=None,
            confidence=item.confidence,
            rationale=item.rationale,
            evidence_indexes=valid_indexes,
            uncertainties=tuple(uncertainties),
        )

    demotion: GeneratedUncertainty | None = None
    if item.score is None or item.score > dim_max:
        demotion = GeneratedUncertainty(
            code="LOW_CONFIDENCE",
            reason=f"建议分超出维度「{dim.name}」的满分 {dim_max}，不采信。",
            severity=UncertaintySeverity.HIGH,
            dimension_key=dim.key,
        )
    elif item.confidence is None or item.confidence < min_confidence:
        demotion = GeneratedUncertainty(
            code="LOW_CONFIDENCE",
            reason=(
                f"维度「{dim.name}」置信度 "
                f"{item.confidence if item.confidence is not None else '缺失'}"
                f" 低于阈值 {min_confidence}，转人工复核。"
            ),
            severity=UncertaintySeverity.MEDIUM,
            dimension_key=dim.key,
        )
    elif not valid_indexes:
        demotion = GeneratedUncertainty(
            code="EVIDENCE_MISSING",
            reason=f"维度「{dim.name}」的建议分没有可引用的证据支撑（硬约束 2）。",
            severity=UncertaintySeverity.HIGH,
            dimension_key=dim.key,
        )

    uncertainties = [*extra]
    if dropped_invalid:
        uncertainties.append(
            GeneratedUncertainty(
                code="EVIDENCE_MISSING",
                reason=f"维度「{dim.name}」引用了不存在的证据编号，已忽略越界引用。",
                severity=UncertaintySeverity.MEDIUM,
                dimension_key=dim.key,
            )
        )
    if demotion is not None:
        uncertainties.append(demotion)
        return DimensionOutcome(
            dimension=dim,
            verdict=ScoreVerdict.NEEDS_HUMAN_REVIEW,
            score=None,  # 硬约束 1：降为人工复核的分不许留在结果里。
            confidence=item.confidence,
            rationale=item.rationale,
            evidence_indexes=valid_indexes,
            uncertainties=tuple(uncertainties),
        )
    return DimensionOutcome(
        dimension=dim,
        verdict=ScoreVerdict.SUGGEST,
        score=item.score.quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)
        if item.score is not None
        else None,
        confidence=item.confidence,
        rationale=item.rationale,
        evidence_indexes=valid_indexes,
        uncertainties=tuple(uncertainties),
    )


def _derive_max_score(dim: ScoringDimension, total_score: Decimal) -> Decimal:
    return (total_score * dim.weight_percent / _HUNDRED).quantize(
        _TWO_PLACES, rounding=ROUND_HALF_UP
    )


def _weighted_total(
    outcomes: Sequence[DimensionOutcome], *, total_score: Decimal
) -> Decimal | None:
    # evidence-schema.md 第 5 节：只要有一个维度待人工，总分就是 null，不拿部分维度凑分。
    if any(item.verdict is not ScoreVerdict.SUGGEST for item in outcomes):
        return None
    weighted = Decimal("0")
    for item in outcomes:
        dim_max = item.dimension.max_score or _derive_max_score(item.dimension, total_score)
        if dim_max <= 0:
            continue
        assert item.score is not None  # SUGGEST 有分是 _resolve_dimension 的前置
        weighted += item.score / dim_max * item.dimension.weight_percent
    return (weighted * total_score / _HUNDRED).quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)


def _num(value: Decimal) -> float | int:
    """提示词里的数值：整数不带小数点，避免模型把 100 读成 100.0 之类的排版差异。"""
    normalized = value.normalize()
    return int(normalized) if normalized == normalized.to_integral_value() else float(normalized)
