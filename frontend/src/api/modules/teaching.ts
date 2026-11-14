import { request } from "@/api/client";
import type { CourseSummary, PageData } from "@/api/types/draft";

export function listCourses(page = 1, pageSize = 20): Promise<PageData<CourseSummary>> {
  return request<PageData<CourseSummary>>({
    path: "/teaching/courses",
    query: { page, page_size: pageSize },
  });
}
