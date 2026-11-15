import { describe, expect, it } from "vitest";
import type { QueueItemRead } from "@/api/modules/reviews";
import {
  aiTotalLabel,
  computeTeacherTotal,
  confirmBlockers,
  dimensionMaxScore,
  dimensionScoreLabel,
  gateReasonText,
  isFocusRow,
  needsReason,
  uncertaintyCodeLabel,
} from "@/features/review";
import type { DimensionScoreRead } from "@/api/modules/aiReviews";

function score(over: Partial<DimensionScoreRead> = {}): DimensionScoreRead {
  return {
    dimension_id: 1,
    score: "8.00",
    confidence: "0.90",
    verdict: "SUGGEST",
    rationale: null,
    evidence_ids: [],
    uncertainty_ids: [],
    ...over,
  };
}

function row(over: Partial<QueueItemRead> = {}): QueueItemRead {
  return {
    report_id: 303,
    experiment_id: 7,
    student_id: 1001,
    student_name: "演示学生",
    submitted_version: 2,
    report_status: "AWAITING_REVIEW",
    review_id: null,
    review_status: null,
    ai_result_id: 1,
    suggested_total_score: "85.00",
    needs_human_review_count: 0,
    unresolved_high_count: 0,
    unresolved_medium_count: 0,
    ...over,
  };
}

describe("dimensionMaxScore", () => {
  it("优先用量规显式 max_score", () => {
    expect(dimensionMaxScore(100, "25.00", "30.00")).toBe(30);
  });
  it("缺省按 total × weight / 100，两位小数", () => {
    expect(dimensionMaxScore(120, "25.00", null)).toBe(30);
    expect(dimensionMaxScore(100, "12.50", null)).toBe(12.5);
    expect(dimensionMaxScore(35, "35.00", null)).toBe(12.25);
  });
});

describe("computeTeacherTotal", () => {
  it("Σ(score/max × weight) × total/100", () => {
    const dims = [
      { score: "20.00", weightPercent: "50.00", maxScore: 40 },
      { score: "10.00", weightPercent: "50.00", maxScore: 20 },
    ];
    expect(computeTeacherTotal(dims, 100)).toBe("50.00");
  });
  it("缺分按 0 计入预览", () => {
    const dims = [
      { score: null, weightPercent: "60.00", maxScore: 60 },
      { score: "40.00", weightPercent: "40.00", maxScore: 40 },
    ];
    expect(computeTeacherTotal(dims, 100)).toBe("40.00");
  });
  it("总分非 100 时按比例折算", () => {
    const dims = [{ score: "5.00", weightPercent: "100.00", maxScore: 10 }];
    expect(computeTeacherTotal(dims, 150)).toBe("75.00");
  });
});

describe("needsReason", () => {
  it("AI 分为 null 一律要理由（含 NHR）", () => {
    expect(needsReason(null, "6")).toBe(true);
  });
  it("偏离 AI 建议要理由，等值不要", () => {
    expect(needsReason("6.00", "5.50")).toBe(true);
    expect(needsReason("6.00", "6")).toBe(false);
  });
});

describe("dimensionScoreLabel", () => {
  it("NHR 显示待人工判断，绝不显示 0 或—", () => {
    expect(dimensionScoreLabel(null, "NEEDS_HUMAN_REVIEW")).toBe("待人工判断");
    expect(dimensionScoreLabel(null, "SUGGEST")).toBe("—");
    expect(dimensionScoreLabel("8.00", "SUGGEST")).toBe("8.00");
  });
});

describe("aiTotalLabel", () => {
  it("任一 NHR 就不给 AI 总分", () => {
    const scores = [score(), score({ verdict: "NEEDS_HUMAN_REVIEW", score: null })];
    expect(aiTotalLabel(scores, "85.00")).toBeNull();
  });
  it("全部 SUGGEST 时回显建议总分", () => {
    expect(aiTotalLabel([score()], "85.00")).toBe("85.00");
  });
});

describe("isFocusRow", () => {
  it("高/中疑点或 NHR 任一为正进 FOCUS", () => {
    expect(isFocusRow(row())).toBe(false);
    expect(isFocusRow(row({ unresolved_medium_count: 1 }))).toBe(true);
    expect(isFocusRow(row({ needs_human_review_count: 2 }))).toBe(true);
  });
});

describe("gate 文案与确认自检", () => {
  it("封闭 reason 词表给中文文案，词表外原样透出", () => {
    expect(gateReasonText("unresolved_high_uncertainties")).toContain("高危疑点");
    expect(gateReasonText("something_new")).toBe("something_new");
  });
  it("stale 优先于缺分，顺序与后端闸门一致", () => {
    const blockers = confirmBlockers({
      ai_result_stale: true,
      rubric_version_stale: false,
      can_confirm: false,
      missing_dimension_ids: [3],
      reasons: ["ai_result_stale", "missing_dimension_scores"],
      unresolved_high_count: 0,
    });
    expect(blockers[0]).toContain("AI 预评已过期");
    expect(blockers[1]).toContain("维度未给分");
    expect(blockers).toHaveLength(2);
  });
  it("可确认时无阻断", () => {
    const blockers = confirmBlockers({
      ai_result_stale: false,
      rubric_version_stale: false,
      can_confirm: true,
      missing_dimension_ids: [],
      reasons: [],
      unresolved_high_count: 0,
    });
    expect(blockers).toEqual([]);
  });
});

describe("uncertaintyCodeLabel", () => {
  it("九个封闭 code 有中文，词表外原样", () => {
    expect(uncertaintyCodeLabel("DATA_CONTRADICTION")).toBe("数据矛盾");
    expect(uncertaintyCodeLabel("LOW_CONFIDENCE")).toBe("把握不足");
    expect(uncertaintyCodeLabel("FUTURE_CODE")).toBe("FUTURE_CODE");
  });
});
