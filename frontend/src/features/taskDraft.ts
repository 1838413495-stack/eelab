import type {
  TaskDraftFieldRead,
  TaskDraftRead,
  TaskFieldKind,
  TaskFieldStatus,
} from "@/api/modules/taskDrafts";
import type { components } from "@/api/types/openapi";
import type { StatusTone } from "@/components/StatusTag";
import { SECTION_ANSWER_TYPES } from "@/api/modules/experiments";

/**
 * #26 任务理解草案的纯逻辑：六字段状态汇总、确认闸门判定、模板章节校验。
 * 页面只做渲染与提交，规则全部收敛在这里，保证单测可穷尽状态机。
 */

/** 六字段的固定审核顺序（与后端 _FIELD_ORDER 一致），审核卡按此渲染而非按响应乱序。 */
export const TASK_FIELD_KINDS: TaskFieldKind[] = [
  "PURPOSE",
  "PRINCIPLE",
  "OPERATION_REQUIREMENTS",
  "KEY_PARAMETERS",
  "DATA_RECORDING",
  "REPORT_REQUIREMENTS",
];

export const TASK_FIELD_LABEL: Record<TaskFieldKind, string> = {
  PURPOSE: "实验目的",
  PRINCIPLE: "实验原理",
  OPERATION_REQUIREMENTS: "操作要求",
  KEY_PARAMETERS: "关键参数",
  DATA_RECORDING: "数据记录",
  REPORT_REQUIREMENTS: "报告要求",
};

export const TASK_FIELD_STATUS_LABEL: Record<TaskFieldStatus, string> = {
  PRESENT: "已提取",
  MISSING: "材料缺失",
  UNCERTAIN: "存疑待定",
};

/** 状态 → 视觉口径（ai-visual-language.md：MISSING 琥珀、UNCERTAIN 红、PRESENT 随来源着色）。 */
export const TASK_FIELD_STATUS_TONE: Record<TaskFieldStatus, StatusTone> = {
  PRESENT: "success",
  MISSING: "warning",
  UNCERTAIN: "error",
};

export interface FieldSummary {
  present: number;
  missing: number;
  uncertain: number;
  /** 未决字段（MISSING/UNCERTAIN），按六字段固定顺序，供确认弹窗直接列出中文名。 */
  unresolved: TaskFieldKind[];
}

export function summarizeFields(fields: TaskDraftFieldRead[]): FieldSummary {
  const summary: FieldSummary = { present: 0, missing: 0, uncertain: 0, unresolved: [] };
  for (const kind of TASK_FIELD_KINDS) {
    const field = fields.find((item) => item.field_kind === kind);
    if (!field) {
      // 后端保证六字段齐全；缺字段按未决处理，宁可多问教师一次也不放行空审核。
      summary.unresolved.push(kind);
      continue;
    }
    if (field.status === "PRESENT") summary.present += 1;
    else if (field.status === "MISSING") summary.missing += 1;
    else summary.uncertain += 1;
    if (field.status !== "PRESENT") summary.unresolved.push(kind);
  }
  return summary;
}

/** 按固定顺序取字段卡数据，缺失的字段补一张 MISSING 空卡，页面不用判 undefined。 */
export function orderedFields(fields: TaskDraftFieldRead[]): TaskDraftFieldRead[] {
  return TASK_FIELD_KINDS.map(
    (kind) =>
      fields.find((item) => item.field_kind === kind) ?? {
        id: -TASK_FIELD_KINDS.indexOf(kind) - 1,
        field_kind: kind,
        status: "MISSING" as TaskFieldStatus,
        content: null,
        confidence: null,
        uncertainty_reason: "后端未返回该字段",
        sort_order: TASK_FIELD_KINDS.indexOf(kind) + 1,
        evidences: [],
      },
  );
}

export type ConfirmGate =
  /** 草案已确认：只读，确认/编辑入口全部关闭。 */
  | { state: "locked" }
  /** 全部字段 PRESENT：可直接确认。 */
  | { state: "ready" }
  /** 有未决字段：需弹窗，给「修订后再确认」与「显式允许未决」两条路。 */
  | { state: "uncertain"; unresolved: TaskFieldKind[] };

export function confirmGate(draft: TaskDraftRead): ConfirmGate {
  if (draft.status !== "DRAFT") return { state: "locked" };
  const { unresolved } = summarizeFields(draft.fields);
  return unresolved.length ? { state: "uncertain", unresolved } : { state: "ready" };
}

/** 下发前置（#26）：草案/模板未确认则禁用下发并说明原因，不让学生端拿到空模板。 */
export function publishBlocker(draft: TaskDraftRead | null): string | null {
  if (!draft) return "尚未生成任务理解草案，无法确认模板与下发";
  if (draft.status !== "CONFIRMED") return "任务理解草案尚未确认，无法下发";
  if (draft.template?.status !== "CONFIRMED") return "报告模板尚未确认，无法下发";
  return null;
}

/** 置信度小字：后端 Decimal 序列化为字符串，非法/缺失显示破折号而不是 0。 */
export function formatConfidence(confidence: string | number | null | undefined): string {
  const value = typeof confidence === "string" ? Number(confidence) : confidence;
  if (value == null || !Number.isFinite(value)) return "—";
  return `${Math.round(value * 100)}%`;
}

// ------------------------------------------------------------------ 模板章节校验

export type TemplateSectionInput = components["schemas"]["TemplateSectionDraftInput"];

export interface SectionIssue {
  /** 出错行的下标（从 0 起），-1 表示整体问题。 */
  index: number;
  code: "KEY_REQUIRED" | "KEY_PATTERN" | "KEY_DUPLICATED" | "TITLE_REQUIRED" | "ANSWER_TYPE_INVALID" | "REQUIRED_INVALID" | "SORT_ORDER_DUPLICATED";
  message: string;
}

const KEY_PATTERN = /^[a-z][a-z0-9_]*$/;

/**
 * 章节校验与后端 TemplateSectionDraftInput 的约束同口径（key 格式/唯一、answer_type 七值、
 * required 布尔、sort_order 不重复），保存前先在前端挡一轮，409/422 只作为兜底。
 */
export function validateTemplateSections(sections: TemplateSectionInput[]): SectionIssue[] {
  const issues: SectionIssue[] = [];
  if (!sections.length) issues.push({ index: -1, code: "KEY_REQUIRED", message: "模板至少要有一个章节" });
  const seenKeys = new Map<string, number>();
  const seenSorts = new Map<number, number>();
  sections.forEach((section, index) => {
    const key = section.key?.trim() ?? "";
    if (!key) issues.push({ index, code: "KEY_REQUIRED", message: "章节标识（key）必填" });
    else if (!KEY_PATTERN.test(key)) {
      issues.push({ index, code: "KEY_PATTERN", message: "标识需以小写字母开头，仅含小写字母、数字与下划线" });
    } else if (seenKeys.has(key)) {
      issues.push({ index, code: "KEY_DUPLICATED", message: `标识「${key}」与第 ${seenKeys.get(key)! + 1} 行重复` });
    } else {
      seenKeys.set(key, index);
    }
    if (!section.title?.trim()) issues.push({ index, code: "TITLE_REQUIRED", message: "章节标题必填" });
    if (!SECTION_ANSWER_TYPES.includes(section.answer_type ?? "TEXT")) {
      issues.push({ index, code: "ANSWER_TYPE_INVALID", message: "作答类型不在七值集合内" });
    }
    if (typeof section.required !== "boolean") {
      issues.push({ index, code: "REQUIRED_INVALID", message: "必答标记必须是布尔值" });
    }
    const sort = section.sort_order ?? index + 1;
    if (seenSorts.has(sort)) {
      issues.push({ index, code: "SORT_ORDER_DUPLICATED", message: `排序值 ${sort} 与第 ${seenSorts.get(sort)! + 1} 行重复` });
    } else {
      seenSorts.set(sort, index);
    }
  });
  return issues;
}

/** 教师修订后卡片转「教师为准」；未动的 AI 字段保持「AI 生成 · 未确认」。 */
export function fieldOriginLabel(edited: boolean): string {
  if (edited) return "教师为准";
  return "AI 生成 · 未确认";
}
