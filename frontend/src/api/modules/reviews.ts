import { request } from "@/api/client";
import type { components } from "@/api/types/openapi";

export type QueueItemRead = components["schemas"]["QueueItemRead"];
export type ReviewDetailRead = components["schemas"]["ReviewDetailRead"];
export type ReviewSessionRead = components["schemas"]["ReviewSessionRead"];
export type ReviewGateRead = components["schemas"]["ReviewGateRead"];
export type ReviewMode = components["schemas"]["ReviewMode"];
export type StartReviewRequest = components["schemas"]["StartReviewRequest"];
export type UpdateDimensionScoresRequest = components["schemas"]["UpdateDimensionScoresRequest"];
export type DimensionScoreUpdate = components["schemas"]["DimensionScoreUpdate"];
export type CommentCreateRequest = components["schemas"]["CommentCreateRequest"];
export type CommentRead = components["schemas"]["CommentRead"];
export type CommentVisibility = components["schemas"]["CommentVisibility"];
export type ConfirmReviewRequest = components["schemas"]["ConfirmReviewRequest"];
export type ResolveUncertaintyRequest = components["schemas"]["ResolveUncertaintyRequest"];
export type TeacherDimensionScoreRead = components["schemas"]["TeacherDimensionScoreRead"];
export type ReportReviewSnapshotRead = components["schemas"]["ReportReviewSnapshotRead"];
export type CreatePublicationRequest = components["schemas"]["CreatePublicationRequest"];
export type PublicationRead = components["schemas"]["PublicationRead"];
export type PublicationDetailRead = components["schemas"]["PublicationDetailRead"];
export type PublicationItemRead = components["schemas"]["PublicationItemRead"];

interface PageData<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}

/**
 * 复核队列（issue #29）。experiment_id 必填——契约里没有"全校待办"视图；
 * 未接 AI 评阅的报告不进队列（那是 #28 提交管理台的名单），FOCUS 只留高/中疑点与 NHR 行。
 */
export function listReviewQueue(
  experimentId: number,
  mode: ReviewMode = "FULL",
  page = 1,
  pageSize = 20,
): Promise<PageData<QueueItemRead>> {
  return request<PageData<QueueItemRead>>({
    path: "/reviews/queue",
    query: { experiment_id: experimentId, mode, page, page_size: pageSize },
  });
}

/** 批阅详情三栏数据：报告快照 + 会话 + AI 结果 + 教师分 + 批语 + 闸门，一次拿全。 */
export function getReviewDetail(reportId: number): Promise<ReviewDetailRead> {
  return request<ReviewDetailRead>({ path: `/reviews/reports/${reportId}` });
}

/** 开始复核，按教师幂等：已有 IN_PROGRESS 会话直接返回既有会话。 */
export function startReview(reportId: number, body: StartReviewRequest): Promise<ReviewSessionRead> {
  return request<ReviewSessionRead>({
    method: "POST",
    path: `/reviews/reports/${reportId}/start`,
    body,
  });
}

/**
 * 全量提交维度分（PUT 语义）：漏维度 400 missing_dimension_ids；
 * 偏离 AI 建议或 AI 为 null 时必须带 reason，否则 400 SCORE_REASON_REQUIRED。
 */
export function updateDimensionScores(
  reportId: number,
  body: UpdateDimensionScoresRequest,
): Promise<ReviewSessionRead> {
  return request<ReviewSessionRead>({
    method: "PUT",
    path: `/reviews/reports/${reportId}/dimension-scores`,
    body,
  });
}

/** 批语：dimension_id 必须属于钉住的量规版本；visibility 默认 STUDENT（学生可见）。 */
export function addComment(reportId: number, body: CommentCreateRequest): Promise<CommentRead> {
  return request<CommentRead>({
    method: "POST",
    path: `/reviews/reports/${reportId}/comments`,
    body,
  });
}

/** 确认闸门：409 NOT_CONFIRMABLE details{reasons, missing_dimension_ids, unresolved_high_count}。 */
export function confirmReview(
  reportId: number,
  body: ConfirmReviewRequest,
): Promise<ReviewSessionRead> {
  return request<ReviewSessionRead>({
    method: "POST",
    path: `/reviews/reports/${reportId}/confirm`,
    body,
  });
}

/** 疑点处置：status 只收 ACCEPTED/OVERRIDDEN；已处置 409 UNCERTAINTY_ALREADY_RESOLVED。 */
export function resolveUncertainty(
  reportId: number,
  uncertaintyId: number,
  body: ResolveUncertaintyRequest,
): Promise<unknown> {
  return request<unknown>({
    method: "POST",
    path: `/reviews/reports/${reportId}/uncertainties/${uncertaintyId}/resolve`,
    body,
  });
}

/** 建发布草稿批次（Idempotency-Key 同键重放拿回同一批次）。 */
export function createBatch(
  body: CreatePublicationRequest,
  idempotencyKey?: string,
): Promise<PublicationDetailRead> {
  return request<PublicationDetailRead>({
    method: "POST",
    path: "/reviews/batches",
    body,
    idempotencyKey,
  });
}

export function getBatch(batchId: number): Promise<PublicationDetailRead> {
  return request<PublicationDetailRead>({ path: `/reviews/batches/${batchId}` });
}

/** 发布批次：无请求体；批次内报告随发布进入 PUBLISHED。 */
export function publishBatch(batchId: number): Promise<PublicationRead> {
  return request<PublicationRead>({ method: "POST", path: `/reviews/batches/${batchId}/publish` });
}

/** 撤回发布：带 note 说明；已发布成绩对学生即时不可见。 */
export function revokeBatch(batchId: number, note?: string): Promise<PublicationRead> {
  return request<PublicationRead>({
    method: "POST",
    path: `/reviews/batches/${batchId}/revoke`,
    body: { note: note ?? null },
  });
}
