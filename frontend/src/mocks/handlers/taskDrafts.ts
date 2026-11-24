import { http } from "msw";
import { API_BASE_URL } from "@/api/config";
import type { components } from "@/api/types/openapi";
import type { TaskDraftRead } from "@/api/modules/taskDrafts";
import { fail, ok } from "@/mocks/envelope";
import { identityFromToken } from "@/mocks/handlers/auth";
import {
  getExperimentRecord,
  markTemplateConfirmed,
  toTemplateRead,
  upsertEditableTemplate,
} from "@/mocks/handlers/experiments";

/**
 * 任务理解与模板草案 mock（#26）。与 experiments mock 共享可变 store：
 * 草案确认会同时固化关联模板并更新实验生效指针，下发闸门因此随动解除。
 * 覆盖闸门：409 EXPERIMENT_DRAFT_UNCERTAIN / EXPERIMENT_DRAFT_LOCKED /
 * EXPERIMENT_TEMPLATE_UNCONFIRMED、400 EXPERIMENT_MATERIALS_MISSING（后端同为 400 的草案无模板分支也保留）。
 */

type TaskDraftFieldRead = components["schemas"]["TaskDraftFieldRead"];
type TaskFieldKind = components["schemas"]["TaskFieldKind"];
type UnderstandingJobRead = components["schemas"]["UnderstandingJobRead"];

const FIXED_NOW = "2026-11-16T02:00:00.000Z";

const FIELD_ORDER: Record<TaskFieldKind, number> = {
  PURPOSE: 1,
  PRINCIPLE: 2,
  OPERATION_REQUIREMENTS: 3,
  KEY_PARAMETERS: 4,
  DATA_RECORDING: 5,
  REPORT_REQUIREMENTS: 6,
};
const FIELD_KINDS = Object.keys(FIELD_ORDER) as TaskFieldKind[];

let nextEvidenceId = 3000;
let nextFieldId = 6000;
let nextJobId = 900;

interface DraftRecord {
  draft: TaskDraftRead;
  fields: TaskDraftFieldRead[];
}

const DRAFTS = new Map<number, DraftRecord[]>();

function nextEvidence(
  materialId: number | null,
  fileId: number | null,
  page: number | null,
  excerpt: string,
  start: number | null,
  end: number | null,
  confidence: string | null,
): components["schemas"]["FieldEvidenceRead"] {
  nextEvidenceId += 1;
  return {
    id: nextEvidenceId,
    material_id: materialId,
    file_id: fileId,
    block_id: null,
    page,
    section_path: "任务理解",
    start_offset: start,
    end_offset: end,
    bbox: null,
    excerpt,
    confidence,
  };
}

function field(
  kind: TaskFieldKind,
  status: components["schemas"]["TaskFieldStatus"],
  content: string | null,
  confidence: string | null,
  uncertaintyReason: string | null,
  evidences: TaskDraftFieldRead["evidences"],
): TaskDraftFieldRead {
  nextFieldId += 1;
  return {
    id: nextFieldId,
    field_kind: kind,
    status,
    content,
    confidence,
    uncertainty_reason: uncertaintyReason,
    sort_order: FIELD_ORDER[kind],
    evidences,
  };
}

/** 实验 9：AI 草案未审核态——两个未决字段驱动 DRAFT_UNCERTAIN 闸门与取样绿/红演示。 */
function draftRecord9(): DraftRecord {
  const fields = [
    field("PURPOSE", "PRESENT", "验证二阶有源带通滤波器的幅频特性，测定中心频率与品质因数。", "0.93", null, [
      nextEvidence(91, 901, 1, "实验目的：验证二阶有源带通滤波器的幅频特性，测定中心频率 f0 与品质因数 Q。", 0, 42, "0.95"),
    ]),
    field("PRINCIPLE", "PRESENT", "以压控电压源（VCVS）二阶带通电路为对象，特征频率与 Q 由 RC 网络与反馈比决定。", "0.88", null, [
      nextEvidence(91, 901, 1, "电路采用压控电压源结构……", 120, 168, "0.90"),
      nextEvidence(91, 901, 2, "f0 = 1 / (2πRC)，Q = 1 / (3 − K)。", 30, 64, "0.86"),
    ]),
    field(
      "OPERATION_REQUIREMENTS",
      "UNCERTAIN",
      "按指导书步骤在仿真环境搭建电路，逐点测量幅频特性；具体扫频范围见疑点。",
      "0.45",
      "指导书第 2 页给出 100 Hz–10 kHz 扫频，第 3 页仿真步骤又写 200 Hz–20 kHz，两处不一致，无法确定以哪个为准。",
      [
        nextEvidence(91, 901, 2, "扫频范围 100 Hz ~ 10 kHz，通带附近加密测点。", 40, 72, "0.60"),
        nextEvidence(91, 901, 3, "仿真时从 200 Hz 扫至 20 kHz。", 12, 38, "0.55"),
      ],
    ),
    field("KEY_PARAMETERS", "MISSING", null, null, "材料中只给了运算放大器型号，未给出电源电压与反馈电阻取值范围，无法归纳关键参数。", [
      nextEvidence(91, 901, 1, "芯片：μA741 ×2；电阻电容取值见表……（表中未列出）。", 80, 118, "0.40"),
    ]),
    field("DATA_RECORDING", "PRESENT", "记录各频点输入/输出电压与相位，绘制幅频/相频曲线，标注 f0、通带宽度。", "0.90", null, [
      nextEvidence(91, 901, 3, "数据记录表：频率、Vi、Vo、相位差。", 66, 92, "0.92"),
    ]),
    field("REPORT_REQUIREMENTS", "PRESENT", "报告需含电路原理图、实测曲线、理论与实测对比及偏差分析。", "0.80", null, [
      nextEvidence(91, 901, 4, "报告要求：给出曲线并分析偏差来源。", 18, 44, "0.82"),
    ]),
  ];
  return {
    draft: {
      id: 900,
      experiment_id: 9,
      job_id: 801,
      template_id: 2009,
      version: 1,
      status: "DRAFT",
      title: "实验五 有源滤波器设计 · 任务理解草案",
      summary: "二阶有源带通滤波器幅频特性验证；两处扫频范围表述不一致，参数表缺失。",
      overall_confidence: "0.74",
      confirmed_by: null,
      confirmed_at: null,
      created_at: "2026-11-15T08:00:00.000Z",
      updated_at: "2026-11-15T08:00:00.000Z",
      fields,
      template: null,
    },
    fields,
  };
}

/** 实验 5：草案已确认——演示 CONFIRMED 只读与 DRAFT_LOCKED。 */
function draftRecord5(): DraftRecord {
  const fields = FIELD_KINDS.map((kind) =>
    field(kind, "PRESENT", `（已确认）${kind} 内容要点：按指导书与课堂要求执行。`, "0.95", null, []),
  );
  return {
    draft: {
      id: 500,
      experiment_id: 5,
      job_id: null,
      template_id: 16,
      version: 1,
      status: "CONFIRMED",
      title: "实验一 单级共射放大电路 · 任务理解",
      summary: "静态工作点与电压放大倍数测量。",
      overall_confidence: "0.95",
      confirmed_by: 2001,
      confirmed_at: "2026-11-01T08:00:00.000Z",
      created_at: "2026-10-28T09:00:00.000Z",
      updated_at: "2026-11-01T08:00:00.000Z",
      fields,
      template: null,
    },
    fields,
  };
}

DRAFTS.set(9, [draftRecord9()]);
DRAFTS.set(5, [draftRecord5()]);

const JOBS = new Map<number, UnderstandingJobRead>();

function draftToRead(record: DraftRecord): TaskDraftRead {
  const expRecord = getExperimentRecord(record.draft.experiment_id);
  const template =
    record.draft.template_id != null && expRecord
      ? expRecord.templates.find((item) => item.id === record.draft.template_id)
      : undefined;
  return {
    ...record.draft,
    fields: record.fields.map((item) => ({ ...item, evidences: [...item.evidences] })),
    template: expRecord && template ? toTemplateRead(expRecord, template) : null,
  };
}

function latestDraft(experimentId: number, draftId: number | null): DraftRecord | undefined {
  const rows = DRAFTS.get(experimentId) ?? [];
  if (draftId != null) return rows.find((item) => item.draft.id === draftId);
  return [...rows].sort((a, b) => b.draft.version - a.draft.version)[0];
}

function teacherOnly(request: Request) {
  const identity = identityFromToken(request.headers.get("Authorization"));
  if (!identity) return fail(401, "AUTH_UNAUTHORIZED", "缺少或无效的访问令牌");
  if (identity.role !== "TEACHER" && identity.role !== "ADMIN") {
    return fail(403, "AUTH_FORBIDDEN", "没有该操作的权限");
  }
  return null;
}

async function readJson<T>(request: Request): Promise<T | null> {
  try {
    return (await request.json()) as T;
  } catch {
    return null;
  }
}

/** 教师提交的证据规格 → 读模型（缺省字段补 null，与后端落库后的读形状一致）。 */
function specToEvidence(
  spec: components["schemas"]["FieldEvidenceSpec"],
): components["schemas"]["FieldEvidenceRead"] {
  nextEvidenceId += 1;
  return {
    id: nextEvidenceId,
    material_id: spec.material_id ?? null,
    file_id: spec.file_id ?? null,
    block_id: spec.block_id ?? null,
    page: spec.page ?? null,
    section_path: spec.section_path ?? null,
    start_offset: spec.start_offset ?? null,
    end_offset: spec.end_offset ?? null,
    // 读模型里 bbox 四个角是 Decimal 序列化的字符串，写入侧允许数字，这里统一收口。
    bbox: spec.bbox
      ? {
          x: String(spec.bbox.x),
          y: String(spec.bbox.y),
          w: String(spec.bbox.w),
          h: String(spec.bbox.h),
        }
      : null,
    excerpt: spec.excerpt ?? null,
    confidence: spec.confidence != null ? String(spec.confidence) : null,
  };
}

export const taskDraftsHandlers = [
  http.get(`${API_BASE_URL}/experiments/:experimentId/template-drafts`, ({ params, request }) => {
    const denied = teacherOnly(request);
    if (denied) return denied;
    const experimentId = Number(params.experimentId);
    if (!getExperimentRecord(experimentId)) return fail(404, "EXPERIMENT_NOT_FOUND", "实验不存在");
    const draftId = new URL(request.url).searchParams.get("draft_id");
    const record = latestDraft(experimentId, draftId == null ? null : Number(draftId));
    if (!record) return fail(404, "EXPERIMENT_DRAFT_NOT_FOUND", "实验任务理解草案不存在");
    return ok(draftToRead(record));
  }),

  http.put(`${API_BASE_URL}/experiments/:experimentId/template-drafts`, async ({ params, request }) => {
    const denied = teacherOnly(request);
    if (denied) return denied;
    const experimentId = Number(params.experimentId);
    if (!getExperimentRecord(experimentId)) return fail(404, "EXPERIMENT_NOT_FOUND", "实验不存在");
    const draftId = new URL(request.url).searchParams.get("draft_id");
    const record = latestDraft(experimentId, draftId == null ? null : Number(draftId));
    if (!record) return fail(404, "EXPERIMENT_DRAFT_NOT_FOUND", "实验任务理解草案不存在");
    if (record.draft.status !== "DRAFT") {
      return fail(409, "EXPERIMENT_DRAFT_LOCKED", "仅 DRAFT 状态的任务草案允许修改或确认", {
        status: record.draft.status,
        draft_id: record.draft.id,
      });
    }
    const body = await readJson<components["schemas"]["UpdateTaskDraftRequest"]>(request);
    if (!body || !body.title || !body.fields?.length) {
      return fail(422, "COMMON_VALIDATION_FAILED", "title 与 fields 必填");
    }
    record.draft.title = body.title;
    record.draft.summary = body.summary ?? null;
    for (const item of body.fields) {
      const existing = record.fields.find((row) => row.field_kind === item.field_kind);
      if (existing) {
        existing.status = item.status;
        existing.content = item.content ?? null;
        if (item.confidence != null) existing.confidence = String(item.confidence);
        existing.uncertainty_reason = item.uncertainty_reason ?? null;
        existing.evidences = (item.evidences ?? []).map(specToEvidence);
      } else {
        nextFieldId += 1;
        record.fields.push({
          id: nextFieldId,
          field_kind: item.field_kind,
          status: item.status,
          content: item.content ?? null,
          confidence: item.confidence != null ? String(item.confidence) : null,
          uncertainty_reason: item.uncertainty_reason ?? null,
          sort_order: FIELD_ORDER[item.field_kind],
          evidences: (item.evidences ?? []).map(specToEvidence),
        });
      }
    }
    if (body.template) {
      const expRecord = getExperimentRecord(experimentId);
      if (expRecord) {
        const template = upsertEditableTemplate(expRecord, body.template);
        record.draft.template_id = template.id;
      }
    }
    record.draft.updated_at = FIXED_NOW;
    return ok(draftToRead(record));
  }),

  http.post(`${API_BASE_URL}/experiments/:experimentId/template-drafts/confirm`, async ({ params, request }) => {
    const denied = teacherOnly(request);
    if (denied) return denied;
    const experimentId = Number(params.experimentId);
    const expRecord = getExperimentRecord(experimentId);
    if (!expRecord) return fail(404, "EXPERIMENT_NOT_FOUND", "实验不存在");
    const draftId = new URL(request.url).searchParams.get("draft_id");
    const record = latestDraft(experimentId, draftId == null ? null : Number(draftId));
    if (!record) return fail(404, "EXPERIMENT_DRAFT_NOT_FOUND", "实验任务理解草案不存在");
    if (record.draft.status !== "DRAFT") {
      return fail(409, "EXPERIMENT_DRAFT_LOCKED", "仅 DRAFT 状态的任务草案允许修改或确认", {
        status: record.draft.status,
        draft_id: record.draft.id,
      });
    }
    const body = (await readJson<components["schemas"]["ConfirmTaskDraftRequest"]>(request)) ?? {
      allow_unresolved_uncertainties: false,
    };
    const unresolved = record.fields
      .filter((item) => item.status !== "PRESENT")
      .map((item) => item.field_kind);
    if (unresolved.length && !body.allow_unresolved_uncertainties) {
      return fail(409, "EXPERIMENT_DRAFT_UNCERTAIN", "存在未处理的缺失或不确定字段，请教师修改或显式确认后再下发", {
        unresolved_fields: unresolved,
      });
    }
    if (record.draft.template_id == null) {
      return fail(400, "EXPERIMENT_TEMPLATE_UNCONFIRMED", "草案缺少关联的报告模板，无法确认", {
        experiment_id: experimentId,
      });
    }
    const template = expRecord.templates.find((item) => item.id === record.draft.template_id);
    if (!template) {
      return fail(404, "EXPERIMENT_TEMPLATE_NOT_FOUND", "草案关联的报告模板不存在");
    }
    record.draft.status = "CONFIRMED";
    record.draft.confirmed_by = 2001;
    record.draft.confirmed_at = FIXED_NOW;
    record.draft.updated_at = FIXED_NOW;
    markTemplateConfirmed(expRecord, template);
    return ok(draftToRead(record));
  }),

  http.post(`${API_BASE_URL}/experiments/:experimentId/template-drafts`, async ({ params, request }) => {
    const denied = teacherOnly(request);
    if (denied) return denied;
    const experimentId = Number(params.experimentId);
    const expRecord = getExperimentRecord(experimentId);
    if (!expRecord) return fail(404, "EXPERIMENT_NOT_FOUND", "实验不存在");
    const body = await readJson<components["schemas"]["GenerateDraftRequest"]>(request);
    if (!body?.materials?.length) {
      return fail(400, "EXPERIMENT_MATERIALS_MISSING", "缺少已解析的实验材料产物", {
        experiment_id: experimentId,
      });
    }
    // 与后端链路一致的演示口径：材料解析产物（#11）尚未接入前，实验没挂材料时直接挡下。
    if (expRecord.materials.length === 0) {
      return fail(400, "EXPERIMENT_MATERIALS_MISSING", "实验尚未上传材料，无法生成任务理解草案", {
        experiment_id: experimentId,
      });
    }
    const job: UnderstandingJobRead = {
      job_id: nextJobId,
      experiment_id: experimentId,
      status: "QUEUED",
      stage: "QUEUED",
      progress: 0,
      idempotency_key: body.idempotency_key ?? request.headers.get("Idempotency-Key") ?? `mock-${nextJobId}`,
      material_fingerprint: `fp-${experimentId}`,
      error_code: null,
      error_message: null,
      draft_id: null,
      template_id: null,
      started_at: null,
      finished_at: null,
      created_at: FIXED_NOW,
      updated_at: FIXED_NOW,
    };
    nextJobId += 1;
    JOBS.set(job.job_id, job);
    return ok(job, 202);
  }),

  http.get(`${API_BASE_URL}/experiments/:experimentId/template-drafts/jobs/:jobId`, ({ params, request }) => {
    const denied = teacherOnly(request);
    if (denied) return denied;
    const job = JOBS.get(Number(params.jobId));
    if (!job || job.experiment_id !== Number(params.experimentId)) {
      return fail(404, "EXPERIMENT_UNDERSTANDING_JOB_NOT_FOUND", "任务理解作业不存在");
    }
    return ok(job);
  }),
];
