import type { RubricDimensionInput, RubricDimensionRead, RubricVersionStatus } from "@/api/modules/rubrics";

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

/** 权重即时反馈四问（#37 §37.2）：差多少 / 谁没算进去 / 改了会怎样 / 能不能存。 */
export interface WeightFeedback {
  sum: number;
  delta: number;
  disCount: number;
  disWeight: number;
  maxSum: string;
  maxGap: number;
}

export function weightFeedback(dims: readonly RubricDimensionInput[], totalScore: number | string): WeightFeedback {
  const en = dims.filter((d) => d.enabled);
  const dis = dims.filter((d) => !d.enabled);
  const sum = enabledWeightSum(dims);
  const maxSum = round2(en.reduce((a, d) => a + Number(computeMaxScore(totalScore, d.weight_percent)), 0)).toFixed(2);
  return {
    sum,
    delta: round2(100 - sum),
    disCount: dis.length,
    disWeight: round2(dis.reduce((a, d) => a + Number(d.weight_percent || 0), 0)),
    maxSum,
    maxGap: round2(Number(maxSum) - Number(totalScore)),
  };
}

export function weightFeedbackText(fb: WeightFeedback, totalScore: number | string): string {
  const ok = Math.abs(fb.delta) < 0.005;
  const tag = ok ? "已配平 100.00" : fb.delta > 0 ? `还差 ${Math.abs(fb.delta).toFixed(2)}` : `超出 ${Math.abs(fb.delta).toFixed(2)}`;
  const g = Math.abs(fb.maxGap);
  const gap = !fb.maxGap ? "" : g < 0.05 ? `，逐行四舍五入与总分差 ${g.toFixed(2)}` : `，Σ 满分比总分${fb.maxGap < 0 ? "少" : "多"} ${g.toFixed(2)}（随权重和变化，不是舍入）`;
  const dis = fb.disCount ? `，${fb.disCount} 个停用维度不计入权重（原 ${fb.disWeight.toFixed(2)}）` : "";
  return `${tag} · Σ 满分 ${fb.maxSum}（总分 ${totalScore}）${gap}${dis}`;
}

export type DiffField = [string, string, string] | [string, string, string, "checks"];

export type DiffRow =
  | { kind: "add"; key: string; name: string; fields: DiffField[] }
  | { kind: "del"; key: string; name: string; fields: DiffField[] }
  | { kind: "chg"; key: string; name: string; fields: DiffField[] }
  | { kind: "same"; key: string; name: string; fields: DiffField[] };

interface DiffVersion {
  version: number;
  total_score: string;
  dimensions: readonly RubricDimensionRead[];
}

/** 版本差异按 dim.key 对齐；改 key 就是一删一增，不做名称模糊匹配（#37 §37.3）。 */
export function diffVersions(from: DiffVersion, to: DiffVersion): DiffRow[] {
  const fromDims = from.dimensions;
  const toDims = to.dimensions;
  const order = toDims.map((d) => d.key).concat(fromDims.filter((d) => !toDims.some((x) => x.key === d.key)).map((d) => d.key));
  return order.map((key) => {
    const o = fromDims.find((d) => d.key === key);
    const n = toDims.find((d) => d.key === key);
    if (!o) return { kind: "add" as const, key, name: n!.name, fields: [] };
    if (!n) return { kind: "del" as const, key, name: o.name, fields: [] };
    const f: DiffField[] = [];
    if (o.weight_percent !== n.weight_percent) f.push(["权重", o.weight_percent, n.weight_percent]);
    if (o.enabled !== n.enabled) f.push(["启用态", o.enabled ? "启用" : "停用", n.enabled ? "启用" : "停用"]);
    if (o.enabled && n.enabled && computeMaxScore(from.total_score, o.weight_percent) !== computeMaxScore(to.total_score, n.weight_percent)) {
      f.push(["派生满分", computeMaxScore(from.total_score, o.weight_percent), computeMaxScore(to.total_score, n.weight_percent)]);
    }
    if (o.name !== n.name) f.push(["名称", o.name, n.name]);
    if ((o.description || "") !== (n.description || "")) f.push(["说明", o.description || "（空）", n.description || "（空）"]);
    const added = (n.check_items ?? []).filter((c) => !(o.check_items ?? []).some((x) => x.name === c.name));
    const removed = (o.check_items ?? []).filter((c) => !(n.check_items ?? []).some((x) => x.name === c.name));
    if (added.length || removed.length) {
      f.push(["检查项", removed.map((c) => c.name).join("、") || "—", added.map((c) => c.name).join("、") || "—", "checks"]);
    }
    return { kind: f.length ? "chg" : "same", key, name: n.name, fields: f };
  });
}

/** 汇总行：先给结论再给明细（#37 §37.3）。 */
export function rubricDiffSummary(rows: readonly DiffRow[]): string {
  const c = { add: 0, del: 0, chg: 0, same: 0 };
  rows.forEach((r) => { c[r.kind] += 1; });
  const wRows = rows.filter((r) => r.kind === "chg" && r.fields.some((f) => f[0] === "权重"));
  const off = rows.filter((r) => r.kind === "chg" && r.fields.some((f) => f[0] === "启用态" && f[2] === "停用")).length;
  const bits: string[] = [];
  if (c.add) bits.push(`+${c.add} 维度`);
  if (c.del) bits.push(`−${c.del} 维度`);
  if (off) bits.push(`${off} 停用`);
  if (wRows.length === 1) {
    const f = wRows[0].fields.find((x) => x[0] === "权重")!;
    bits.push(`权重 ${f[1]} → ${f[2]}`);
  } else if (wRows.length > 1) {
    bits.push(`权重调整 ${wRows.length} 项`);
  }
  bits.push(`变更 ${c.chg} · 未变 ${c.same}`);
  return bits.join(" · ");
}
