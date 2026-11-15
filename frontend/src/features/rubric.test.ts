import { describe, expect, it } from "vitest";
import type { RubricDimensionInput } from "@/api/modules/rubrics";
import {
  DEFAULT_RUBRIC_DIMENSIONS,
  canConfirm,
  computeMaxScore,
  confirmImpact,
  dimensionIssueText,
  enabledWeightSum,
  validateDimensions,
} from "@/features/rubric";

function dim(overrides: Partial<RubricDimensionInput> & { key: string }): RubricDimensionInput {
  return {
    name: overrides.key,
    weight_percent: "20.00",
    max_score: null,
    enabled: true,
    sort_order: 0,
    description: null,
    check_items: [],
    ...overrides,
  };
}

describe("默认五维（与后端 DEFAULT_RUBRIC_DIMENSIONS 对齐）", () => {
  it("键序与权重 25/25/20/15/15", () => {
    expect(DEFAULT_RUBRIC_DIMENSIONS.map((d) => [d.key, d.weight_percent])).toEqual([
      ["principle_design", "25.00"],
      ["implementation_data", "25.00"],
      ["analysis_problem_solving", "20.00"],
      ["engineering_practice", "15.00"],
      ["report_presentation", "15.00"],
    ]);
    expect(enabledWeightSum(DEFAULT_RUBRIC_DIMENSIONS)).toBe(100);
  });
});

describe("权重与 key 校验", () => {
  it("启用权重和为 100 时通过", () => {
    const dims = [dim({ key: "a", weight_percent: "60" }), dim({ key: "b", weight_percent: "40" })];
    expect(validateDimensions(dims)).toEqual([]);
  });

  it("停用维度不计入权重和", () => {
    const dims = [
      dim({ key: "a", weight_percent: "60" }),
      dim({ key: "b", weight_percent: "40" }),
      dim({ key: "c", weight_percent: "99", enabled: false }),
    ];
    expect(validateDimensions(dims)).toEqual([]);
    expect(enabledWeightSum(dims)).toBe(100);
  });

  it("权重和不为 100 报 WEIGHT_SUM，和为 0 也报", () => {
    const issues = validateDimensions([dim({ key: "a", weight_percent: "70" })]);
    expect(issues).toEqual([{ code: "WEIGHT_SUM", sum: 70 }]);
    expect(dimensionIssueText(issues[0])).toContain("当前 70.00");
  });

  it("全部停用报 NO_ENABLED 且不再重复报权重", () => {
    const issues = validateDimensions([dim({ key: "a", enabled: false })]);
    expect(issues).toEqual([{ code: "NO_ENABLED" }]);
  });

  it("key 重复与权重问题同时列出", () => {
    const issues = validateDimensions([
      dim({ key: "a", weight_percent: "30" }),
      dim({ key: "a", weight_percent: "30" }),
    ]);
    expect(issues.map((i) => i.code)).toEqual(["KEY_DUPLICATED", "WEIGHT_SUM"]);
    expect(dimensionIssueText(issues[0])).toContain("a");
  });
});

describe("max_score 推导", () => {
  it("total × weight / 100，两位小数", () => {
    expect(computeMaxScore("100.00", "30.00")).toBe("30.00");
    expect(computeMaxScore("150.00", "12.5")).toBe("18.75");
    expect(computeMaxScore(100, "33.33")).toBe("33.33");
    expect(computeMaxScore(100, "15")).toBe("15.00");
  });
});

describe("版本状态机", () => {
  it("只有 DRAFT 可确认", () => {
    expect(canConfirm("DRAFT")).toBe(true);
    expect(canConfirm("ACTIVE")).toBe(false);
    expect(canConfirm("SUPERSEDED")).toBe(false);
  });

  it("确认提示区分替换旧版与首次生效", () => {
    const versions = [
      { version: 1, status: "SUPERSEDED" as const },
      { version: 2, status: "ACTIVE" as const },
      { version: 3, status: "DRAFT" as const },
    ];
    expect(confirmImpact(versions, 3)).toContain("第 2 版转为「已取代」");
    expect(confirmImpact([{ version: 1, status: "DRAFT" as const }], 1)).toContain("没有生效版本");
  });
});
