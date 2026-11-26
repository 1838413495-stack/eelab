import { request } from "@/api/client";
import type { Query } from "@/api/client";
import { collectAllPages } from "@/api/paginate";
import type { Collected } from "@/api/paginate";
import type { ExperimentSummary, PageData } from "@/api/types/draft";
import type { components } from "@/api/types/openapi";
import type { StatusTone } from "@/components/StatusTag";

export type ExperimentOut = components["schemas"]["ExperimentOut"];
export type ExperimentStatus = components["schemas"]["ExperimentStatus"];
export type CreateExperimentRequest = components["schemas"]["CreateExperimentRequest"];
export type UpdateExperimentRequest = components["schemas"]["UpdateExperimentRequest"];
export type PublishExperimentRequest = components["schemas"]["PublishExperimentRequest"];
export type CreateMaterialRequest = components["schemas"]["CreateMaterialRequest"];
export type ReportTemplateRead = components["schemas"]["ReportTemplateRead"];
export type UpdateTemplateRequest = components["schemas"]["UpdateTemplateRequest"];
export type TemplateSectionRead = components["schemas"]["TemplateSectionRead"];
export type SectionAnswerType = components["schemas"]["SectionAnswerType"];
export type MaterialOut = components["schemas"]["MaterialOut"];
export type MaterialPage = components["schemas"]["PageData_MaterialOut_"];

export const EXPERIMENT_STATUS_LABEL: Record<ExperimentSummary["status"], string> = {
  DRAFT: "未下发",
  PUBLISHED: "已下发 · 进行中",
};

export const EXPERIMENT_STATUS_TONE: Record<ExperimentSummary["status"], StatusTone> = {
  DRAFT: "neutral",
  PUBLISHED: "processing",
};

/** 章节作答类型 → 中文名（能力清单 = 模板 answer_type 七值，见设计 #35）。 */
export const SECTION_ANSWER_TYPE_LABEL: Record<SectionAnswerType, string> = {
  TEXT: "文本",
  FORMULA: "公式",
  DATA_TABLE: "数据表格",
  CIRCUIT_IMAGE: "电路图",
  WAVEFORM_IMAGE: "波形图",
  CODE: "代码",
  ATTACHMENT: "附件",
};

/** 类型枚举的显示顺序：模板章节的作答类型选择器与契约测试共用，避免各处手写常量表。 */
export const SECTION_ANSWER_TYPES = Object.keys(
  SECTION_ANSWER_TYPE_LABEL,
) as SectionAnswerType[];

/** 素材类型（MaterialKind），后端以字符串下发，这里给显示口径。 */
export const MATERIAL_KIND_LABEL: Record<string, string> = {
  COURSEWARE: "课件",
  GUIDE: "指导书",
  REFERENCE: "参考资料",
  DATASET: "数据集",
};

/**
 * 真实 `/experiments` 列表项是 `ExperimentOut`（主键字段 `id`），前端全线按 `experiment_id` 消费。
 * 在这一处边界归一化，避免每个列表页各写一遍字段改名；详情端点本就返回 `id`，不在此列。
 * mock 仍产出 `experiment_id`，故读取时两者都接受。
 */
function toExperimentSummary(out: ExperimentOut & { experiment_id?: number }): ExperimentSummary {
  return {
    experiment_id: out.id ?? out.experiment_id as number,
    course_id: out.course_id,
    class_ids: out.class_ids,
    title: out.title,
    status: out.status as ExperimentSummary["status"],
    due_at: out.due_at,
  };
}

export async function listExperiments(
  courseId?: number,
  page = 1,
  pageSize = 20,
  signal?: AbortSignal,
  status?: ExperimentStatus,
): Promise<PageData<ExperimentSummary>> {
  const data = await request<PageData<ExperimentOut>>({
    path: "/experiments",
    query: { course_id: courseId, page, page_size: pageSize, status },
    signal,
  });
  return { ...data, items: data.items.map(toExperimentSummary) };
}

/**
 * 逐页收集全部可见实验。学生任务列表必须是全量：只取第 1 页会让第二页之后的任务
 * 凭空消失，已建在后面的报告也被 join 成"报告尚未创建"（#21 复核）。
 * truncated 由调用方显示，静默少列比多列一页更糟。
 */
export function listAllExperiments(
  courseId?: number,
  options: { signal?: AbortSignal; pageSize?: number } = {},
): Promise<Collected<ExperimentSummary>> {
  return collectAllPages(
    (page, pageSize, signal) => listExperiments(courseId, page, pageSize, signal),
    options,
  );
}

/** 实验详情：要求查看页的头（描述、截止、满分、生效模板指针）。 */
export function fetchExperimentDetail(
  experimentId: number,
  signal?: AbortSignal,
): Promise<ExperimentOut> {
  return request<ExperimentOut>({ path: `/experiments/${experimentId}`, signal });
}

/** 生效模板：章节 required / answer_type / guidance 决定"要求"与提交门槛。 */
export function fetchExperimentTemplate(
  experimentId: number,
  signal?: AbortSignal,
): Promise<ReportTemplateRead> {
  return request<ReportTemplateRead>({ path: `/experiments/${experimentId}/template`, signal });
}

/** 实验素材（课件/指导书/数据集等），要求查看页列出但不下载（下载归文件服务）。 */
export function listExperimentMaterials(
  experimentId: number,
  query: Query = {},
  signal?: AbortSignal,
): Promise<MaterialPage> {
  return request<MaterialPage>({
    path: `/experiments/${experimentId}/materials`,
    query: { page: 1, page_size: 20, ...query },
    signal,
  });
}

// ------------------------------------------------------------------ 教师写侧（#26）

export function createExperiment(
  body: CreateExperimentRequest,
  signal?: AbortSignal,
): Promise<ExperimentOut> {
  return request<ExperimentOut>({ path: "/experiments", method: "POST", body, signal });
}

export function updateExperiment(
  experimentId: number,
  body: UpdateExperimentRequest,
  signal?: AbortSignal,
): Promise<ExperimentOut> {
  return request<ExperimentOut>({
    path: `/experiments/${experimentId}`,
    method: "PATCH",
    body,
    signal,
  });
}

export function deleteExperiment(experimentId: number, signal?: AbortSignal): Promise<void> {
  return request<void>({ path: `/experiments/${experimentId}`, method: "DELETE", signal });
}

/** 下发到教学班。后端闸门：无已确认模板 → 409 EXPERIMENT_TEMPLATE_UNCONFIRMED（#26 下发前置）。 */
export function publishExperiment(
  experimentId: number,
  body: PublishExperimentRequest,
  options: { idempotencyKey?: string; signal?: AbortSignal } = {},
): Promise<ExperimentOut> {
  return request<ExperimentOut>({
    path: `/experiments/${experimentId}/publish`,
    method: "POST",
    body,
    idempotencyKey: options.idempotencyKey,
    signal: options.signal,
  });
}

export function addExperimentMaterial(
  experimentId: number,
  body: CreateMaterialRequest,
  signal?: AbortSignal,
): Promise<MaterialOut> {
  return request<MaterialOut>({
    path: `/experiments/${experimentId}/materials`,
    method: "POST",
    body,
    signal,
  });
}

export function deleteExperimentMaterial(
  experimentId: number,
  materialId: number,
  signal?: AbortSignal,
): Promise<void> {
  return request<void>({
    path: `/experiments/${experimentId}/materials/${materialId}`,
    method: "DELETE",
    signal,
  });
}

/** 教师直接编辑模板（不经草案确认链路）；已确认模板再保存会固化为新版本，响应即当前可编辑模板。 */
export function updateExperimentTemplate(
  experimentId: number,
  body: UpdateTemplateRequest,
  signal?: AbortSignal,
): Promise<ReportTemplateRead> {
  return request<ReportTemplateRead>({
    path: `/experiments/${experimentId}/template`,
    method: "PUT",
    body,
    signal,
  });
}

export function confirmExperimentTemplate(
  experimentId: number,
  options: { templateId?: number; signal?: AbortSignal } = {},
): Promise<ReportTemplateRead> {
  return request<ReportTemplateRead>({
    path: `/experiments/${experimentId}/template/confirm`,
    method: "POST",
    query: { template_id: options.templateId },
    signal: options.signal,
  });
}
