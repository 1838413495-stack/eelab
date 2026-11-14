import { request } from "@/api/client";
import type { GradeSummary } from "@/api/types/draft";

/** 学生本人成绩与反馈（api-contract-draft 第 10 节，定稿归 #17）。 */
export function fetchMyGrades(): Promise<GradeSummary[]> {
  return request<GradeSummary[]>({ path: "/grades/me" });
}
