import { describe, expect, it } from "vitest";
import type { ExperimentSummary } from "@/api/types/draft";
import type { ReportOut, ReportStatus } from "@/api/modules/reports";
import { REPORT_ACTION_LABEL, buildTasks, formatDue, taskAction } from "./studentTasks";

function experiment(
  experimentId: number,
  status: ExperimentSummary["status"] = "PUBLISHED",
  dueAt: string | null = "2026-11-20T23:59:59.000Z",
): ExperimentSummary {
  return {
    experiment_id: experimentId,
    course_id: 7,
    title: `实验 ${experimentId}`,
    status,
    due_at: dueAt,
  };
}

function report(experimentId: number, status: ReportStatus): ReportOut {
  return {
    id: 300 + experimentId,
    experiment_id: experimentId,
    student_id: 1001,
    template_id: 11,
    title: `报告 ${experimentId}`,
    status,
    source: "ONLINE",
    latest_version: 2,
    submitted_version: status === "DRAFT" ? null : 2,
    parse_attempts: status === "DRAFT" ? 0 : 1,
    submitted_at: status === "DRAFT" ? null : "2026-11-14T10:00:00.000Z",
    returned_at: null,
    import_batch_id: null,
    created_at: "2026-11-01T08:00:00.000Z",
    updated_at: "2026-11-14T10:00:00.000Z",
  };
}

const NOW = new Date("2026-11-15T00:00:00.000Z");

describe("buildTasks 实验 × 报告 join", () => {
  it("以实验为准：报告缺失给 null，多余报告忽略", () => {
    const tasks = buildTasks([experiment(5), experiment(6)], [report(6, "SUBMITTED"), report(99, "DRAFT")]);
    expect(tasks.map((task) => task.report ?? "none")).toEqual(["none", expect.objectContaining({ experiment_id: 6 })]);
  });
});

describe("taskAction 下一步分发", () => {
  it("未下发实验不给出入口", () => {
    expect(taskAction({ experiment: experiment(5, "DRAFT"), report: null })).toEqual({
      kind: "none",
      label: "未下发",
    });
  });

  it("已下发但没有报告 → 先看要求", () => {
    expect(taskAction({ experiment: experiment(5), report: null })).toEqual({
      kind: "requirements",
      label: "查看要求",
    });
  });

  it("八值状态各有文案，且都指向报告页", () => {
    const statuses: ReportStatus[] = [
      "DRAFT",
      "SUBMITTED",
      "PARSING",
      "AWAITING_REVIEW",
      "CONFIRMED",
      "PUBLISHED",
      "RETURNED",
      "WITHDRAWN",
    ];
    for (const status of statuses) {
      const action = taskAction({ experiment: experiment(5), report: report(5, status) });
      expect(action.kind).toBe("report");
      expect(action.label).toBe(REPORT_ACTION_LABEL[status]);
    }
  });

  it("#21 阶段草稿仍是「查看并提交」，撰写入口随 #22 编辑器改回继续撰写", () => {
    expect(REPORT_ACTION_LABEL.DRAFT).toBe("查看并提交");
  });
});

describe("formatDue 截止口径", () => {
  it("未设置截止时间", () => {
    expect(formatDue(null, NOW)).toEqual({ date: "未设置", sub: "", urgent: false });
  });

  it("逾期标已截止，不标临期", () => {
    const due = formatDue("2026-11-12T23:59:59.000Z", NOW);
    expect(due.sub).toBe("已截止");
    expect(due.urgent).toBe(false);
  });

  it("四天内临期，更早的不临期", () => {
    expect(formatDue("2026-11-18T23:59:59.000Z", NOW)).toMatchObject({ urgent: true });
    expect(formatDue("2026-11-18T23:59:59.000Z", NOW).sub).toBe("还剩 4 天");
    expect(formatDue("2026-12-10T23:59:59.000Z", NOW)).toMatchObject({ urgent: false });
  });
});
