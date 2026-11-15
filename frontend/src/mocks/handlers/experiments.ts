import { http } from "msw";
import { API_BASE_URL } from "@/api/config";
import type { ExperimentSummary, PageData } from "@/api/types/draft";
import type { components } from "@/api/types/openapi";
import type {
  ExperimentOut,
  MaterialOut,
  ReportTemplateRead,
  TemplateSectionRead,
} from "@/api/modules/experiments";
import { fail, noContent, ok } from "@/mocks/envelope";
import { identityFromToken } from "@/mocks/handlers/auth";

/**
 * 离线演示用的实验 mock（仅在 VITE_MOCK_MODULES 含 experiments 时启用）。
 * 读侧形状与 docs/api/openapi.json 快照的 out 模式对齐；#26 起补教师写侧端点，
 * 于是从静态常量改成可变 store：上传素材、编辑模板、草案确认、下发在同一份内存里连锁生效，
 * 演示动线（上传→审核→确认→下发）与真实后端的状态机一致。后端定稿响应替换后前端页面不改。
 */

type TemplateSource = components["schemas"]["TemplateSource"];
type TemplateStatus = components["schemas"]["TemplateStatus"];

const DAY = "T23:59:59.000Z";
const FIXED_NOW = "2026-11-16T02:00:00.000Z";

/** 模板的持久化形态：status/版本推进都发生在 store 里，读接口再映射成 ReportTemplateRead。 */
interface TemplateRecord {
  id: number;
  version: number;
  status: TemplateStatus;
  source: TemplateSource;
  name: string;
  instructions: string | null;
  sections: TemplateSectionRead[];
  confirmed_at: string | null;
  confirmed_by: number | null;
  task_understanding_job_id: number | null;
}

export interface ExperimentRecord {
  experiment: ExperimentOut;
  materials: MaterialOut[];
  /** 版本升序，最后一个是最新版本；「当前生效」= 其中 status=CONFIRMED 的最高版本。 */
  templates: TemplateRecord[];
}

interface Seed {
  experiment_id: number;
  course_id: number;
  title: string;
  status: "DRAFT" | "PUBLISHED";
  due_at: string | null;
}

const SEEDS: Seed[] = [
  { experiment_id: 5, course_id: 7, title: "实验一 单级共射放大电路", status: "PUBLISHED", due_at: `2026-11-20${DAY}` },
  { experiment_id: 6, course_id: 7, title: "实验二 负反馈对放大电路的影响", status: "PUBLISHED", due_at: `2026-11-25${DAY}` },
  { experiment_id: 7, course_id: 7, title: "实验三 差分放大电路", status: "PUBLISHED", due_at: `2026-11-12${DAY}` },
  { experiment_id: 8, course_id: 7, title: "实验四 集成运算放大器比例运算", status: "PUBLISHED", due_at: `2026-12-10${DAY}` },
  { experiment_id: 9, course_id: 7, title: "实验五 有源滤波器设计", status: "DRAFT", due_at: null },
  { experiment_id: 10, course_id: 7, title: "实验六 波形观测与李萨如图形", status: "PUBLISHED", due_at: `2026-11-22${DAY}` },
  { experiment_id: 11, course_id: 7, title: "实验七 数字时钟组合逻辑", status: "PUBLISHED", due_at: `2026-12-05${DAY}` },
];

/** 未列出的实验落到默认模板/素材上，避免每个 id 都手写一遍。 */
const DEFAULT_TEMPLATE_SECTIONS: TemplateSectionRead[] = [
  { id: 101, key: "purpose", title: "实验目的", guidance: "用两三句说明本实验要验证的结论。", answer_type: "TEXT", required: true, sort_order: 1 },
  { id: 102, key: "principle", title: "实验原理", guidance: "给出电路原理图与关键公式推导。", answer_type: "TEXT", required: true, sort_order: 2 },
  { id: 103, key: "data", title: "数据记录", guidance: "按表格逐项记录测量值，标注单位。", answer_type: "DATA_TABLE", required: true, sort_order: 3 },
  { id: 104, key: "analysis", title: "结果分析", guidance: "对比理论值与测量值，说明偏差来源。", answer_type: "TEXT", required: false, sort_order: 4 },
  { id: 105, key: "conclusion", title: "结论", guidance: "总结本实验是否达到预期。", answer_type: "TEXT", required: true, sort_order: 5 },
];

let nextTemplateId = 900;
let nextMaterialId = 9000;
let nextExperimentId = 12;

function cloneSections(sections: TemplateSectionRead[]): TemplateSectionRead[] {
  return sections.map((section) => ({ ...section }));
}

function confirmedTemplate(experimentId: number): TemplateRecord {
  return {
    id: 11 + experimentId,
    version: 2,
    status: "CONFIRMED",
    source: "TEACHER_AUTHORED",
    name: `${titleOf(experimentId)} 报告模板`,
    instructions: "必要项未填写仍可保存草稿，但提交前请确认数据记录与结论已完成。",
    sections: cloneSections(DEFAULT_TEMPLATE_SECTIONS),
    confirmed_at: "2026-11-01T08:00:00.000Z",
    confirmed_by: 2001,
    task_understanding_job_id: null,
  };
}

function seededMaterials(experimentId: number): MaterialOut[] {
  return [
    {
      id: experimentId * 10 + 1,
      experiment_id: experimentId,
      kind: "GUIDE",
      title: "实验指导书",
      file_id: experimentId * 100 + 1,
      file_name: `lab${experimentId}_guide.pdf`,
      content_type: "application/pdf",
      size_bytes: 486_653,
      sort_order: 1,
      created_at: "2026-11-01T08:00:00.000Z",
    },
    {
      id: experimentId * 10 + 2,
      experiment_id: experimentId,
      kind: "DATASET",
      title: "测量数据样例",
      file_id: experimentId * 100 + 2,
      file_name: `lab${experimentId}_sample.csv`,
      content_type: "text/csv",
      size_bytes: 2_310,
      sort_order: 2,
      created_at: "2026-11-01T08:00:00.000Z",
    },
  ];
}

function seededExperiment(seed: Seed): ExperimentOut {
  const published = seed.status === "PUBLISHED";
  return {
    id: seed.experiment_id,
    course_id: seed.course_id,
    title: seed.title,
    summary: published ? "按要求完成数据记录与结论，必要项未提交不计入成绩。" : "教师仍在编辑，暂未下发给学生。",
    description:
      "实验要求在面包板或仿真环境上完成电路搭建与测量；报告按生效模板的章节填写，数据记录需含单位与有效位数。",
    due_at: seed.due_at,
    closed_at: null,
    max_score: 100,
    status: seed.status,
    class_ids: published ? [3] : [],
    active_template_id: published ? 11 + seed.experiment_id : null,
    active_template_version: published ? 2 : null,
    published_at: published ? "2026-11-01T09:00:00.000Z" : null,
    created_at: "2026-10-28T09:00:00.000Z",
    updated_at: "2026-11-01T09:00:00.000Z",
    created_by: 2001,
  };
}

/**
 * #26 演示场景（与 deploy/scripts/seed_demo.py 的口径一致）：
 * - 实验 9：未上传材料 + 已有一份 AI 草案和未确认模板 → 覆盖 MATERIALS_MISSING / DRAFT_UNCERTAIN /
 *   TEMPLATE_UNCONFIRMED 三个闸门，材料补传、草案确认、下发在同一条动线里逐个解除。
 * - 实验 5：草案已确认（taskDrafts mock 里）→ 覆盖 DRAFT_LOCKED。
 */
function draftTemplate9(): TemplateRecord {
  return {
    id: 2009,
    version: 1,
    status: "DRAFT",
    source: "AI_DRAFT",
    name: "实验五 有源滤波器设计 报告模板（草案）",
    instructions: "草案：章节与要求来自 AI 归纳，确认前不会对学生可见。",
    sections: cloneSections(DEFAULT_TEMPLATE_SECTIONS).map((section) => ({ ...section })),
    confirmed_at: null,
    confirmed_by: null,
    task_understanding_job_id: 801,
  };
}

function buildStore(): Map<number, ExperimentRecord> {
  const store = new Map<number, ExperimentRecord>();
  for (const seed of SEEDS) {
    if (seed.experiment_id === 9) {
      store.set(9, {
        experiment: seededExperiment(seed),
        materials: [],
        templates: [draftTemplate9()],
      });
      continue;
    }
    store.set(seed.experiment_id, {
      experiment: seededExperiment(seed),
      materials: seededMaterials(seed.experiment_id),
      templates: [confirmedTemplate(seed.experiment_id)],
    });
  }
  return store;
}

const STORE = buildStore();

function titleOf(experimentId: number): string {
  // buildStore 初始化期间就会调用本函数，只能读种子，不能回读 STORE。
  return SEEDS.find((seed) => seed.experiment_id === experimentId)?.title ?? `实验 ${experimentId}`;
}

export function getExperimentRecord(experimentId: number): ExperimentRecord | undefined {
  return STORE.get(experimentId);
}

/** 模板记录 → 契约读模型（taskDrafts mock 组装 TaskDraftRead.template 也用它）。 */
export function toTemplateRead(record: ExperimentRecord, template: TemplateRecord): ReportTemplateRead {
  return {
    id: template.id,
    experiment_id: record.experiment.id,
    name: template.name,
    instructions: template.instructions,
    sections: cloneSections(template.sections),
    source: template.source,
    status: template.status,
    version: template.version,
    confirmed_at: template.confirmed_at,
    confirmed_by: template.confirmed_by,
    task_understanding_job_id: template.task_understanding_job_id,
  };
}

export function latestTemplate(record: ExperimentRecord): TemplateRecord | undefined {
  return record.templates[record.templates.length - 1];
}

/** 当前生效模板：已确认的最高版本；学生侧与下发闸门只认它。 */
export function confirmedTemplateOf(record: ExperimentRecord): TemplateRecord | undefined {
  return [...record.templates].reverse().find((item) => item.status === "CONFIRMED");
}

/**
 * 保存模板（PUT /template）：最新版本仍是 DRAFT 就地改；已 CONFIRMED 则固化为新的 DRAFT 版本，
 * 学生拿到的旧版本不受影响（与后端 _upsert_editable_template 一致）。
 */
export function upsertEditableTemplate(
  record: ExperimentRecord,
  payload: { name: string; instructions?: string | null; sections?: { key: string; title: string; guidance?: string | null; answer_type?: components["schemas"]["SectionAnswerType"]; required?: boolean; sort_order?: number }[] },
): TemplateRecord {
  const latest = latestTemplate(record);
  if (latest && latest.status === "DRAFT") {
    latest.name = payload.name;
    latest.instructions = payload.instructions ?? null;
    if (payload.sections?.length) {
      latest.sections = payload.sections.map((section, index) => ({
        id: nextSectionId(),
        key: section.key,
        title: section.title,
        guidance: section.guidance ?? null,
        answer_type: section.answer_type ?? "TEXT",
        required: section.required ?? false,
        sort_order: section.sort_order ?? index + 1,
      }));
    }
    return latest;
  }
  const created: TemplateRecord = {
    id: nextTemplateId,
    version: (latest?.version ?? 0) + 1,
    status: "DRAFT",
    source: "TEACHER_AUTHORED",
    name: payload.name,
    instructions: payload.instructions ?? null,
    sections: (payload.sections ?? []).map((section, index) => ({
      id: nextSectionId(),
      key: section.key,
      title: section.title,
      guidance: section.guidance ?? null,
      answer_type: section.answer_type ?? "TEXT",
      required: section.required ?? false,
      sort_order: section.sort_order ?? index + 1,
    })),
    confirmed_at: null,
    confirmed_by: null,
    task_understanding_job_id: null,
  };
  nextTemplateId += 1;
  record.templates.push(created);
  return created;
}

let nextSectionBase = 500;
function nextSectionId(): number {
  nextSectionBase += 1;
  return nextSectionBase;
}

/** 确认模板：草案确认链路与手动确认共用；同时把实验的生效指针指过来。 */
export function markTemplateConfirmed(record: ExperimentRecord, template: TemplateRecord): TemplateRecord {
  if (template.status !== "CONFIRMED") {
    template.status = "CONFIRMED";
    template.confirmed_at = FIXED_NOW;
    template.confirmed_by = 2001;
  }
  record.experiment.active_template_id = template.id;
  record.experiment.active_template_version = template.version;
  record.experiment.updated_at = FIXED_NOW;
  return template;
}

function summaryOf(experiment: ExperimentOut): ExperimentSummary {
  return {
    experiment_id: experiment.id,
    course_id: experiment.course_id,
    title: experiment.title,
    status: experiment.status === "PUBLISHED" ? "PUBLISHED" : "DRAFT",
    due_at: experiment.due_at,
  };
}

function pageOf<T>(items: T[], request: Request): PageData<T> {
  const url = new URL(request.url);
  const page = Math.max(Number(url.searchParams.get("page") ?? 1) || 1, 1);
  const pageSize = Math.min(Math.max(Number(url.searchParams.get("page_size") ?? 20) || 20, 1), 100);
  // 与契约第 7 节一致：total 是过滤后的总条数，越界页返回空 items 而不是报错。
  return { items: items.slice((page - 1) * pageSize, page * pageSize), total: items.length, page, page_size: pageSize };
}

function teacherOnly(request: Request) {
  const identity = identityFromToken(request.headers.get("Authorization"));
  if (!identity) return { identity: null, response: fail(401, "AUTH_UNAUTHORIZED", "缺少或无效的访问令牌") as Response };
  if (identity.role !== "TEACHER" && identity.role !== "ADMIN") {
    return { identity: null, response: fail(403, "AUTH_FORBIDDEN", "没有该操作的权限") as Response };
  }
  return { identity, response: null };
}

async function readJson<T>(request: Request): Promise<T | null> {
  try {
    return (await request.json()) as T;
  } catch {
    return null;
  }
}

export const experimentsHandlers = [
  http.get(`${API_BASE_URL}/experiments`, ({ request }) => {
    const identity = identityFromToken(request.headers.get("Authorization"));
    if (!identity) return fail(401, "AUTH_UNAUTHORIZED", "缺少或无效的访问令牌");
    // 草稿实验仍在列表里（界面显示"未下发"），但详情/模板/素材对学生 403——这是 #21 演示错误态的口径。
    const url = new URL(request.url);
    const courseId = url.searchParams.get("course_id");
    const status = url.searchParams.get("status");
    const rows = [...STORE.values()]
      .map((record) => summaryOf(record.experiment))
      .filter((row) => !courseId || String(row.course_id) === courseId)
      .filter((row) => !status || row.status === status);
    return ok(pageOf(rows, request));
  }),

  http.post(`${API_BASE_URL}/experiments`, async ({ request }) => {
    const guard = teacherOnly(request);
    if (guard.response) return guard.response;
    const body = await readJson<{ course_id: number; title: string; summary?: string | null; description?: string | null; due_at?: string | null; max_score?: number | string | null }>(request);
    if (!body || !body.title || !body.course_id) {
      return fail(422, "COMMON_VALIDATION_FAILED", "course_id 与 title 必填");
    }
    if ([...STORE.values()].some((record) => record.experiment.title === body.title)) {
      return fail(409, "EXPERIMENT_TITLE_TAKEN", "同一范围内已存在同名实验", { title: body.title });
    }
    const experiment: ExperimentOut = {
      id: nextExperimentId,
      course_id: body.course_id,
      title: body.title,
      summary: body.summary ?? null,
      description: body.description ?? null,
      due_at: body.due_at ?? null,
      closed_at: null,
      max_score: Number(body.max_score ?? 100),
      status: "DRAFT",
      class_ids: [],
      active_template_id: null,
      active_template_version: null,
      published_at: null,
      created_at: FIXED_NOW,
      updated_at: FIXED_NOW,
      created_by: 2001,
    };
    nextExperimentId += 1;
    STORE.set(experiment.id, { experiment, materials: [], templates: [] });
    return ok(experiment, 201);
  }),

  http.get(`${API_BASE_URL}/experiments/:experimentId`, ({ params, request }) => {
    const identity = identityFromToken(request.headers.get("Authorization"));
    if (!identity) return fail(401, "AUTH_UNAUTHORIZED", "缺少或无效的访问令牌");
    const record = STORE.get(Number(params.experimentId));
    if (!record) return fail(404, "EXPERIMENT_NOT_FOUND", "实验不存在");
    if (identity.role === "STUDENT" && record.experiment.status !== "PUBLISHED") {
      return fail(403, "AUTH_FORBIDDEN", "没有该操作的权限", { experiment_id: record.experiment.id });
    }
    return ok(record.experiment);
  }),

  http.patch(`${API_BASE_URL}/experiments/:experimentId`, async ({ params, request }) => {
    const guard = teacherOnly(request);
    if (guard.response) return guard.response;
    const record = STORE.get(Number(params.experimentId));
    if (!record) return fail(404, "EXPERIMENT_NOT_FOUND", "实验不存在");
    const body = await readJson<Record<string, unknown>>(request);
    if (!body) return fail(422, "COMMON_VALIDATION_FAILED", "请求体不是合法 JSON");
    for (const key of ["title", "summary", "description", "due_at", "max_score", "status"] as const) {
      if (body[key] !== undefined) {
        Object.assign(record.experiment, { [key]: key === "max_score" ? Number(body[key]) : body[key] });
      }
    }
    record.experiment.updated_at = FIXED_NOW;
    return ok(record.experiment);
  }),

  http.delete(`${API_BASE_URL}/experiments/:experimentId`, ({ params, request }) => {
    const guard = teacherOnly(request);
    if (guard.response) return guard.response;
    const record = STORE.get(Number(params.experimentId));
    if (!record) return fail(404, "EXPERIMENT_NOT_FOUND", "实验不存在");
    if (record.experiment.status === "PUBLISHED") {
      return fail(409, "EXPERIMENT_STATE_INVALID", "已下发实验不可删除，请改用关闭或归档", {
        experiment_id: record.experiment.id,
        status: record.experiment.status,
      });
    }
    STORE.delete(record.experiment.id);
    return noContent();
  }),

  http.get(`${API_BASE_URL}/experiments/:experimentId/template`, ({ params, request }) => {
    const identity = identityFromToken(request.headers.get("Authorization"));
    if (!identity) return fail(401, "AUTH_UNAUTHORIZED", "缺少或无效的访问令牌");
    const record = STORE.get(Number(params.experimentId));
    if (!record) return fail(404, "EXPERIMENT_NOT_FOUND", "实验不存在");
    const template = confirmedTemplateOf(record);
    if (!template) {
      return fail(404, "EXPERIMENT_TEMPLATE_NOT_FOUND", "该实验尚未确认报告模板");
    }
    return ok(toTemplateRead(record, template));
  }),

  http.put(`${API_BASE_URL}/experiments/:experimentId/template`, async ({ params, request }) => {
    const guard = teacherOnly(request);
    if (guard.response) return guard.response;
    const record = STORE.get(Number(params.experimentId));
    if (!record) return fail(404, "EXPERIMENT_NOT_FOUND", "实验不存在");
    const body = await readJson<components["schemas"]["UpdateTemplateRequest"]>(request);
    if (!body || !body.name || !body.sections?.length) {
      return fail(422, "COMMON_VALIDATION_FAILED", "name 与 sections 必填");
    }
    const template = upsertEditableTemplate(record, body);
    return ok(toTemplateRead(record, template));
  }),

  http.post(`${API_BASE_URL}/experiments/:experimentId/template/confirm`, ({ params, request }) => {
    const guard = teacherOnly(request);
    if (guard.response) return guard.response;
    const record = STORE.get(Number(params.experimentId));
    if (!record) return fail(404, "EXPERIMENT_NOT_FOUND", "实验不存在");
    const templateId = new URL(request.url).searchParams.get("template_id");
    const target = templateId
      ? record.templates.find((item) => item.id === Number(templateId))
      : [...record.templates].reverse().find((item) => item.status === "DRAFT") ?? confirmedTemplateOf(record);
    if (!target) return fail(404, "EXPERIMENT_TEMPLATE_NOT_FOUND", "该实验还没有报告模板可确认");
    return ok(toTemplateRead(record, markTemplateConfirmed(record, target)));
  }),

  http.get(`${API_BASE_URL}/experiments/:experimentId/materials`, ({ params, request }) => {
    const identity = identityFromToken(request.headers.get("Authorization"));
    if (!identity) return fail(401, "AUTH_UNAUTHORIZED", "缺少或无效的访问令牌");
    const record = STORE.get(Number(params.experimentId));
    if (!record) return fail(404, "EXPERIMENT_NOT_FOUND", "实验不存在");
    if (identity.role === "STUDENT" && record.experiment.status !== "PUBLISHED") {
      return fail(403, "AUTH_FORBIDDEN", "没有该操作的权限", { experiment_id: record.experiment.id });
    }
    return ok(pageOf(record.materials, request));
  }),

  http.post(`${API_BASE_URL}/experiments/:experimentId/materials`, async ({ params, request }) => {
    const guard = teacherOnly(request);
    if (guard.response) return guard.response;
    const record = STORE.get(Number(params.experimentId));
    if (!record) return fail(404, "EXPERIMENT_NOT_FOUND", "实验不存在");
    const body = await readJson<components["schemas"]["CreateMaterialRequest"]>(request);
    if (!body || !body.kind || !body.title) {
      return fail(422, "COMMON_VALIDATION_FAILED", "kind 与 title 必填");
    }
    const material: MaterialOut = {
      id: nextMaterialId,
      experiment_id: record.experiment.id,
      kind: body.kind,
      title: body.title,
      file_id: body.file_id ?? null,
      file_name: body.file_id ? `file_${body.file_id}` : null,
      content_type: null,
      size_bytes: null,
      sort_order: body.sort_order ?? record.materials.length + 1,
      created_at: FIXED_NOW,
    };
    nextMaterialId += 1;
    record.materials.push(material);
    return ok(material, 201);
  }),

  http.delete(`${API_BASE_URL}/experiments/:experimentId/materials/:materialId`, ({ params, request }) => {
    const guard = teacherOnly(request);
    if (guard.response) return guard.response;
    const record = STORE.get(Number(params.experimentId));
    if (!record) return fail(404, "EXPERIMENT_NOT_FOUND", "实验不存在");
    const index = record.materials.findIndex((item) => item.id === Number(params.materialId));
    if (index < 0) {
      return fail(404, "EXPERIMENT_MATERIAL_NOT_FOUND", "实验素材不存在", {
        experiment_id: record.experiment.id,
        material_id: Number(params.materialId),
      });
    }
    record.materials.splice(index, 1);
    return noContent();
  }),

  http.post(`${API_BASE_URL}/experiments/:experimentId/publish`, async ({ params, request }) => {
    const guard = teacherOnly(request);
    if (guard.response) return guard.response;
    const record = STORE.get(Number(params.experimentId));
    if (!record) return fail(404, "EXPERIMENT_NOT_FOUND", "实验不存在");
    const body = await readJson<{ class_ids?: number[] }>(request);
    if (!body?.class_ids?.length) {
      return fail(422, "COMMON_VALIDATION_FAILED", "class_ids 至少选择一个教学班");
    }
    // 下发闸门（#26）：没有已确认模板就不能让学生拿到空模板。
    const template = confirmedTemplateOf(record);
    if (!template) {
      return fail(409, "EXPERIMENT_TEMPLATE_UNCONFIRMED", "报告模板尚未确认，无法下发", {
        experiment_id: record.experiment.id,
        reason: "template_unconfirmed",
      });
    }
    if (record.experiment.status !== "DRAFT") {
      return fail(409, "EXPERIMENT_STATE_INVALID", "仅未下发实验可执行下发", {
        experiment_id: record.experiment.id,
        status: record.experiment.status,
        action: "publish",
      });
    }
    record.experiment.status = "PUBLISHED";
    record.experiment.class_ids = body.class_ids;
    record.experiment.published_at = FIXED_NOW;
    record.experiment.updated_at = FIXED_NOW;
    return ok(record.experiment);
  }),
];
