import { buildUrl, request, sseRequestHeaders } from "@/api/client";
import { openSse } from "@/api/sse";
import type { SseCallbacks } from "@/api/sse";
import type { components } from "@/api/types/openapi";

export type ReviewJobOut = components["schemas"]["ReviewJobOut"];
export type CreateReviewJobRequest = components["schemas"]["CreateReviewJobRequest"];
export type ResumeReviewJobOut = components["schemas"]["ResumeReviewJobOut"];

/**
 * 批量评阅受理：落库 + 投递编排任务，不等任何一份算完（202 + 快照）。
 * 入参只有 report_ids（1..500）与可选 rubric_version_id，没有 experiment_id——见契约第 8 节。
 * idempotencyKey 代表"这次动作"，同键重放返回同一任务（规范第 9 节）。
 */
export function createReviewJob(
  body: CreateReviewJobRequest,
  idempotencyKey?: string,
): Promise<ReviewJobOut> {
  return request<ReviewJobOut>({
    method: "POST",
    path: "/ai-reviews/jobs",
    body,
    idempotencyKey,
  });
}

/** 状态快照：轮询兜底与断线重连都读它。 */
export function fetchReviewJob(jobId: number): Promise<ReviewJobOut> {
  return request<ReviewJobOut>({ path: `/ai-reviews/jobs/${jobId}` });
}

/** 中断恢复：只重放确实没人管了的行；无可重放行时后端报 409 AI_JOB_NOT_RESUMABLE。 */
export function resumeReviewJob(jobId: number): Promise<ResumeReviewJobOut> {
  return request<ResumeReviewJobOut>({ method: "POST", path: `/ai-reviews/jobs/${jobId}/resume` });
}

/**
 * 打开进度事件流。首帧即当前状态，故晚连/重连都不会错过已结束的批次（规范第 9 节出帧规则 1）。
 * 事件名 progress/done/failed 由调用方据以判定是否停止——不在这里解析 data。
 */
export function openReviewJobEvents(
  jobId: number,
  callbacks: SseCallbacks,
  signal: AbortSignal,
): Promise<void> {
  return openSse(
    buildUrl(`/ai-reviews/jobs/${jobId}/events`),
    sseRequestHeaders(),
    callbacks,
    signal,
  );
}
