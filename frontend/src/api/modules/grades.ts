import { request } from "@/api/client";
import type { components } from "@/api/types/openapi";

export type StudentGradeRead = components["schemas"]["StudentGradeRead"];

export function getStudentGrade(experimentId: number, signal?: AbortSignal): Promise<StudentGradeRead> {
  return request<StudentGradeRead>({ method: "GET", path: `/grades/student/${experimentId}`, signal });
}
