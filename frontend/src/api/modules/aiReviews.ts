import { buildUrl, request, sseRequestHeaders } from "@/api/client";
import { openSse } from "@/api/sse";
import type { SseCallbacks } from "@/api/sse";
import type { components } from "@/api/types/openapi";

export type ReviewJobOut = components["schemas"]["ReviewJobOut"];
export type CreateReviewJobRequest = components["schemas"]["CreateReviewJobRequest"];
export type ResumeReviewJobOut = components["schemas"]["ResumeReviewJobOut"];
export type EvidenceAnalysisResultRead = components["schemas"]["EvidenceAnalysisResultRead"];
export type EvidenceRecordRead = components["schemas"]["EvidenceRecordRead"];
export type UncertaintyRecordRead = components["schemas"]["UncertaintyRecordRead"];
export type DimensionScoreRead = components["schemas"]["DimensionScoreRead"];
export type EvidenceKind = components["schemas"]["EvidenceKind"];
export type EvidenceSource = components["schemas"]["EvidenceSource"];
export type UncertaintySeverity = components["schemas"]["UncertaintySeverity"];
export type UncertaintyStatus = components["schemas"]["UncertaintyStatus"];
export type ScoreVerdict = components["schemas"]["ScoreVerdict"];

interface EvidencePage {
  items: EvidenceRecordRead[];
  total: number;
  page: number;
  page_size: number;
}

interface UncertaintyPage {
  items: UncertaintyRecordRead[];
  total: number;
  page: number;
  page_size: number;
}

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

/**
 * 报告的 AI 评阅结果（维度建议分 + 证据 + 疑点 + 数值核验）。
 * result_id 可回看历史版本；省略则取最新非 SUPERSEDED 结果（批阅钉住用的就是它）。
 * NHR 维度 score 为 null——前端绝不许显示成 0 分。
 */
export function getReportEvidenceResult(
  reportId: number,
  resultId?: number,
): Promise<EvidenceAnalysisResultRead> {
  return request<EvidenceAnalysisResultRead>({
    path: `/ai-reviews/reports/${reportId}/result`,
    query: { result_id: resultId },
  });
}

/** 分页取报告证据；按钉住的 report_version/dimension_id/kind 过滤（docs/evidence-schema.md 第 5 节）。 */
export function listReportEvidence(
  reportId: number,
  query: {
    report_version?: number;
    dimension_id?: number;
    kind?: EvidenceKind;
    page?: number;
    page_size?: number;
  } = {},
): Promise<EvidencePage> {
  return request<EvidencePage>({
    path: `/ai-reviews/reports/${reportId}/evidence`,
    query,
  });
}

/** 分页取人工复核疑点：severity 降序，高危在前。 */
export function listReportUncertainties(
  reportId: number,
  query: {
    report_version?: number;
    status?: UncertaintyStatus;
    severity?: UncertaintySeverity;
    page?: number;
    page_size?: number;
  } = {},
): Promise<UncertaintyPage> {
  return request<UncertaintyPage>({
    path: `/ai-reviews/reports/${reportId}/uncertainties`,
    query,
  });
}
