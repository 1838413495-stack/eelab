import type { ComponentType } from "react";
import {
  ApartmentOutlined,
  AuditOutlined,
  CalculatorOutlined,
  CheckCircleOutlined,
  CloseCircleOutlined,
  DashboardOutlined,
  DiffOutlined,
  EditOutlined,
  ExclamationCircleOutlined,
  FileImageOutlined,
  MinusCircleOutlined,
  ProfileOutlined,
  QuestionCircleOutlined,
  SlidersOutlined,
} from "@ant-design/icons";
import type { StatusTone } from "@/components/StatusTag";
import type { TaskFieldStatus } from "@/api/modules/taskDrafts";
import type {
  EvidenceKind,
  EvidenceSource,
  UncertaintySeverity,
  UncertaintyStatus,
} from "@/api/modules/aiReviews";

/**
 * AI 状态视觉语言的唯一词表（docs/ai-visual-language.md）。
 * 来源 / 严重度 / 处置态 / 疑点 code 的文案、tone 与图标只在这里定义，页面不得各自映射。
 */

/** AI 区域固定免责句，承载 AI 分数的容器都要带（规范第 0 节）。 */
export const AI_DISCLAIMER = "仅供教师参考，不构成最终成绩";

/** 非成绩语境（任务草案、模板、量规建议）的免责句；每个承载容器带一次，不逐字段重复。 */
export const AI_DRAFT_DISCLAIMER = "AI 生成内容仅供教师参考，须经教师确认后方可生效";

/** L2 判断层：NHR 的文案占据分数位，任何界面不得给它补 0、破折号或占位数字。 */
export const VERDICT_NHR_LABEL = "待人工判断";

/** 任一维度 NHR 时 AI 建议总分的固定说法（规范第 4 节）。 */
export const AI_TOTAL_WITHHELD_LABEL = "待人工判断，不给总分";

/** L1 来源层：AI 生成未确认 vs 教师为准。差异靠色相 + 线型，不靠状态标签。 */
export type AiProvenance = "ai" | "teacher";

export const PROVENANCE_LABEL: Record<AiProvenance, string> = {
  ai: "AI 生成 · 未确认",
  teacher: "教师为准",
};

/** 教师本轮改过即「教师为准」；未动的 AI 内容保持「AI 生成 · 未确认」。 */
export function provenanceOf(edited: boolean): AiProvenance {
  return edited ? "teacher" : "ai";
}

/** 疑点 code 封闭词表（scoring.py 提示词第 7 条），集合外的值不配图标。 */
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

const UNCERTAINTY_CODE_ICON_MAP: Record<UncertaintyCode, ComponentType> = {
  UNREADABLE_IMAGE: FileImageOutlined,
  UNRECOGNIZED_CIRCUIT: ApartmentOutlined,
  VALUE_MISMATCH: CalculatorOutlined,
  DATA_CONTRADICTION: DiffOutlined,
  CONDITION_MISSING: SlidersOutlined,
  SECTION_MISSING: ProfileOutlined,
  EVIDENCE_MISSING: AuditOutlined,
  CRITERIA_AMBIGUOUS: QuestionCircleOutlined,
  LOW_CONFIDENCE: DashboardOutlined,
};

/** 词表外的 code 照常展示原文，但拿不到图标——封闭集合由渲染层兜底。 */
export function uncertaintyCodeLabel(code: string): string {
  return UNCERTAINTY_CODE_LABEL[code as UncertaintyCode] ?? code;
}

export function uncertaintyCodeIcon(code: string): ComponentType | null {
  return UNCERTAINTY_CODE_ICON_MAP[code as UncertaintyCode] ?? null;
}

/** L3 严重度：文案 + tone + 图标（高危红、中取样绿、低灰）。 */
export const SEVERITY_LABEL: Record<UncertaintySeverity, string> = {
  HIGH: "高危",
  MEDIUM: "中",
  LOW: "低",
};

export const SEVERITY_TONE: Record<UncertaintySeverity, StatusTone> = {
  HIGH: "error",
  MEDIUM: "warning",
  LOW: "neutral",
};

const SEVERITY_ICON_MAP: Record<UncertaintySeverity, ComponentType> = {
  HIGH: CloseCircleOutlined,
  MEDIUM: ExclamationCircleOutlined,
  LOW: MinusCircleOutlined,
};

export function severityIcon(severity: UncertaintySeverity): ComponentType {
  return SEVERITY_ICON_MAP[severity];
}

/**
 * 处置态。UNRESOLVED 不贴标签——「未处置」由在场的操作按钮表达（规范 3.3）。
 * 已改判走 processing：它是一次教师改写，不是成功结论。
 */
export type ResolvedUncertaintyStatus = Exclude<UncertaintyStatus, "UNRESOLVED">;

export const RESOLVED_STATUS_LABEL: Record<ResolvedUncertaintyStatus, string> = {
  ACCEPTED: "已采信",
  OVERRIDDEN: "已改判",
};

export const RESOLVED_STATUS_TONE: Record<ResolvedUncertaintyStatus, StatusTone> = {
  ACCEPTED: "success",
  OVERRIDDEN: "processing",
};

export const RESOLVED_STATUS_ICON: Record<ResolvedUncertaintyStatus, ComponentType> = {
  ACCEPTED: CheckCircleOutlined,
  OVERRIDDEN: EditOutlined,
};

/**
 * 草案字段状态 tone（规范第 2 节）。PRESENT 的语义随来源层：
 * AI 草案里只是"提取到了、还没人认账"，走 processing；教师改过才是 success。
 * AI 区域禁止成功绿，写死 success 会让未确认内容看起来像已定论。
 */
export function fieldStatusTone(status: TaskFieldStatus, provenance: AiProvenance): StatusTone {
  if (status === "MISSING") return "warning";
  if (status === "UNCERTAIN") return "error";
  return provenance === "teacher" ? "success" : "processing";
}

/** L4 证据标识：kind / source 只进徽标悬浮说明，不进徽标正文（规范第 5 节）。 */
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

/** 置信度只作辅助小字：百分比取整，非法或缺失给破折号，绝不显示 0。 */
export function formatConfidence(confidence: string | number | null | undefined): string {
  const value = typeof confidence === "string" ? Number(confidence) : confidence;
  if (value == null || !Number.isFinite(value)) return "—";
  return `${Math.round(value * 100)}%`;
}
