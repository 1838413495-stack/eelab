import { request } from "@/api/client";
import type { components } from "@/api/types/openapi";
import type { PageData } from "@/api/types/draft";

export type StudentGradeRead = components["schemas"]["StudentGradeRead"];
export type GradeSummaryRead = components["schemas"]["GradeSummaryRead"];
export type GradeDistributionRead = components["schemas"]["GradeDistributionRead"];
export type CommonIssuesRead = components["schemas"]["CommonIssuesRead"];
export type ExportRead = components["schemas"]["ExportRead"];
export type CreateExportRequest = components["schemas"]["CreateExportRequest"];

/** 班级成绩汇总（#30 口径）：coverage + totals + 维度表现；class_id 留空即全部可见班级。 */
export function getGradeSummary(
  experimentId: number,
  opts?: { classId?: number; signal?: AbortSignal },
): Promise<GradeSummaryRead> {
  return request<GradeSummaryRead>({
    path: `/grades/experiments/${experimentId}/summary`,
    query: { class_id: opts?.classId },
    signal: opts?.signal,
  });
}

/** 固定 10 档占比 + 四分位统计（#30 图表）。 */
export function getGradeDistribution(
  experimentId: number,
  opts?: { classId?: number; signal?: AbortSignal },
): Promise<GradeDistributionRead> {
  return request<GradeDistributionRead>({
    path: `/grades/experiments/${experimentId}/distribution`,
    query: { class_id: opts?.classId },
    signal: opts?.signal,
  });
}

/** 共性问题归纳（确定性统计）：弱项维度、AI 疑点热度、最近学生可见批语。 */
export function getCommonIssues(
  experimentId: number,
  opts?: { classId?: number; signal?: AbortSignal },
): Promise<CommonIssuesRead> {
  return request<CommonIssuesRead>({
    path: `/grades/experiments/${experimentId}/common-issues`,
    query: { class_id: opts?.classId },
    signal: opts?.signal,
  });
}

/**
 * 学生本人成绩列表：真端点 GET /grades/me（只含生效发布批次）。
 * 原 /grades/experiments/{id}/student 单查端点不存在（#25），前端按 experiment_id 过滤。
 */
export function listMyGrades(opts?: {
  pageSize?: number;
  signal?: AbortSignal;
}): Promise<PageData<StudentGradeRead>> {
  return request<PageData<StudentGradeRead>>({
    path: "/grades/me",
    query: { page: 1, page_size: opts?.pageSize ?? 100 },
    signal: opts?.signal,
  });
}

export function createGradeExport(body: CreateExportRequest): Promise<ExportRead> {
  return request<ExportRead>({ method: "POST", path: "/grades/exports", body });
}

export function getGradeExport(exportId: number, signal?: AbortSignal): Promise<ExportRead> {
  return request<ExportRead>({ path: `/grades/exports/${exportId}`, signal });
}
