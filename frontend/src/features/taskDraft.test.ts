import { describe, expect, it } from "vitest";
import type { TaskDraftFieldRead, TaskDraftRead } from "@/api/modules/taskDrafts";
import type { components } from "@/api/types/openapi";
import {
  confirmGate,
  fieldOriginLabel,
  formatConfidence,
  orderedFields,
  publishBlocker,
  summarizeFields,
  TASK_FIELD_KINDS,
  TASK_FIELD_LABEL,
  validateTemplateSections,
} from "@/features/taskDraft";

type SectionInput = components["schemas"]["TemplateSectionDraftInput"];

function field(
  kind: TaskDraftFieldRead["field_kind"],
  status: TaskDraftFieldRead["status"],
): TaskDraftFieldRead {
  return {
    id: TASK_FIELD_KINDS.indexOf(kind) + 1,
    field_kind: kind,
    status,
    content: status === "PRESENT" ? `${TASK_FIELD_LABEL[kind]}内容` : null,
    confidence: status === "PRESENT" ? "0.9" : null,
    uncertainty_reason: status === "UNCERTAIN" ? "两处表述不一致" : null,
    sort_order: TASK_FIELD_KINDS.indexOf(kind) + 1,
    evidences: [],
  };
}

function draft(overrides: Partial<TaskDraftRead> = {}): TaskDraftRead {
  return {
    id: 1,
    experiment_id: 9,
    job_id: null,
    template_id: 2,
    version: 1,
    status: "DRAFT",
    title: "草案",
    summary: null,
    overall_confidence: "0.8",
    confirmed_by: null,
    confirmed_at: null,
    created_at: "2026-11-15T00:00:00.000Z",
    updated_at: "2026-11-15T00:00:00.000Z",
    fields: TASK_FIELD_KINDS.map((kind) => field(kind, "PRESENT")),
    template: null,
    ...overrides,
  };
}

describe("六字段状态汇总", () => {
  it("齐全且全 PRESENT → 无未决", () => {
    const summary = summarizeFields(draft().fields);
    expect(summary).toEqual({ present: 6, missing: 0, uncertain: 0, unresolved: [] });
  });

  it("MISSING/UNCERTAIN 计数并按固定顺序列未决字段", () => {
    const fields = draft().fields.map((item) =>
      item.field_kind === "KEY_PARAMETERS"
        ? field("KEY_PARAMETERS", "MISSING")
        : item.field_kind === "OPERATION_REQUIREMENTS"
          ? field("OPERATION_REQUIREMENTS", "UNCERTAIN")
          : item,
    );
    const summary = summarizeFields(fields);
    expect(summary.present).toBe(4);
    expect(summary.missing).toBe(1);
    expect(summary.uncertain).toBe(1);
    expect(summary.unresolved).toEqual(["OPERATION_REQUIREMENTS", "KEY_PARAMETERS"]);
  });

  it("缺字段按未决处理，宁可多问一次", () => {
    const summary = summarizeFields(draft().fields.slice(0, 5));
    expect(summary.unresolved).toEqual(["REPORT_REQUIREMENTS"]);
  });

  it("orderedFields 乱序输入也按六字段顺序输出，缺失补空卡", () => {
    const shuffled = [...draft().fields].reverse().slice(0, 4);
    const ordered = orderedFields(shuffled);
    expect(ordered.map((item) => item.field_kind)).toEqual(TASK_FIELD_KINDS);
    const filled = ordered.find((item) => item.id < 0);
    expect(filled?.status).toBe("MISSING");
  });
});

describe("确认与下发闸门", () => {
  it("全 PRESENT → ready", () => {
    expect(confirmGate(draft())).toEqual({ state: "ready" });
  });

  it("有未决 → uncertain 且携带字段清单", () => {
    const gated = confirmGate(
      draft({ fields: draft().fields.map((item) => (item.field_kind === "PURPOSE" ? field("PURPOSE", "MISSING") : item)) }),
    );
    expect(gated).toEqual({ state: "uncertain", unresolved: ["PURPOSE"] });
  });

  it("CONFIRMED → locked（不再看字段）", () => {
    expect(confirmGate(draft({ status: "CONFIRMED" }))).toEqual({ state: "locked" });
  });

  it("下发阻断文案三态", () => {
    expect(publishBlocker(null)).toContain("尚未生成");
    expect(publishBlocker(draft())).toContain("草案尚未确认");
    expect(publishBlocker(draft({ status: "CONFIRMED" }))).toContain("模板尚未确认");
    expect(
      publishBlocker(
        draft({
          status: "CONFIRMED",
          template: { status: "CONFIRMED" } as TaskDraftRead["template"],
        }),
      ),
    ).toBeNull();
  });
});

describe("置信度显示口径", () => {
  it("字符串 Decimal 转百分比，非法值给破折号", () => {
    expect(formatConfidence("0.93")).toBe("93%");
    expect(formatConfidence(0.5)).toBe("50%");
    expect(formatConfidence(null)).toBe("—");
    expect(formatConfidence("abc")).toBe("—");
  });
});

describe("模板章节校验", () => {
  const okSection: SectionInput = { key: "purpose", title: "实验目的", answer_type: "TEXT", required: true, sort_order: 1 };

  it("合法章节无问题", () => {
    expect(validateTemplateSections([okSection, { ...okSection, key: "data", title: "数据", sort_order: 2 }])).toEqual([]);
  });

  it("空列表被挡", () => {
    expect(validateTemplateSections([]).some((issue) => issue.index === -1)).toBe(true);
  });

  it("key 重复 / 非法格式 / 空标题分别报行内问题", () => {
    const issues = validateTemplateSections([
      okSection,
      { ...okSection, key: "purpose", sort_order: 2 },
      { ...okSection, key: "1Bad", title: "x", sort_order: 3 },
      { ...okSection, key: "c", title: "  ", sort_order: 4 },
    ]);
    expect(issues.map((issue) => issue.code)).toEqual(["KEY_DUPLICATED", "KEY_PATTERN", "TITLE_REQUIRED"]);
    expect(issues.map((issue) => issue.index)).toEqual([1, 2, 3]);
  });

  it("sort_order 重复报行内问题", () => {
    const issues = validateTemplateSections([okSection, { ...okSection, key: "data" }]);
    expect(issues.map((issue) => issue.code)).toEqual(["SORT_ORDER_DUPLICATED"]);
  });

  it("answer_type 不在七值集合内被挡（宽容后端 422 之前的前端闸门）", () => {
    const issues = validateTemplateSections([
      { ...okSection, answer_type: "AUDIO" as SectionInput["answer_type"] },
    ]);
    expect(issues.map((issue) => issue.code)).toContain("ANSWER_TYPE_INVALID");
  });
});

describe("字段卡来源文案", () => {
  it("修订前后文案切换", () => {
    expect(fieldOriginLabel(false)).toBe("AI 生成 · 未确认");
    expect(fieldOriginLabel(true)).toBe("教师为准");
  });
});
