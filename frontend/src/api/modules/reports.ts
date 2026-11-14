import { request } from "@/api/client";
import type { Query } from "@/api/client";
import type { components } from "@/api/types/openapi";

export type ReportStatus = components["schemas"]["ReportStatus"];
export type VersionKind = components["schemas"]["VersionKind"];
export type ReportOut = components["schemas"]["ReportOut"];
export type ReportDetailOut = components["schemas"]["ReportDetailOut"];
export type DraftOut = components["schemas"]["DraftOut"];
export type ReportVersionOut = components["schemas"]["ReportVersionOut"];
export type ReportVersionDetailOut = components["schemas"]["ReportVersionDetailOut"];
export type ReportPage = components["schemas"]["PageData_ReportVersionOut_"];

/** 编辑器正文的线格式：结构随生效模板变化，最外层必须是 JSON 对象（api-conventions 第 13.3 节）。 */
export type ReportContent = { [key: string]: unknown };

/**
 * #22 编辑器核心的读侧：详情带正文与未处理异常，列表不带（第 13.2 节）。
 * 刚保存/刚提交后据此重取，而不是假设写响应里还有正文。
 */
export function fetchReportDetail(reportId: number, signal?: AbortSignal): Promise<ReportDetailOut> {
  return request<ReportDetailOut>({ path: `/reports/${reportId}`, signal });
}

/**
 * 自动保存草稿（第 13.3 节两道闸）：窗口内二次保存会被后端 429 限流（request 层已读 Retry-After），
 * 合并窗口内的连续保存原地更新同一 DRAFT 版本，data.coalesced 告诉编辑器这版是新行还是原地更新。
 * idempotencyKey 代表"这次保存"，同键重放不额外切版本。
 */
export function saveReportDraft(
  reportId: number,
  content: ReportContent,
  options: { idempotencyKey?: string; signal?: AbortSignal } = {},
): Promise<DraftOut> {
  return request<DraftOut>({
    method: "PATCH",
    path: `/reports/${reportId}/draft`,
    body: { content },
    idempotencyKey: options.idempotencyKey,
    signal: options.signal,
  });
}

/** 提交：钉一个 SUBMISSION 快照并投递解析，返回带正文的详情（200，非 ReportOut）。副作用动作，须带幂等键。 */
export function submitReport(
  reportId: number,
  idempotencyKey: string,
  signal?: AbortSignal,
): Promise<ReportDetailOut> {
  return request<ReportDetailOut>({
    method: "POST",
    path: `/reports/${reportId}/submit`,
    idempotencyKey,
    signal,
  });
}

/** 撤回（学生）：已进管线的要先由教师退回，故仅在 canWithdraw 的状态下合法，否则后端 409。 */
export function withdrawReport(reportId: number, signal?: AbortSignal): Promise<ReportOut> {
  return request<ReportOut>({ method: "POST", path: `/reports/${reportId}/withdraw`, signal });
}

/** 回到某一版：复制成正文相同的新版，历史不删（第 13.2 节）。 */
export function rollbackReport(
  reportId: number,
  toVersion: number,
  signal?: AbortSignal,
): Promise<ReportOut> {
  return request<ReportOut>({
    method: "POST",
    path: `/reports/${reportId}/rollback`,
    body: { to_version: toVersion },
    signal,
  });
}

/** 版本历史：一行只有元信息，正文要另开 fetchReportVersion 取（第 13.2 节）。 */
export function listReportVersions(
  reportId: number,
  query: Query = {},
  signal?: AbortSignal,
): Promise<ReportPage> {
  return request<ReportPage>({ path: `/reports/${reportId}/versions`, query, signal });
}

/** 单版详情：带正文，用于版本预览与回滚前比对。 */
export function fetchReportVersion(
  reportId: number,
  version: number,
  signal?: AbortSignal,
): Promise<ReportVersionDetailOut> {
  return request<ReportVersionDetailOut>({ path: `/reports/${reportId}/versions/${version}`, signal });
}

/*
 * —— 学生侧状态机接线（api-conventions 第 13.1 节 TRANSITIONS 的 STUDENT 子集）——
 * 后端是权威（非法边一律 409 REPORT_STATE_INVALID）；这里只做前置判定，让编辑器
 * 在进入只读态时禁用工具栏、避免把注定 409 的动作发给网络。教师/管理员边（confirm/return/reparse）不归 #22。
 */

/** 可继续编辑（草稿保存、回滚）：草稿、教师退回、学生撤回后都要能"再改"。 */
const EDITABLE: ReadonlySet<ReportStatus> = new Set(["DRAFT", "RETURNED", "WITHDRAWN"]);
/** 可提交：与可编辑同集合（WITHDRAWN → SUBMITTED 是合法边）。 */
const SUBMITTABLE: ReadonlySet<ReportStatus> = new Set(["DRAFT", "RETURNED", "WITHDRAWN"]);
/** 可撤回：DRAFT/RETURNED；SUBMITTED 已进管线须先由教师退回，WITHDRAWN 无需再撤。 */
const WITHDRAWABLE: ReadonlySet<ReportStatus> = new Set(["DRAFT", "RETURNED"]);

export function canEditReport(status: ReportStatus): boolean {
  return EDITABLE.has(status);
}
export function canSubmitReport(status: ReportStatus): boolean {
  return SUBMITTABLE.has(status);
}
export function canWithdrawReport(status: ReportStatus): boolean {
  return WITHDRAWABLE.has(status);
}
