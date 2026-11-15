import type { RubricDimensionInput, RubricVersionStatus } from "@/api/modules/rubrics";

/**
 * 量规编辑的纯口径（#27）。校验规则与后端 `rubric_service._validate_weights` 对齐——
 * 这里预检只为即时反馈，服务端仍是最终裁判。
 */

/** 后端 DEFAULT_RUBRIC_DIMENSIONS 的前端镜像：新建量规不落维度时按这套默认五维。 */
export const DEFAULT_RUBRIC_DIMENSIONS: RubricDimensionInput[] = [
  { key: "principle_design", name: "原理掌握与方案设计", description: "是否正确理解实验原理，方案与电路设计是否合理。", weight_percent: "25.00", max_score: null, enabled: true, sort_order: 0, check_items: [] },
  { key: "implementation_data", name: "实验实施与数据完整性", description: "操作步骤是否规范，测量记录与数据是否完整、真实。", weight_percent: "25.00", max_score: null, enabled: true, sort_order: 1, check_items: [] },
  { key: "analysis_problem_solving", name: "结果分析与问题解决", description: "结果处理、误差分析与异常问题的定位解释是否到位。", weight_percent: "20.00", max_score: null, enabled: true, sort_order: 2, check_items: [] },
  { key: "engineering_practice", name: "综合应用与工程实践", description: "元件选用、仪器使用与工程规范等综合实践表现。", weight_percent: "15.00", max_score: null, enabled: true, sort_order: 3, check_items: [] },
  { key: "report_presentation", name: "报告规范与科学表达", description: "报告结构、图表单位与科学表达是否规范。", weight_percent: "15.00", max_score: null, enabled: true, sort_order: 4, check_items: [] },
];

export function enabledWeightSum(dimensions: readonly RubricDimensionInput[]): number {
  return round2(
    dimensions.filter((d) => d.enabled).reduce((acc, d) => acc + Number(d.weight_percent || 0), 0),
  );
}

export type DimensionIssue =
  | { code: "KEY_DUPLICATED"; keys: string[] }
  | { code: "NO_ENABLED" }
  | { code: "WEIGHT_SUM"; sum: number };

/** 一次列出全部结构问题，编辑器逐行提示而不是一错一盲。 */
export function validateDimensions(dims: readonly RubricDimensionInput[]): DimensionIssue[] {
  const issues: DimensionIssue[] = [];
  const keys = dims.map((d) => d.key);
  const dup = [...new Set(keys.filter((k, i) => keys.indexOf(k) !== i))].sort();
  if (dup.length) issues.push({ code: "KEY_DUPLICATED", keys: dup });
  const enabled = dims.filter((d) => d.enabled);
  if (!enabled.length) {
    issues.push({ code: "NO_ENABLED" });
  } else {
    const sum = enabledWeightSum(dims);
    if (Math.abs(sum - 100) > 0.005) issues.push({ code: "WEIGHT_SUM", sum });
  }
  return issues;
}

export function dimensionIssueText(issue: DimensionIssue): string {
  switch (issue.code) {
    case "KEY_DUPLICATED":
      return `维度 key 重复：${issue.keys.join("、")}`;
    case "NO_ENABLED":
      return "至少需要一个启用维度";
    case "WEIGHT_SUM":
      return `启用维度权重之和必须为 100，当前 ${issue.sum.toFixed(2)}`;
  }
}

/** 后端口径：max_score = total × weight / 100，两位小数；停用时后端保留原值，我们传 null 由服务端裁。 */
export function computeMaxScore(totalScore: number | string, weightPercent: number | string): string {
  return round2((Number(totalScore) * Number(weightPercent)) / 100).toFixed(2);
}

export function round2(value: number): number {
  return Math.round((value + Number.EPSILON) * 100) / 100;
}

export const RUBRIC_VERSION_STATUS_LABEL: Record<RubricVersionStatus, string> = {
  DRAFT: "草案",
  ACTIVE: "生效",
  SUPERSEDED: "已取代",
};

export const RUBRIC_VERSION_STATUS_TONE: Record<RubricVersionStatus, "neutral" | "processing" | "success"> = {
  DRAFT: "neutral",
  ACTIVE: "success",
  SUPERSEDED: "processing",
};

/** 状态机唯一许可边：只有 DRAFT 可确认；ACTIVE/SUPERSEDED 一律只读（改版靠新建草案）。 */
export function canConfirm(status: RubricVersionStatus): boolean {
  return status === "DRAFT";
}

export function confirmImpact(
  versions: readonly { version: number; status: RubricVersionStatus }[],
  targetVersion: number,
): string {
  const prior = versions.find((v) => v.status === "ACTIVE" && v.version !== targetVersion);
  return prior
    ? `确认后第 ${prior.version} 版转为「已取代」，历史评阅结果不受影响。`
    : "该量规此前没有生效版本，确认后立即供 AI 预评与批阅使用。";
}

export const SEVERITY_LABEL: Record<string, string> = {
  BLOCKING: "阻断",
  MAJOR: "重要",
  MINOR: "次要",
};
