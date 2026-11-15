import { request } from "@/api/client";
import type { components } from "@/api/types/openapi";

/**
 * 任务理解与模板草案（#13 后端，#26 前端消费）。
 * 草案是 AI 产出、教师审核的工作对象：DRAFT 可编辑可确认，CONFIRMED 后锁定（409 EXPERIMENT_DRAFT_LOCKED），
 * 确认同时固化关联的报告模板；下发闸门在 experiments.publish 侧校验模板已确认。
 */
export type TaskDraftRead = components["schemas"]["TaskDraftRead"];
export type TaskDraftFieldRead = components["schemas"]["TaskDraftFieldRead"];
export type TaskDraftStatus = components["schemas"]["TaskDraftStatus"];
export type TaskFieldKind = components["schemas"]["TaskFieldKind"];
export type TaskFieldStatus = components["schemas"]["TaskFieldStatus"];
export type FieldEvidenceRead = components["schemas"]["FieldEvidenceRead"];
export type GenerateDraftRequest = components["schemas"]["GenerateDraftRequest"];
export type UpdateTaskDraftRequest = components["schemas"]["UpdateTaskDraftRequest"];
export type TeacherFieldUpdateInput = components["schemas"]["TeacherFieldUpdateInput"];
export type TemplateDraftPayload = components["schemas"]["TemplateDraftPayload"];
export type ConfirmTaskDraftRequest = components["schemas"]["ConfirmTaskDraftRequest"];
export type UnderstandingJobRead = components["schemas"]["UnderstandingJobRead"];
export type UnderstandingJobStatus = components["schemas"]["UnderstandingJobStatus"];
export type UnderstandingJobStage = components["schemas"]["UnderstandingJobStage"];

export interface DraftQueryOptions {
  /** 缺省取该实验最新版本草案；仅在回看历史版本时才显式传。 */
  draftId?: number;
  signal?: AbortSignal;
}

function draftQuery(options: DraftQueryOptions): Record<string, number | undefined> {
  return { draft_id: options.draftId };
}

export function getTaskDraft(
  experimentId: number,
  options: DraftQueryOptions = {},
): Promise<TaskDraftRead> {
  return request<TaskDraftRead>({
    path: `/experiments/${experimentId}/template-drafts`,
    query: draftQuery(options),
    signal: options.signal,
  });
}

/**
 * 触发 AI 任务理解作业（202 受理，之后轮询 getTaskDraftJob）。
 * 材料解析产物 ParsedMaterialDocument[] 由 #11 提供，平台当前无解析入口——按钮入口在 UI 侧禁用，
 * 本函数只保证契约完整（issue #26 决策：不造假能力）。
 */
export function createTaskDraftJob(
  experimentId: number,
  body: GenerateDraftRequest,
  options: { idempotencyKey?: string; signal?: AbortSignal } = {},
): Promise<UnderstandingJobRead> {
  return request<UnderstandingJobRead>({
    path: `/experiments/${experimentId}/template-drafts`,
    method: "POST",
    body,
    idempotencyKey: options.idempotencyKey,
    signal: options.signal,
  });
}

export function updateTaskDraft(
  experimentId: number,
  body: UpdateTaskDraftRequest,
  options: DraftQueryOptions = {},
): Promise<TaskDraftRead> {
  return request<TaskDraftRead>({
    path: `/experiments/${experimentId}/template-drafts`,
    method: "PUT",
    body,
    query: draftQuery(options),
    signal: options.signal,
  });
}

/** 确认草案并固化模板。有 MISSING/UNCERTAIN 字段且未显式允许时 409 EXPERIMENT_DRAFT_UNCERTAIN。 */
export function confirmTaskDraft(
  experimentId: number,
  options: DraftQueryOptions & { allowUnresolved?: boolean } = {},
): Promise<TaskDraftRead> {
  const body: ConfirmTaskDraftRequest = {
    allow_unresolved_uncertainties: options.allowUnresolved ?? false,
  };
  return request<TaskDraftRead>({
    path: `/experiments/${experimentId}/template-drafts/confirm`,
    method: "POST",
    body,
    query: draftQuery(options),
    signal: options.signal,
  });
}

export function getTaskDraftJob(
  experimentId: number,
  jobId: number,
  signal?: AbortSignal,
): Promise<UnderstandingJobRead> {
  return request<UnderstandingJobRead>({
    path: `/experiments/${experimentId}/template-drafts/jobs/${jobId}`,
    signal,
  });
}
