import { request } from "@/api/client";
import type { PageData } from "@/api/types/draft";
import type { components } from "@/api/types/openapi";

/**
 * 评分量规与版本管理（#27）客户端。契约在 ai_review 模块下（`/ai-reviews/rubrics*`），
 * 但产品语义属于教师量规台，故独立成模块而不是塞进 aiReviews。
 *
 * 版本状态机的两条硬口径（`rubric_service.py`）：
 * - 编辑草案 = **新建更高版本号的 DRAFT**，契约里没有原地改版端点；
 * - 确认仅接受 DRAFT（否则 409 AI_RUBRIC_VERSION_IMMUTABLE），旧 ACTIVE 自动转 SUPERSEDED。
 */

export type RubricRead = components["schemas"]["RubricRead"];
export type RubricStatus = components["schemas"]["RubricStatus"];
export type RubricVersionRead = components["schemas"]["RubricVersionRead"];
export type RubricVersionDetailRead = components["schemas"]["RubricVersionDetailRead"];
export type RubricVersionStatus = components["schemas"]["RubricVersionStatus"];
export type RubricVersionInput = components["schemas"]["RubricVersionInput"];
export type RubricDimensionInput = components["schemas"]["RubricDimensionInput"];
export type RubricDimensionRead = components["schemas"]["RubricDimensionRead"];
export type RubricCheckItemInput = components["schemas"]["RubricCheckItemInput"];
export type RubricCheckItemRead = components["schemas"]["RubricCheckItemRead"];
export type CheckItemSeverity = components["schemas"]["CheckItemSeverity"];
export type CreateRubricRequest = components["schemas"]["CreateRubricRequest"];
export type UpdateRubricRequest = components["schemas"]["UpdateRubricRequest"];

export interface RubricFilter {
  experimentId?: number | null;
  courseId?: number | null;
  status?: RubricStatus | null;
  page?: number;
  pageSize?: number;
}

export function listRubrics(filter: RubricFilter = {}, signal?: AbortSignal): Promise<PageData<RubricRead>> {
  return request<PageData<RubricRead>>({
    path: "/ai-reviews/rubrics",
    query: {
      experiment_id: filter.experimentId ?? undefined,
      course_id: filter.courseId ?? undefined,
      status: filter.status ?? undefined,
      page: filter.page ?? 1,
      page_size: filter.pageSize ?? 20,
    },
    signal,
  });
}

export function createRubric(body: CreateRubricRequest): Promise<RubricRead> {
  return request<RubricRead>({ method: "POST", path: "/ai-reviews/rubrics", body });
}

export function getRubric(rubricId: number, signal?: AbortSignal): Promise<RubricRead> {
  return request<RubricRead>({ path: `/ai-reviews/rubrics/${rubricId}`, signal });
}

export function updateRubric(rubricId: number, body: UpdateRubricRequest): Promise<RubricRead> {
  return request<RubricRead>({ method: "PUT", path: `/ai-reviews/rubrics/${rubricId}`, body });
}

/** 契约语义是归档（204、状态转 ARCHIVED）而非物删：历史评分结果外键指向维度行。 */
export function archiveRubric(rubricId: number): Promise<null> {
  return request<null>({ method: "DELETE", path: `/ai-reviews/rubrics/${rubricId}` });
}

export function listRubricVersions(rubricId: number, signal?: AbortSignal): Promise<RubricVersionRead[]> {
  return request<RubricVersionRead[]>({ path: `/ai-reviews/rubrics/${rubricId}/versions`, signal });
}

export function getRubricVersion(
  rubricId: number,
  version: number,
  signal?: AbortSignal,
): Promise<RubricVersionDetailRead> {
  return request<RubricVersionDetailRead>({
    path: `/ai-reviews/rubrics/${rubricId}/versions/${version}`,
    signal,
  });
}

/** dimensions 省略时后端复制最近一版（首版则落默认五维）。 */
export function createRubricVersion(
  rubricId: number,
  body: RubricVersionInput,
): Promise<RubricVersionDetailRead> {
  return request<RubricVersionDetailRead>({
    method: "POST",
    path: `/ai-reviews/rubrics/${rubricId}/versions`,
    body,
  });
}

export function confirmRubricVersion(rubricId: number, version: number): Promise<RubricVersionRead> {
  return request<RubricVersionRead>({
    method: "POST",
    path: `/ai-reviews/rubrics/${rubricId}/versions/${version}/confirm`,
  });
}
