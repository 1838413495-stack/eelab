import { request } from "@/api/client";
import type { ExperimentSummary, PageData } from "@/api/types/draft";

export function listExperiments(
  courseId?: number,
  page = 1,
  pageSize = 20,
): Promise<PageData<ExperimentSummary>> {
  return request<PageData<ExperimentSummary>>({
    path: "/experiments",
    query: { course_id: courseId, page, page_size: pageSize },
  });
}
