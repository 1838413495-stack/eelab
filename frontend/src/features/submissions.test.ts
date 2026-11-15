import { describe, expect, it } from "vitest";
import {
  allRowsMatch,
  anomalyKindLabel,
  canConfirmReport,
  canReturnReport,
  gapDisplay,
  openAnomalies,
} from "@/features/submissions";
import type { ReportOut, ReportStatus, RosterGapOut } from "@/api/modules/reports";

function report(status: ReportStatus): ReportOut {
  return { id: 1, status, title: "报告", student_id: 1001 } as ReportOut;
}

function gap(reportId: number | null, status: ReportStatus | null): RosterGapOut {
  return {
    student_id: 1002,
    student_no: "20260002",
    name: "演示学生二",
    report_id: reportId,
    report_status: status,
  };
}

describe("提交管理台的判定与显示口径（#28）", () => {
  it("异常类型用业务名，不把枚举直接给人看", () => {
    expect(anomalyKindLabel("DUPLICATE_SUBMISSION")).toBe("重复提交");
    expect(anomalyKindLabel("PARSE_FAILED")).toBe("解析异常");
  });

  it("未提交名单区分没开过、草稿、退回与撤回", () => {
    expect(gapDisplay(gap(null, null))).toEqual({ label: "从未创建", tone: "neutral" });
    expect(gapDisplay(gap(1, "DRAFT")).label).toBe("草稿未提交");
    expect(gapDisplay(gap(1, "RETURNED"))).toEqual({ label: "退回未重交", tone: "warning" });
    expect(gapDisplay(gap(1, "WITHDRAWN")).label).toBe("已撤回");
  });

  it("退回含 SUBMITTED 但排除解析中；确认只对 AWAITING_REVIEW", () => {
    expect(canReturnReport("SUBMITTED")).toBe(true);
    expect(canReturnReport("AWAITING_REVIEW")).toBe(true);
    expect(canReturnReport("PARSING")).toBe(false);
    expect(canReturnReport("CONFIRMED")).toBe(false);
    expect(canConfirmReport("AWAITING_REVIEW")).toBe(true);
    expect(canConfirmReport("SUBMITTED")).toBe(false);
  });

  it("批量动作要求整批合法：空选与混选都不放行", () => {
    expect(allRowsMatch([], (row) => canConfirmReport(row.status))).toBe(false);
    expect(
      allRowsMatch([report("AWAITING_REVIEW"), report("AWAITING_REVIEW")], (row) =>
        canConfirmReport(row.status),
      ),
    ).toBe(true);
    expect(
      allRowsMatch([report("AWAITING_REVIEW"), report("SUBMITTED")], (row) =>
        canConfirmReport(row.status),
      ),
    ).toBe(false);
  });

  it("详情里只列未处理异常", () => {
    const anomalies = [
      { id: 1, status: "OPEN" },
      { id: 2, status: "RESOLVED" },
    ] as Parameters<typeof openAnomalies>[0];
    expect(openAnomalies(anomalies).map((item) => item.id)).toEqual([1]);
  });
});
