import { request } from "@/api/client";
import type { components } from "@/api/types/openapi";

export type StudentGradeRead = components["schemas"]["StudentGradeRead"];
export type ExportRead = components["schemas"]["ExportRead"];
export type CreateExportRequest = components["schemas"]["CreateExportRequest"];

export function getStudentGrade(experimentId: number, signal?: AbortSignal): Promise<StudentGradeRead> {
  return request<StudentGradeRead>({
    path: `/grades/experiments/${experimentId}/student`,
    signal,
  });
}

export function createGradeExport(body: CreateExportRequest): Promise<ExportRead> {
  return request<ExportRead>({ method: "POST", path: "/grades/exports", body });
}

export function getGradeExport(exportId: number, signal?: AbortSignal): Promise<ExportRead> {
  return request<ExportRead>({ path: `/grades/exports/${exportId}`, signal });
}
