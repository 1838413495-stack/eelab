"""确定性数值核验引擎（issue #14）。

所有计算、单位换算、误差分析与容差判断只依赖标准库及可选 NumPy/SymPy，
不允许经大模型执行算术或替代计算。
"""

from __future__ import annotations

import ast
import math
import operator
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from app.modules.ai_review.evidence_schemas import (
    ExtractedUncertaintySignal,
    ModelEvidenceExtractionOutput,
    NumericVerificationSummary,
    ObservedCircuitInfo,
    ObservedMeasurement,
    TheoreticalTargetSpec,
    VerificationItemResult,
    VerificationVerdict,
)
from app.modules.ai_review.models import UncertaintySeverity

try:  # pragma: no cover - optional runtime enhancement
    import numpy as _np
except ImportError:  # pragma: no cover
    _np = None  # type: ignore[assignment]

try:  # pragma: no cover - optional runtime enhancement
    import sympy as _sp  # type: ignore[import-untyped]
except ImportError:  # pragma: no cover
    _sp = None


@dataclass(frozen=True, slots=True)
class NormalizedUnit:
    dimension: str
    scale: float
    canonical_unit: str


_UNIT_TABLE: dict[str, NormalizedUnit] = {
    # 电压
    "v": NormalizedUnit("voltage", 1.0, "V"),
    "mv": NormalizedUnit("voltage", 1e-3, "V"),
    "uv": NormalizedUnit("voltage", 1e-6, "V"),
    "μv": NormalizedUnit("voltage", 1e-6, "V"),
    "kv": NormalizedUnit("voltage", 1e3, "V"),
    # 电流
    "a": NormalizedUnit("current", 1.0, "A"),
    "ma": NormalizedUnit("current", 1e-3, "A"),
    "ua": NormalizedUnit("current", 1e-6, "A"),
    "μa": NormalizedUnit("current", 1e-6, "A"),
    # 电阻
    "ohm": NormalizedUnit("resistance", 1.0, "ohm"),
    "Ω": NormalizedUnit("resistance", 1.0, "ohm"),
    "ω": NormalizedUnit("resistance", 1.0, "ohm"),
    "kohm": NormalizedUnit("resistance", 1e3, "ohm"),
    "kΩ": NormalizedUnit("resistance", 1e3, "ohm"),
    "kω": NormalizedUnit("resistance", 1e3, "ohm"),
    "mohm": NormalizedUnit("resistance", 1e6, "ohm"),
    "mΩ": NormalizedUnit("resistance", 1e6, "ohm"),
    # 电容
    "f": NormalizedUnit("capacitance", 1.0, "F"),
    "mf": NormalizedUnit("capacitance", 1e-3, "F"),
    "uf": NormalizedUnit("capacitance", 1e-6, "F"),
    "μf": NormalizedUnit("capacitance", 1e-6, "F"),
    "nf": NormalizedUnit("capacitance", 1e-9, "F"),
    "pf": NormalizedUnit("capacitance", 1e-12, "F"),
    # 电感
    "h": NormalizedUnit("inductance", 1.0, "H"),
    "mh": NormalizedUnit("inductance", 1e-3, "H"),
    "uh": NormalizedUnit("inductance", 1e-6, "H"),
    "μh": NormalizedUnit("inductance", 1e-6, "H"),
    # 频率
    "hz": NormalizedUnit("frequency", 1.0, "Hz"),
    "khz": NormalizedUnit("frequency", 1e3, "Hz"),
    "mhz": NormalizedUnit("frequency", 1e6, "Hz"),
    "ghz": NormalizedUnit("frequency", 1e9, "Hz"),
    # 时间
    "s": NormalizedUnit("time", 1.0, "s"),
    "ms": NormalizedUnit("time", 1e-3, "s"),
    "us": NormalizedUnit("time", 1e-6, "s"),
    "μs": NormalizedUnit("time", 1e-6, "s"),
    "ns": NormalizedUnit("time", 1e-9, "s"),
    # 功率与无量纲
    "w": NormalizedUnit("power", 1.0, "W"),
    "mw": NormalizedUnit("power", 1e-3, "W"),
    "db": NormalizedUnit("db", 1.0, "dB"),
    "%": NormalizedUnit("ratio", 0.01, "1"),
    "1": NormalizedUnit("ratio", 1.0, "1"),
    "v/v": NormalizedUnit("ratio", 1.0, "1"),
    "rad": NormalizedUnit("angle", 1.0, "rad"),
    "deg": NormalizedUnit("angle", math.pi / 180.0, "rad"),
}

_NUMBER_UNIT_RE = re.compile(
    r"^\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*([A-Za-zΩωμ%/]+)?\s*$"
)

_SAFE_BINARY_OPS: dict[type[ast.operator], Callable[[float, float], float]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
}

_SAFE_UNARY_OPS: dict[type[ast.unaryop], Callable[[float], float]] = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}

_SAFE_FUNCS: dict[str, Callable[..., float]] = {
    "abs": abs,
    "sqrt": math.sqrt,
    "log": math.log,
    "log10": math.log10,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "atan": math.atan,
    "exp": math.exp,
}

_SAFE_CONSTS: dict[str, float] = {
    "pi": math.pi,
    "e": math.e,
}


class NumericVerificationError(ValueError):
    """Raised when a deterministic formula or numeric parameter cannot be evaluated."""


def normalize_unit(value: float, unit: str | None) -> tuple[float, NormalizedUnit]:
    if unit is None or not unit.strip():
        return value, NormalizedUnit("dimensionless", 1.0, "1")
    cleaned = unit.strip()
    entry = _UNIT_TABLE.get(cleaned) or _UNIT_TABLE.get(cleaned.lower())
    if entry is None:
        raise NumericVerificationError(f"unsupported unit: {unit}")
    return value * entry.scale, entry


def parse_quantity(raw: float | str, fallback_unit: str | None = None) -> tuple[float, str]:
    if isinstance(raw, (int, float)):
        return float(raw), fallback_unit or "1"
    match = _NUMBER_UNIT_RE.match(raw)
    if match is None:
        raise NumericVerificationError(f"unable to parse numeric quantity: {raw!r}")
    numeric = float(match.group(1))
    unit = match.group(2) or fallback_unit or "1"
    return numeric, unit


def convert_quantity(value: float, from_unit: str | None, to_unit: str) -> float:
    base_val, src_norm = normalize_unit(value, from_unit or to_unit)
    _, dst_norm = normalize_unit(1.0, to_unit)
    if src_norm.dimension != dst_norm.dimension:
        if src_norm.dimension == "dimensionless" and dst_norm.dimension in {
            "ratio",
            "dimensionless",
        }:
            return value
        raise NumericVerificationError(
            f"unit dimension mismatch: {from_unit or '1'} ({src_norm.dimension}) "
            f"!= {to_unit} ({dst_norm.dimension})"
        )
    return base_val / dst_norm.scale


def evaluate_formula_expression(expression: str, parameters: dict[str, float | str]) -> float:
    """Safely evaluate deterministic theoretical expressions via SymPy or AST."""
    resolved_vars: dict[str, float] = {}
    for key, raw_val in parameters.items():
        num, unit = parse_quantity(raw_val)
        if unit != "1":
            num, _ = normalize_unit(num, unit)
        resolved_vars[key] = num

    normalized_expr = expression.strip().replace("^", "**")
    if not normalized_expr:
        raise NumericVerificationError("empty formula expression")

    if _sp is not None:  # pragma: no cover - used when sympy is installed
        try:
            expr = _sp.sympify(normalized_expr, locals=_SAFE_CONSTS)
            free = {str(sym) for sym in expr.free_symbols}
            missing = sorted(free - set(resolved_vars))
            if missing:
                raise NumericVerificationError(f"missing formula parameters: {', '.join(missing)}")
            evaluated = float(expr.evalf(subs=resolved_vars))
            if not math.isfinite(evaluated):
                raise NumericVerificationError("formula evaluated to non-finite number")
            return evaluated
        except NumericVerificationError:
            raise
        except Exception as exc:
            raise NumericVerificationError(f"sympy evaluation failed: {exc}") from exc

    try:
        tree = ast.parse(normalized_expr, mode="eval")
    except SyntaxError as exc:
        raise NumericVerificationError(f"invalid formula syntax: {exc}") from exc

    value = _eval_ast_node(tree.body, resolved_vars)
    if not math.isfinite(value):
        raise NumericVerificationError("formula evaluated to non-finite number")
    return value


def _eval_ast_node(node: ast.AST, variables: dict[str, float]) -> float:
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return float(node.value)
    if isinstance(node, ast.Name):
        if node.id in variables:
            return variables[node.id]
        if node.id in _SAFE_CONSTS:
            return _SAFE_CONSTS[node.id]
        raise NumericVerificationError(f"missing formula parameter: {node.id}")
    if isinstance(node, ast.BinOp) and type(node.op) in _SAFE_BINARY_OPS:
        left = _eval_ast_node(node.left, variables)
        right = _eval_ast_node(node.right, variables)
        if isinstance(node.op, ast.Div) and right == 0:
            raise NumericVerificationError("division by zero in formula")
        return float(_SAFE_BINARY_OPS[type(node.op)](left, right))
    if isinstance(node, ast.UnaryOp) and type(node.op) in _SAFE_UNARY_OPS:
        return float(_SAFE_UNARY_OPS[type(node.op)](_eval_ast_node(node.operand, variables)))
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        func = _SAFE_FUNCS.get(node.func.id)
        if func is None or node.keywords:
            raise NumericVerificationError(f"unsupported formula function: {node.func.id}")
        args = [_eval_ast_node(arg, variables) for arg in node.args]
        return float(func(*args))
    raise NumericVerificationError(f"unsupported expression node: {type(node).__name__}")


def compute_error_metrics(
    measured: float,
    theoretical: float,
) -> tuple[float, float | None]:
    if _np is not None:  # pragma: no cover - used when numpy is installed
        pair = _np.array([measured, theoretical], dtype=float)
        abs_error = float(_np.abs(pair[0] - pair[1]))
    else:
        abs_error = abs(measured - theoretical)

    if theoretical == 0.0:
        rel_percent = 0.0 if abs_error == 0.0 else None
    else:
        rel_percent = (abs_error / abs(theoretical)) * 100.0
    return abs_error, rel_percent


class NumericVerifier:
    """Deterministic verifier mapping extracted observations against theoretical targets."""

    def verify(
        self,
        extraction: ModelEvidenceExtractionOutput,
        targets: Sequence[TheoreticalTargetSpec],
    ) -> NumericVerificationSummary:
        items: list[VerificationItemResult] = []
        uncertainties: list[ExtractedUncertaintySignal] = []

        measurements_by_key: dict[str, list[ObservedMeasurement]] = {}
        for item in extraction.measurements:
            measurements_by_key.setdefault(item.measurement_key, []).append(item)

        for _key, group in measurements_by_key.items():
            contradiction = _detect_measurement_contradiction(group)
            if contradiction is not None:
                uncertainties.append(
                    ExtractedUncertaintySignal(
                        code="DATA_CONTRADICTION",
                        reason=contradiction,
                        severity=UncertaintySeverity.HIGH,
                        anchors=[anchor for m in group for anchor in m.anchors],
                    )
                )

        for target in targets:
            item_result, item_uncertainties = self._verify_single_target(
                target=target,
                measurements=measurements_by_key.get(target.target_key, []),
                circuits=extraction.circuits,
            )
            items.append(item_result)
            uncertainties.extend(item_uncertainties)

        return NumericVerificationSummary(
            items=items,
            uncertainties=uncertainties,
            matched_count=sum(1 for i in items if i.verdict is VerificationVerdict.MATCH),
            within_tolerance_count=sum(
                1 for i in items if i.verdict is VerificationVerdict.WITHIN_TOLERANCE
            ),
            out_of_tolerance_count=sum(
                1 for i in items if i.verdict is VerificationVerdict.OUT_OF_TOLERANCE
            ),
            contradiction_count=sum(
                1 for i in items if i.verdict is VerificationVerdict.CONTRADICTION
            ),
            needs_review_count=sum(
                1 for i in items if i.verdict is VerificationVerdict.NEEDS_HUMAN_REVIEW
            ),
        )

    def _verify_single_target(
        self,
        *,
        target: TheoreticalTargetSpec,
        measurements: Sequence[ObservedMeasurement],
        circuits: Sequence[ObservedCircuitInfo],
    ) -> tuple[VerificationItemResult, list[ExtractedUncertaintySignal]]:
        uncertainties: list[ExtractedUncertaintySignal] = []

        topology_used = _match_topology(target, circuits)
        if target.allowed_topologies and circuits and topology_used is None:
            observed_labels = ", ".join(c.topology_label for c in circuits)
            anchors = [anchor for c in circuits for anchor in c.anchors]
            uncertainties.append(
                ExtractedUncertaintySignal(
                    code="CIRCUIT_TOPOLOGY_UNCONFIRMED",
                    reason=(
                        f"观测到的电路方案（{observed_labels}）不在预设列表内，"
                        "可能为合理替代方案，需教师复核"
                    ),
                    severity=UncertaintySeverity.MEDIUM,
                    dimension_key=target.dimension_key,
                    anchors=anchors,
                )
            )
            return (
                VerificationItemResult(
                    target_key=target.target_key,
                    verdict=VerificationVerdict.NEEDS_HUMAN_REVIEW,
                    tolerance_percent=target.tolerance_percent,
                    topology_used=observed_labels,
                    message="检测到非典型但可能合理的电路方案，交教师人工确认",
                    anchors=anchors,
                ),
                uncertainties,
            )

        try:
            theoretical = (
                target.expected_value
                if target.expected_value is not None
                else evaluate_formula_expression(target.formula_expression or "", target.parameters)
            )
        except NumericVerificationError as exc:
            uncertainties.append(
                ExtractedUncertaintySignal(
                    code="THEORETICAL_CONDITION_MISSING",
                    reason=f"{target.quantity_name} 缺少完整理论条件或参数：{exc}",
                    severity=UncertaintySeverity.MEDIUM,
                    dimension_key=target.dimension_key,
                )
            )
            return (
                VerificationItemResult(
                    target_key=target.target_key,
                    verdict=VerificationVerdict.NEEDS_HUMAN_REVIEW,
                    theoretical_unit=target.expected_unit,
                    tolerance_percent=target.tolerance_percent,
                    topology_used=topology_used,
                    message=f"理论计算条件缺失：{exc}",
                ),
                uncertainties,
            )

        if not measurements:
            uncertainties.append(
                ExtractedUncertaintySignal(
                    code="MEASUREMENT_MISSING",
                    reason=(
                        f"报告中未提取到 {target.quantity_name}"
                        f"（{target.target_key}）的测量数据"
                    ),
                    severity=UncertaintySeverity.MEDIUM,
                    dimension_key=target.dimension_key,
                )
            )
            return (
                VerificationItemResult(
                    target_key=target.target_key,
                    verdict=VerificationVerdict.NEEDS_HUMAN_REVIEW,
                    theoretical_value=theoretical,
                    theoretical_unit=target.expected_unit,
                    tolerance_percent=target.tolerance_percent,
                    topology_used=topology_used,
                    message="缺少对应测量数据，需人工复核",
                ),
                uncertainties,
            )

        contradiction = _detect_measurement_contradiction(measurements)
        if contradiction is not None:
            anchors = [anchor for m in measurements for anchor in m.anchors]
            return (
                VerificationItemResult(
                    target_key=target.target_key,
                    measurement_key=target.target_key,
                    verdict=VerificationVerdict.CONTRADICTION,
                    theoretical_value=theoretical,
                    theoretical_unit=target.expected_unit,
                    tolerance_percent=target.tolerance_percent,
                    topology_used=topology_used,
                    message=contradiction,
                    anchors=anchors,
                ),
                uncertainties,
            )

        measurement = measurements[0]
        missing_conditions = [
            cond
            for cond in target.required_conditions
            if cond not in measurement.condition_tags
            and not any(cond in c.operating_conditions for c in circuits)
        ]
        if missing_conditions:
            reason = f"{target.quantity_name} 缺少必要实验条件：{', '.join(missing_conditions)}"
            uncertainties.append(
                ExtractedUncertaintySignal(
                    code="EXPERIMENTAL_CONDITION_MISSING",
                    reason=reason,
                    severity=UncertaintySeverity.MEDIUM,
                    dimension_key=target.dimension_key,
                    anchors=measurement.anchors,
                )
            )
            return (
                VerificationItemResult(
                    target_key=target.target_key,
                    measurement_key=measurement.measurement_key,
                    verdict=VerificationVerdict.NEEDS_HUMAN_REVIEW,
                    theoretical_value=theoretical,
                    theoretical_unit=target.expected_unit,
                    measured_value=measurement.value,
                    measured_unit=measurement.unit,
                    tolerance_percent=target.tolerance_percent,
                    topology_used=topology_used,
                    message=reason,
                    anchors=measurement.anchors,
                ),
                uncertainties,
            )

        if measurement.value is None:
            reason = f"{target.quantity_name} 测量值不可解析：{measurement.raw_text}"
            uncertainties.append(
                ExtractedUncertaintySignal(
                    code="MEASUREMENT_UNPARSEABLE",
                    reason=reason,
                    severity=UncertaintySeverity.MEDIUM,
                    dimension_key=target.dimension_key,
                    anchors=measurement.anchors,
                )
            )
            return (
                VerificationItemResult(
                    target_key=target.target_key,
                    measurement_key=measurement.measurement_key,
                    verdict=VerificationVerdict.NEEDS_HUMAN_REVIEW,
                    theoretical_value=theoretical,
                    theoretical_unit=target.expected_unit,
                    tolerance_percent=target.tolerance_percent,
                    topology_used=topology_used,
                    message=reason,
                    anchors=measurement.anchors,
                ),
                uncertainties,
            )

        try:
            converted_measured = convert_quantity(
                measurement.value,
                measurement.unit,
                target.expected_unit,
            )
        except NumericVerificationError as exc:
            reason = f"{target.quantity_name} 单位无法与目标单位 {target.expected_unit} 对齐：{exc}"
            uncertainties.append(
                ExtractedUncertaintySignal(
                    code="UNIT_MISMATCH_OR_MISSING",
                    reason=reason,
                    severity=UncertaintySeverity.MEDIUM,
                    dimension_key=target.dimension_key,
                    anchors=measurement.anchors,
                )
            )
            return (
                VerificationItemResult(
                    target_key=target.target_key,
                    measurement_key=measurement.measurement_key,
                    verdict=VerificationVerdict.NEEDS_HUMAN_REVIEW,
                    theoretical_value=theoretical,
                    theoretical_unit=target.expected_unit,
                    measured_value=measurement.value,
                    measured_unit=measurement.unit,
                    tolerance_percent=target.tolerance_percent,
                    topology_used=topology_used,
                    message=reason,
                    anchors=measurement.anchors,
                ),
                uncertainties,
            )

        abs_error, rel_percent = compute_error_metrics(converted_measured, theoretical)
        within_abs = (
            target.absolute_tolerance is not None and abs_error <= target.absolute_tolerance
        )
        within_rel = rel_percent is not None and rel_percent <= target.tolerance_percent

        if abs_error == 0.0:
            verdict = VerificationVerdict.MATCH
            msg = "实测值与理论值完全一致"
        elif within_rel or within_abs:
            verdict = VerificationVerdict.WITHIN_TOLERANCE
            msg = f"实测值在允许误差范围内（相对误差 {rel_percent or 0.0:.2f}%）"
        else:
            verdict = VerificationVerdict.OUT_OF_TOLERANCE
            rel_label = f"{rel_percent:.2f}%" if rel_percent is not None else "N/A"
            msg = (
                f"实测值超出允许误差范围（绝对误差 {abs_error:.4g} {target.expected_unit}，"
                f"相对误差 {rel_label}）"
            )
            uncertainties.append(
                ExtractedUncertaintySignal(
                    code="NUMERIC_OUT_OF_TOLERANCE",
                    reason=msg,
                    severity=UncertaintySeverity.HIGH,
                    dimension_key=target.dimension_key,
                    anchors=measurement.anchors,
                )
            )

        return (
            VerificationItemResult(
                target_key=target.target_key,
                measurement_key=measurement.measurement_key,
                verdict=verdict,
                theoretical_value=theoretical,
                theoretical_unit=target.expected_unit,
                measured_value=converted_measured,
                measured_unit=target.expected_unit,
                absolute_error=abs_error,
                relative_error_percent=rel_percent,
                tolerance_percent=target.tolerance_percent,
                topology_used=topology_used,
                message=msg,
                anchors=measurement.anchors,
            ),
            uncertainties,
        )


def _match_topology(
    target: TheoreticalTargetSpec,
    circuits: Sequence[ObservedCircuitInfo],
) -> str | None:
    if not circuits:
        return None
    if not target.allowed_topologies:
        return circuits[0].topology_label
    allowed = {name.strip().lower() for name in target.allowed_topologies}
    for circuit in circuits:
        if circuit.topology_label.strip().lower() in allowed:
            return circuit.topology_label
    return None


def _detect_measurement_contradiction(measurements: Sequence[ObservedMeasurement]) -> str | None:
    if len(measurements) <= 1:
        return None
    normalized_values: list[tuple[float, str]] = []
    for item in measurements:
        if item.value is None:
            continue
        try:
            base_val, norm = normalize_unit(item.value, item.unit)
            normalized_values.append((base_val, norm.dimension))
        except NumericVerificationError:
            continue
    if len(normalized_values) <= 1:
        return None
    dimensions = {dim for _, dim in normalized_values}
    if len(dimensions) > 1:
        return f"同一测量项 {measurements[0].measurement_key} 出现量纲冲突"
    values = [val for val, _ in normalized_values]
    spread = max(values) - min(values)
    baseline = max(abs(val) for val in values) or 1.0
    if spread / baseline > 0.05:
        return (
            f"同一测量项 {measurements[0].measurement_key} 在报告多处数值矛盾"
            f"（最小 {min(values):.4g}，最大 {max(values):.4g}）"
        )
    return None


def _describe_numeric_summary(summary: NumericVerificationSummary) -> dict[str, Any]:
    return {
        "matched_count": summary.matched_count,
        "within_tolerance_count": summary.within_tolerance_count,
        "out_of_tolerance_count": summary.out_of_tolerance_count,
        "contradiction_count": summary.contradiction_count,
        "needs_review_count": summary.needs_review_count,
    }
