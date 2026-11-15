import type { ExperimentSummary } from "@/api/types/draft";
import type { ReportOut, ReportStatus } from "@/api/modules/reports";
import { formatDateTime } from "@/features/datetime";

/**
 * #21 学生任务列表的连接逻辑：实验（下发口径）× 我的报告（状态机）按 experiment_id 关联。
 * 后端权威是"每个已下发实验对应本人一份报告"；报告尚未生成时给"查看要求"入口。
 * 这里只做纯映射，便于单测覆盖分发规则，页面只负责渲染。
 */
export interface StudentTask {
  experiment: ExperimentSummary;
  report: ReportOut | null;
}

export type TaskActionKind = "none" | "requirements" | "report";

export interface TaskAction {
  kind: TaskActionKind;
  label: string;
}

export function buildTasks(
  experiments: ExperimentSummary[],
  reports: ReportOut[],
): StudentTask[] {
  const byExperiment = new Map(reports.map((report) => [report.experiment_id, report]));
  return experiments.map((experiment) => ({
    experiment,
    report: byExperiment.get(experiment.experiment_id) ?? null,
  }));
}

/** 报告状态 → 学生下一步文案（与后端状态机一一对应，Record 保证穷尽）。 */
export const REPORT_ACTION_LABEL: Record<ReportStatus, string> = {
  DRAFT: "查看并提交",
  SUBMITTED: "查看进度",
  PARSING: "查看进度",
  AWAITING_REVIEW: "查看提交",
  CONFIRMED: "查看提交",
  RETURNED: "查看批注",
  WITHDRAWN: "查看草稿",
  PUBLISHED: "查看反馈",
};

export function taskAction(task: StudentTask): TaskAction {
  if (task.experiment.status !== "PUBLISHED") return { kind: "none", label: "未下发" };
  if (!task.report) return { kind: "requirements", label: "查看要求" };
  return { kind: "report", label: REPORT_ACTION_LABEL[task.report.status] };
}

export interface DueView {
  date: string;
  sub: string;
  urgent: boolean;
}

const DAY_MS = 86_400_000;

/** 截止时间显示口径：临期（≤4 天）用 warning 文案，逾期标"已截止"。日期走全站统一口径。 */
export function formatDue(dueAt: string | null, now: Date = new Date()): DueView {
  if (!dueAt) return { date: "未设置", sub: "", urgent: false };
  const due = new Date(dueAt);
  const date = formatDateTime(dueAt);
  const diffDays = Math.ceil((due.getTime() - now.getTime()) / DAY_MS);
  if (diffDays < 0) return { date, sub: "已截止", urgent: false };
  return { date, sub: `还剩 ${diffDays} 天`, urgent: diffDays <= 4 };
}
