import type { QueueItemRead, ReviewGateRead } from "@/api/modules/reviews";
import type {
  DimensionScoreRead,
  EvidenceKind,
  EvidenceSource,
  UncertaintySeverity,
} from "@/api/modules/aiReviews";

/**
 * 批阅工作台的纯口径（issue #29）。规则镜像 `review/service.py`：
 * 这里只负责即时展示与提交前自检，服务端仍是最终裁判。
 */

/** 疑点 code 封闭词表（scoring.py 提示词第 7 条），前端图标/文案只认这九个。 */
export const UNCERTAINTY_CODES = [
  "UNREADABLE_IMAGE",
  "UNRECOGNIZED_CIRCUIT",
  "VALUE_MISMATCH",
  "DATA_CONTRADICTION",
  "CONDITION_MISSING",
  "SECTION_MISSING",
  "EVIDENCE_MISSING",
  "CRITERIA_AMBIGUOUS",
  "LOW_CONFIDENCE",
] as const;

export type UncertaintyCode = (typeof UNCERTAINTY_CODES)[number];

export const UNCERTAINTY_CODE_LABEL: Record<UncertaintyCode, string> = {
  UNREADABLE_IMAGE: "图像不可辨",
  UNRECOGNIZED_CIRCUIT: "电路未识别",
  VALUE_MISMATCH: "数值不符",
  DATA_CONTRADICTION: "数据矛盾",
  CONDITION_MISSING: "条件缺失",
  SECTION_MISSING: "章节缺失",
  EVIDENCE_MISSING: "证据缺失",
  CRITERIA_AMBIGUOUS: "标准存疑",
  LOW_CONFIDENCE: "把握不足",
};

/** 词表外的 code 照常展示原文，但拿不到图标——封闭集合由渲染层兜底。 */
export function uncertaintyCodeLabel(code: string): string {
  return UNCERTAINTY_CODE_LABEL[code as UncertaintyCode] ?? code;
}

export const SEVERITY_LABEL: Record<UncertaintySeverity, string> = {
  HIGH: "高危",
  MEDIUM: "中",
  LOW: "低",
};

/** 闸门 reason 封闭词表（service.py _gate_reasons），逐条给中文可执行文案。 */
export const GATE_REASON_LABEL: Record<string, string> = {
  ai_result_stale: "报告有新提交版本，AI 预评已过期——先重新发起 AI 评阅。",
  rubric_version_stale: "钉住的量规版本已不再生效——按现行量规重评后再确认。",
  missing_dimension_scores: "还有维度未给分——补全全部启用维度分数。",
  dimension_scores_out_of_range: "有维度分数超出满分——调整到 0 与该维满分之间。",
  unresolved_high_uncertainties: "还有高危疑点未处置——逐条「采信」或「否决」后才能确认。",
};

export function gateReasonText(reason: string): string {
  return GATE_REASON_LABEL[reason] ?? reason;
}

/** 维度满分：量规显式 max_score 优先，否则 total × weight / 100（两位小数，同后端）。 */
export function dimensionMaxScore(
  totalScore: number | string,
  weightPercent: number | string,
  maxScore: number | string | null,
): number {
  if (maxScore !== null && maxScore !== undefined) return Number(maxScore);
  const derived = (Number(totalScore) * Number(weightPercent)) / 100;
  return Math.round((derived + Number.EPSILON) * 100) / 100;
}

export interface TotalInputDim {
  score: number | string | null;
  weightPercent: number | string;
  maxScore: number;
}

/**
 * 教师总分镜像：Σ(score / dim_max × weight_percent) × total / 100，两位小数。
 * 缺分维度按 0 计仅供预览；确认时服务端会先拦 missing_dimension_scores。
 */
export function computeTeacherTotal(dims: readonly TotalInputDim[], totalScore: number | string): string {
  const sum = dims.reduce((acc, d) => {
    const score = Number(d.score ?? 0);
    if (!d.maxScore) return acc;
    return acc + (score / d.maxScore) * Number(d.weightPercent);
  }, 0);
  const value = (sum * Number(totalScore)) / 100;
  return (Math.round((value + Number.EPSILON) * 100) / 100).toFixed(2);
}

/** 后端裁 reason 必填的同一谓词：AI 分为 null（含 NHR）或教师分偏离 AI 建议。 */
export function needsReason(aiScore: number | string | null, score: number | string): boolean {
  if (aiScore === null || aiScore === undefined) return true;
  return Number(aiScore) !== Number(score);
}

/** NHR 维度 score 必为 null：显示「待人工判断」，绝不落到 0 或破折号。 */
export function dimensionScoreLabel(score: number | string | null, verdict: string | null): string {
  if (verdict === "NEEDS_HUMAN_REVIEW") return "待人工判断";
  if (score === null || score === undefined) return "—";
  return String(score);
}

export function hasNeedsHumanReview(scores: readonly DimensionScoreRead[]): boolean {
  return scores.some((s) => s.verdict === "NEEDS_HUMAN_REVIEW");
}

/**
 * AI 建议总分展示口径：任一维度是 NHR，就不给出总分——
 * 部分维度还没结论时，加总本身就是误导（视觉硬规则）。
 */
export function aiTotalLabel(
  scores: readonly DimensionScoreRead[],
  suggestedTotal: number | string | null,
): string | null {
  if (hasNeedsHumanReview(scores)) return null;
  if (suggestedTotal === null || suggestedTotal === undefined) return null;
  return String(suggestedTotal);
}

/** 队列行是否进 FOCUS 视图：高/中疑点或 NHR 任一为正（与后端过滤同口径）。 */
export function isFocusRow(row: QueueItemRead): boolean {
  return row.unresolved_high_count > 0 || row.unresolved_medium_count > 0 || row.needs_human_review_count > 0;
}

export function queueRowBlocked(row: QueueItemRead): boolean {
  return row.unresolved_high_count > 0;
}

/** 「证 n」与证据锚点：kind 只影响取数方式，不改变可点性。 */
export function evidenceKindLabel(kind: EvidenceKind): string {
  switch (kind) {
    case "TEXT":
      return "文字";
    case "FORMULA":
      return "公式";
    case "TABLE":
      return "表格";
    case "CODE":
      return "代码";
    case "IMAGE":
      return "图像";
  }
}

export function evidenceSourceLabel(source: EvidenceSource): string {
  return source === "MATERIAL" ? "指导书" : "报告";
}

/** 确认前自检：按后端闸门顺序返回阻断文案（空数组 = 可确认）。 */
export function confirmBlockers(gate: ReviewGateRead): string[] {
  const blockers: string[] = [];
  if (gate.ai_result_stale) blockers.push(gateReasonText("ai_result_stale"));
  if (gate.rubric_version_stale) blockers.push(gateReasonText("rubric_version_stale"));
  for (const reason of gate.reasons ?? []) {
    if (reason === "ai_result_stale" || reason === "rubric_version_stale") continue;
    blockers.push(gateReasonText(reason));
  }
  return blockers;
}
