import { request } from "@/api/client";
import type { Query } from "@/api/client";
import { collectAllPages } from "@/api/paginate";
import type { Collected } from "@/api/paginate";
import type { components } from "@/api/types/openapi";
import type { StatusTone } from "@/components/StatusTag";

export type ReportStatus = components["schemas"]["ReportStatus"];
export type VersionKind = components["schemas"]["VersionKind"];
export type ReportOut = components["schemas"]["ReportOut"];
export type ReportDetailOut = components["schemas"]["ReportDetailOut"];
export type DraftOut = components["schemas"]["DraftOut"];
export type ReportVersionOut = components["schemas"]["ReportVersionOut"];
export type ReportVersionDetailOut = components["schemas"]["ReportVersionDetailOut"];
export type ReportPage = components["schemas"]["PageData_ReportVersionOut_"];
export type ReportAnomalyKind = components["schemas"]["ReportAnomalyKind"];
export type AnomalyStatus = components["schemas"]["AnomalyStatus"];
export type ReportAnomalyOut = components["schemas"]["ReportAnomalyOut"];
export type RosterGapOut = components["schemas"]["RosterGapOut"];
export type ImportOut = components["schemas"]["ImportOut"];
export type ImportBatchOut = components["schemas"]["ImportBatchOut"];
export type ImportItemOut = components["schemas"]["ImportItemOut"];
export type ImportItemRequest = components["schemas"]["ImportItemRequest"];
export type ImportRequest = components["schemas"]["ImportRequest"];
export type ResolveAnomalyRequest = components["schemas"]["ResolveAnomalyRequest"];
export type ReturnRequest = components["schemas"]["ReturnRequest"];
export type AnomalyPage = components["schemas"]["PageData_ReportAnomalyOut_"];
export type RosterGapPage = components["schemas"]["PageData_RosterGapOut_"];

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
 * 开一份报告（学生点"继续撰写"而报告还不存在时）。
 * 一人一实验一份：重复调用返回已有的那一份且仍是 201，所以刷新页面不是一次报错，
 * 这里也不需要幂等键——键代表的"这次动作"在语义上就是"打开报告"，重放正是我们要的。
 */
export function createReport(experimentId: number, title?: string): Promise<ReportOut> {
  return request<ReportOut>({
    method: "POST",
    path: "/reports",
    body: { experiment_id: experimentId, title: title ?? null },
  });
}

/**
 * 自动保存草稿（第 13.3 节两道闸）：窗口内二次保存会被后端 429 限流（request 层已读 Retry-After），
 * 合并窗口内的连续保存原地更新同一 DRAFT 版本，data.coalesced 告诉编辑器这版是新行还是原地更新。
 * idempotencyKey 代表"这次保存"，同键重放不额外切版本。
 */
export function saveReportDraft(
  reportId: number,
  content: ReportContent,
  options: { idempotencyKey?: string; signal?: AbortSignal; keepalive?: boolean } = {},
): Promise<DraftOut> {
  return request<DraftOut>({
    method: "PATCH",
    path: `/reports/${reportId}/draft`,
    body: { content },
    idempotencyKey: options.idempotencyKey,
    signal: options.signal,
    keepalive: options.keepalive,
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

/*
 * —— #32 异步进度接入：解析侧读与重试 ——
 * 解析没有 SSE（后端只有评阅任务的 /jobs/{id}/events），进度看详情状态与异常，
 * 轮询节奏由 useReportParseProgress 决定；reparse 是解析异常的唯一恢复入口。
 */

export type ReportEventOut = components["schemas"]["ReportEventOut"];
export type ReportListPage = components["schemas"]["PageData_ReportOut_"];
export type ReportEventPage = components["schemas"]["PageData_ReportEventOut_"];

/** 学生看自己的、教师看下发班级、管理员看全部（后端 list_visible 权威）。 */
export function listReports(query: Query = {}, signal?: AbortSignal): Promise<ReportListPage> {
  return request<ReportListPage>({ path: "/reports", query, signal });
}

/**
 * 逐页收集报告：任务列表把报告 join 到实验上，只取第 1 页会让后面的报告读成"尚未创建"。
 * query 里的 page/page_size 由 walker 决定，调用方给的过滤条件（如 status）保持不变。
 */
export function listAllReports(
  query: Query = {},
  options: { signal?: AbortSignal; pageSize?: number } = {},
): Promise<Collected<ReportOut>> {
  return collectAllPages<ReportOut>(
    async (page, pageSize, signal) => {
      const result = await listReports({ ...query, page, page_size: pageSize }, signal);
      return { items: result.items, total: result.total };
    },
    options,
  );
}

/** 重新解析（教师/管理员）：202 只代表重新排进队列，进度仍看详情。 */
export function reparseReport(reportId: number, signal?: AbortSignal): Promise<ReportOut> {
  return request<ReportOut>({ method: "POST", path: `/reports/${reportId}/reparse`, signal });
}

/** 流转轨迹：actor_user_id 为空的行是 Worker 推进的（解析落库等）。 */
export function fetchReportEvents(
  reportId: number,
  query: Query = {},
  signal?: AbortSignal,
): Promise<ReportEventPage> {
  return request<ReportEventPage>({ path: `/reports/${reportId}/events`, query, signal });
}

/** 学生侧显示口径（交接 §3.2）：文字主、颜色辅。 */
export const REPORT_STATUS_LABEL: Record<ReportStatus, string> = {
  DRAFT: "待完成 · 继续撰写",
  SUBMITTED: "已提交 · 解析中",
  PARSING: "已提交 · 解析中",
  AWAITING_REVIEW: "已提交 · 待评阅",
  CONFIRMED: "已评阅 · 待发布",
  PUBLISHED: "已评阅 · 成绩已发布",
  RETURNED: "待修改",
  WITHDRAWN: "已撤回",
};

export const REPORT_STATUS_TONE: Record<ReportStatus, StatusTone> = {
  DRAFT: "neutral",
  SUBMITTED: "processing",
  PARSING: "processing",
  AWAITING_REVIEW: "neutral",
  CONFIRMED: "neutral",
  PUBLISHED: "success",
  RETURNED: "warning",
  WITHDRAWN: "neutral",
};

const PARSE_ACTIVE: ReadonlySet<ReportStatus> = new Set(["SUBMITTED", "PARSING"]);
export function isParseActive(status: ReportStatus): boolean {
  return PARSE_ACTIVE.has(status);
}

/** 与后端 service.reparse 的状态守卫同集合，按钮前置判定避免注定 409 的请求。 */
const REPARSABLE: ReadonlySet<ReportStatus> = new Set(["SUBMITTED", "AWAITING_REVIEW"]);
export function canReparseReport(status: ReportStatus): boolean {
  return REPARSABLE.has(status);
}

/*
 * —— #28 教师提交管理台：导入、未提交名单、异常待办、退回/确认 ——
 * 请求体只带契约字段，理由与备注留档；导入的部分失败是 200 + failed_items，不是异常。
 */

/** 批量导入：同键重放返回第一次的逐条结果，键代表"这次导入"而不是某一批文件。 */
export function importReports(
  experimentId: number,
  items: ImportItemRequest[],
  options: { idempotencyKey?: string; signal?: AbortSignal } = {},
): Promise<ImportOut> {
  return request<ImportOut>({
    method: "POST",
    path: "/reports/import",
    body: { experiment_id: experimentId, items } satisfies ImportRequest,
    idempotencyKey: options.idempotencyKey,
    signal: options.signal,
  });
}

/** 批次历史：逐条结果含失败原因，导入后刷新可核对哪些学号没进。 */
export function fetchImportBatch(batchId: number, signal?: AbortSignal): Promise<ImportBatchOut> {
  return request<ImportBatchOut>({ path: `/reports/import/batches/${batchId}`, signal });
}

/** 异常待办：status 省略即含已处理历史，传 OPEN 只看未处理。 */
export function listReportAnomalies(query: Query = {}, signal?: AbortSignal): Promise<AnomalyPage> {
  return request<AnomalyPage>({ path: "/reports/anomalies", query, signal });
}

/** 处理异常：note 留档，异常本身不删除。 */
export function resolveReportAnomaly(
  anomalyId: number,
  note?: string | null,
  signal?: AbortSignal,
): Promise<ReportAnomalyOut> {
  return request<ReportAnomalyOut>({
    method: "POST",
    path: `/reports/anomalies/${anomalyId}/resolve`,
    body: { note: note ?? null } satisfies ResolveAnomalyRequest,
    signal,
  });
}

/** 未提交名单：按实验任务现算，不复制成第二份账；先查名单再决定要不要催。 */
export function listRosterGaps(
  experimentId: number,
  query: Query = {},
  signal?: AbortSignal,
): Promise<RosterGapPage> {
  return request<RosterGapPage>({
    path: "/reports/roster-gaps",
    query: { ...query, experiment_id: experimentId },
    signal,
  });
}

export function listAllRosterGaps(
  experimentId: number,
  options: { signal?: AbortSignal; pageSize?: number } = {},
): Promise<Collected<RosterGapOut>> {
  return collectAllPages(
    async (page, pageSize, signal) => {
      const result = await listRosterGaps(experimentId, { page, page_size: pageSize }, signal);
      return { items: result.items, total: result.total };
    },
    options,
  );
}

export function listAllReportAnomalies(
  query: Query = {},
  options: { signal?: AbortSignal; pageSize?: number } = {},
): Promise<Collected<ReportAnomalyOut>> {
  return collectAllPages(
    async (page, pageSize, signal) => {
      const result = await listReportAnomalies({ ...query, page, page_size: pageSize }, signal);
      return { items: result.items, total: result.total };
    },
    options,
  );
}

/** 退回修改：学生收到后可继续编辑并重交，历史版本保留。 */
export function returnReport(
  reportId: number,
  note?: string | null,
  signal?: AbortSignal,
): Promise<ReportOut> {
  return request<ReportOut>({
    method: "POST",
    path: `/reports/${reportId}/return`,
    body: { note: note ?? null } satisfies ReturnRequest,
    signal,
  });
}

/** 确认结论：CONFIRMED 只代表评阅完成，发布成绩仍走 #17。 */
export function confirmReport(reportId: number, signal?: AbortSignal): Promise<ReportOut> {
  return request<ReportOut>({ method: "POST", path: `/reports/${reportId}/confirm`, signal });
}
