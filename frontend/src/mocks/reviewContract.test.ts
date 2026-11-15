import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { setupServer } from "msw/node";
import { ApiError } from "@/api/envelope";
import { API_BASE_URL } from "@/api/config";
import {
  addComment,
  confirmReview,
  createBatch,
  getReviewDetail,
  listReviewQueue,
  publishBatch,
  resolveUncertainty,
  revokeBatch,
  startReview,
  updateDimensionScores,
} from "@/api/modules/reviews";
import {
  getReportEvidenceResult,
  listReportEvidence,
  listReportUncertainties,
} from "@/api/modules/aiReviews";
import { reviewsHandlers } from "@/mocks/handlers/reviews";
import { aiReviewsHandlers } from "@/mocks/handlers/aiReviews";
import { reportsHandlers } from "@/mocks/handlers/reports";
import { rubricsHandlers } from "@/mocks/handlers/rubrics";
import { useSession } from "@/stores/session";
import type { Identity } from "@/stores/session";

/**
 * #29 批阅工作台的写侧契约，打在 mock 端点上——断言的是 `review/service.py` 的规则本身：
 * 队列派生口径、两段式全量维度分校验、改分必写理由、确认闸门 reason 顺序、
 * 疑点处置幂等、批次发布回写报告状态。接真实后端时同一批断言应当原样成立。
 */

const TEACHER: Identity = {
  user_id: 2001,
  name: "林老师",
  role: "TEACHER",
  class_ids: [3, 4],
  course_ids: [7],
};

const server = setupServer(...reviewsHandlers, ...aiReviewsHandlers, ...reportsHandlers, ...rubricsHandlers);

beforeAll(() => {
  server.listen({ onUnhandledRequest: "error" });
  useSession.getState().setSession("mock.TEACHER.2001", TEACHER);
});
afterAll(() => {
  useSession.getState().clear();
  server.close();
});

async function rejection(promise: Promise<unknown>): Promise<ApiError> {
  try {
    await promise;
  } catch (error) {
    if (!(error instanceof ApiError)) throw error;
    return error;
  }
  throw new Error("期望请求失败，实际成功");
}

describe("复核队列", () => {
  it("experiment_id 缺失直接 422——没有全校待办视图", async () => {
    const res = await fetch(`${API_BASE_URL}/reviews/queue`, {
      headers: { Authorization: "Bearer mock.TEACHER.2001" },
    });
    expect(res.status).toBe(422);
    const body = (await res.json()) as { code: string };
    expect(body.code).toBe("COMMON_VALIDATION_ERROR");
  });

  it("FULL 按报告 id 升序给出实验 5 的三份；FOCUS 滤掉干净行", async () => {
    const full = await listReviewQueue(5, "FULL");
    expect(full.items.map((r) => r.report_id)).toEqual([307, 308, 309]);
    expect(full.items[0].review_status).toBe("IN_PROGRESS"); // 307 演示断点续批
    expect(full.items[2].unresolved_high_count).toBe(0);

    const focus = await listReviewQueue(5, "FOCUS");
    expect(focus.items.map((r) => r.report_id)).toEqual([307, 308]);
  });

  it("307 结果钉 v1、报告已重交 v2：计数与 stale 信息随行走", async () => {
    const { items } = await listReviewQueue(5, "FULL");
    const stale = items.find((r) => r.report_id === 307)!;
    expect(stale.submitted_version).toBe(2);
    expect(stale.unresolved_high_count).toBe(1);
    const nhr = items.find((r) => r.report_id === 308)!;
    expect(nhr.needs_human_review_count).toBe(1);
    expect(nhr.suggested_total_score).toBeNull(); // NHR 时不给 AI 总分
  });
});

describe("开始复核", () => {
  it("按教师幂等：重进拿回同一个 IN_PROGRESS 会话", async () => {
    const first = await startReview(307, { mode: "FULL" });
    const again = await startReview(307, { mode: "FULL" });
    expect(again.review_id).toBe(first.review_id);
    expect(again.status).toBe("IN_PROGRESS");
  });

  it("没有 AI 结果的报告 404（催办归 #28 名单）", async () => {
    const error = await rejection(startReview(303, { mode: "FULL" }));
    expect(error.code).toBe("REVIEW_AI_RESULT_NOT_FOUND");
    expect(error.httpStatus).toBe(404);
  });

  it("状态不对的报告 409 REPORT_NOT_REVIEWABLE", async () => {
    const error = await rejection(startReview(302, { mode: "FULL" }));
    expect(error.code).toBe("REVIEW_REPORT_NOT_REVIEWABLE");
    expect(error.httpStatus).toBe(409);
  });
});

describe("维度分全量 PUT", () => {
  it("漏维度 400 并点名缺的是谁（两段式：先验全部再落库）", async () => {
    await startReview(308, { mode: "FULL" });
    const detail = await getReviewDetail(308);
    const [d0, d1] = detail.teacher_scores!;
    const error = await rejection(
      updateDimensionScores(308, {
        scores: [
          { dimension_id: d0.dimension_id, score: Number(d0.ai_score ?? 0) },
          { dimension_id: d1.dimension_id, score: 0, reason: "先占位。" },
        ],
      }),
    );
    expect(error.code).toBe("REVIEW_DIMENSION_SCORE_INVALID");
    expect((error.details as { missing_dimension_ids: number[] }).missing_dimension_ids).toHaveLength(1);
    // 校验失败不落半个批次：总分仍是 null
    const after = await getReviewDetail(308);
    expect(after.review!.total_score).toBeNull();
  });

  it("分数超出维度满分 400，message 带维度 key", async () => {
    const detail = await getReviewDetail(308);
    const dims = detail.teacher_scores!;
    const error = await rejection(
      updateDimensionScores(308, {
        scores: dims.map((d) => ({ dimension_id: d.dimension_id, score: Number(d.max_score) + 1 })),
      }),
    );
    expect(error.message).toContain("超出满分");
  });

  it("偏离 AI 建议不带理由 400 SCORE_REASON_REQUIRED；补齐后按镜像公式落总分", async () => {
    const detail = await getReviewDetail(308);
    const dims = detail.teacher_scores!;
    const error = await rejection(
      updateDimensionScores(
        308,
        { scores: dims.map((d) => ({ dimension_id: d.dimension_id, score: Number(d.max_score) })) },
      ),
    );
    expect(error.code).toBe("REVIEW_SCORE_REASON_REQUIRED");

    const session = await updateDimensionScores(308, {
      scores: dims.map((d) => ({
        dimension_id: d.dimension_id,
        score: Number(d.ai_score ?? 20),
        reason: d.ai_score === null ? "结论缺量化支撑，按数据完整性折中给分。" : undefined,
      })),
    });
    expect(session.status).toBe("IN_PROGRESS");
    expect(session.total_score).toBe("65.00"); // 24/30·30 + 20/40·40 + 21/30·30
  });
});

describe("疑点处置", () => {
  it("处置前 307 闸门含 unresolved_high_uncertainties", async () => {
    const detail = await getReviewDetail(307);
    expect(detail.gate.unresolved_high_count).toBe(1);
    expect(detail.gate.reasons).toContain("unresolved_high_uncertainties");
    expect(detail.gate.can_confirm).toBe(false);
  });

  it("UNRESOLVED → ACCEPTED，重复处置 409，未知 id 404", async () => {
    const detail = await getReviewDetail(307);
    const high = detail.ai_result.uncertainties.find((u) => u.severity === "HIGH")!;
    await resolveUncertainty(307, high.id, { status: "ACCEPTED", note: "已与学生对齐" });
    const after = await getReviewDetail(307);
    const resolved = after.ai_result.uncertainties.find((u) => u.id === high.id)!;
    expect(resolved.status).toBe("ACCEPTED");
    expect(resolved.resolved_by).toBe(2001);

    const dup = await rejection(resolveUncertainty(307, high.id, { status: "OVERRIDDEN" }));
    expect(dup.code).toBe("REVIEW_UNCERTAINTY_ALREADY_RESOLVED");
    const missing = await rejection(resolveUncertainty(307, 999999, { status: "ACCEPTED" }));
    expect(missing.code).toBe("REVIEW_UNCERTAINTY_NOT_FOUND");
  });
});

describe("确认闸门", () => {
  it("307 结果过期优先拦截：409 AI_RESULT_STALE", async () => {
    const detail = await getReviewDetail(307);
    expect(detail.gate.ai_result_stale).toBe(true);
    const error = await rejection(confirmReview(307, {}));
    expect(error.code).toBe("REVIEW_AI_RESULT_STALE");
  });

  it("309 补全分数（NHR 之外等值）后确认成功并回写报告状态", async () => {
    await startReview(309, { mode: "FULL" });
    const detail = await getReviewDetail(309);
    const dims = detail.teacher_scores!;
    expect(detail.gate.reasons).toEqual(["missing_dimension_scores"]);
    await updateDimensionScores(309, {
      scores: dims.map((d) => ({ dimension_id: d.dimension_id, score: Number(d.ai_score ?? 0) })),
    });
    const session = await confirmReview(309, { note: "证据链完整" });
    expect(session.status).toBe("CONFIRMED");
    expect(session.total_score).toBe("89.00");

    const after = await getReviewDetail(309);
    expect(after.report.status).toBe("CONFIRMED");
    // 再编辑被并发闸拦下
    const err = await rejection(updateDimensionScores(309, { scores: [] }));
    expect(err.code).toBe("REVIEW_ALREADY_CONFIRMED");
  });
});

describe("批语", () => {
  it("贴维度批语 201；维度不属于钉住版本时 422", async () => {
    const detail = await getReviewDetail(308);
    const dim = detail.teacher_scores![0];
    const comment = await addComment(308, {
      content: "误差讨论请补逐频点偏差。",
      dimension_id: dim.dimension_id,
      visibility: "STUDENT",
    });
    expect(comment.id).toBeGreaterThan(0);
    const error = await rejection(
      addComment(308, { content: "坏维度", dimension_id: 999998, visibility: "STUDENT" }),
    );
    expect(error.httpStatus).toBe(422);
  });
});

describe("发布批次", () => {
  it("未确认的报告进批次被 409 点名", async () => {
    const error = await rejection(
      createBatch({ experiment_id: 5, report_ids: [308, 309] }, "batch-mixed"),
    );
    expect(error.code).toBe("REVIEW_NOT_CONFIRMABLE");
  });

  it("幂等重放拿回同一批次；发布回写 PUBLISHED，撤回退回 CONFIRMED", async () => {
    const created = await createBatch({ experiment_id: 5, report_ids: [309] }, "batch-309");
    const replay = await createBatch({ experiment_id: 5, report_ids: [309] }, "batch-309");
    expect(replay.id).toBe(created.id);
    expect(created.items![0].total_score).toBe("89.00");

    const published = await publishBatch(created.id);
    expect(published.status).toBe("PUBLISHED");
    const detail = await getReviewDetail(309);
    expect(detail.report.status).toBe("PUBLISHED");
    // 发布后不再出现在队列
    const { items } = await listReviewQueue(5, "FULL");
    expect(items.some((r) => r.report_id === 309)).toBe(false);

    const revoked = await revokeBatch(created.id, "分数复核发现口径问题");
    expect(revoked.status).toBe("REVOKED");
    const after = await getReviewDetail(309);
    expect(after.report.status).toBe("CONFIRMED");
  });
});

describe("AI 结果读取面", () => {
  it("result 端点里 NHR 维度 score 为 null 而不是 0", async () => {
    const result = await getReportEvidenceResult(308);
    const nhr = result.scores!.find((s) => s.verdict === "NEEDS_HUMAN_REVIEW")!;
    expect(nhr.score).toBeNull();
  });

  it("证据可按 kind 过滤，TABLE 单元带 row/column/header 定位", async () => {
    const page = await listReportEvidence(307, { kind: "TABLE" });
    expect(page.items).toHaveLength(2);
    expect(page.items[0].locator).toMatchObject({ row: expect.any(Number), header: expect.any(String) });
  });

  it("疑点按严重度降序（HIGH 在前）", async () => {
    const page = await listReportUncertainties(307);
    expect(page.items[0].severity).toBe("HIGH");
  });
});
