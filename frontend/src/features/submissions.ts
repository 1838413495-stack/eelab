import type {
  ReportAnomalyKind,
  ReportAnomalyOut,
  ReportOut,
  ReportStatus,
  RosterGapOut,
} from "@/api/modules/reports";

/** 提交管理台的四个视图；"未提交"与"异常"是现算的待办，不是报告状态。 */
export type SubmissionTab = "gaps" | "anomalies" | "review" | "all";

export const SUBMISSION_TABS: { key: SubmissionTab; label: string }[] = [
  { key: "gaps", label: "未提交" },
  { key: "anomalies", label: "异常" },
  { key: "review", label: "待复核" },
  { key: "all", label: "全部" },
];

export function anomalyKindLabel(kind: ReportAnomalyKind): string {
  return kind === "DUPLICATE_SUBMISSION" ? "重复提交" : "解析异常";
}

export function gapDisplay(gap: RosterGapOut): { label: string; tone: "neutral" | "warning" } {
  if (gap.report_id == null) return { label: "从未创建", tone: "neutral" };
  switch (gap.report_status) {
    case "DRAFT":
      return { label: "草稿未提交", tone: "neutral" };
    case "RETURNED":
      return { label: "退回未重交", tone: "warning" };
    case "WITHDRAWN":
      return { label: "已撤回", tone: "warning" };
    default:
      return { label: gap.report_status ?? "未提交", tone: "warning" };
  }
}

/** 退回的合法状态与后端 return_to_student 一致；解析中刻意不退。 */
export function canReturnReport(status: ReportStatus): boolean {
  return status === "SUBMITTED" || status === "AWAITING_REVIEW";
}

export function canConfirmReport(status: ReportStatus): boolean {
  return status === "AWAITING_REVIEW";
}

/** 批量动作只对整批都合法的行开放；混选时按钮禁用，避免半批 409。 */
export function allRowsMatch(rows: ReportOut[], predicate: (row: ReportOut) => boolean): boolean {
  return rows.length > 0 && rows.every(predicate);
}

export function openAnomalies(anomalies: ReportAnomalyOut[]): ReportAnomalyOut[] {
  return anomalies.filter((item) => item.status === "OPEN");
}
