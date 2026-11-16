import { http } from "msw";
import { API_BASE_URL } from "@/api/config";
import type { components } from "@/api/types/openapi";
import { fail, noContent, ok } from "@/mocks/envelope";
import { identityFromToken } from "@/mocks/handlers/auth";

/**
 * 评分量规与版本 mock（#27）。状态机照抄 `rubric_service.py`：
 * 编辑 = 新建更高号 DRAFT（无原地改版端点）；确认仅收 DRAFT，旧 ACTIVE 转 SUPERSEDED。
 * 覆盖闸门：400 AI_RUBRIC_DIMENSION_DUPLICATE / AI_RUBRIC_WEIGHT_INVALID、
 * 409 AI_RUBRIC_VERSION_IMMUTABLE、404 AI_RUBRIC_NOT_FOUND / AI_RUBRIC_VERSION_NOT_FOUND。
 * AI_RUBRIC_NO_ACTIVE_VERSION（errors.py 已登记 409）的真实触发点是发起评阅缺生效版本，
 * 属评阅受理端，在 aiReviews mock 的建任务分支随 #29 落地。
 */

type RubricRead = components["schemas"]["RubricRead"];
type RubricVersionRead = components["schemas"]["RubricVersionRead"];
type RubricVersionDetailRead = components["schemas"]["RubricVersionDetailRead"];
type RubricDimensionRead = components["schemas"]["RubricDimensionRead"];
type RubricDimensionInput = components["schemas"]["RubricDimensionInput"];
type RubricCheckItemRead = components["schemas"]["RubricCheckItemRead"];
type CheckItemSeverity = components["schemas"]["CheckItemSeverity"];

const FIXED_NOW = "2026-11-16T02:00:00.000Z";

/** 与后端 DEFAULT_RUBRIC_DIMENSIONS 同键同名同权重，保证"新建即默认五维"可对照。 */
export const DEFAULT_RUBRIC_DIMENSIONS: RubricDimensionInput[] = [
  { key: "principle_design", name: "原理掌握与方案设计", description: "是否正确理解实验原理，方案与电路设计是否合理。", weight_percent: "25.00", max_score: null, enabled: true, sort_order: 0, check_items: [] },
  { key: "implementation_data", name: "实验实施与数据完整性", description: "操作步骤是否规范，测量记录与数据是否完整、真实。", weight_percent: "25.00", max_score: null, enabled: true, sort_order: 1, check_items: [] },
  { key: "analysis_problem_solving", name: "结果分析与问题解决", description: "结果处理、误差分析与异常问题的定位解释是否到位。", weight_percent: "20.00", max_score: null, enabled: true, sort_order: 2, check_items: [] },
  { key: "engineering_practice", name: "综合应用与工程实践", description: "元件选用、仪器使用与工程规范等综合实践表现。", weight_percent: "15.00", max_score: null, enabled: true, sort_order: 3, check_items: [] },
  { key: "report_presentation", name: "报告规范与科学表达", description: "报告结构、图表单位与科学表达是否规范。", weight_percent: "15.00", max_score: null, enabled: true, sort_order: 4, check_items: [] },
];

let nextRubricId = 400;
let nextVersionId = 4500;
let nextDimId = 5000;
let nextItemId = 6000;

interface VersionRecord {
  id: number;
  version: number;
  status: RubricVersionRead["status"];
  total_score: string;
  confirmed_by: number | null;
  confirmed_at: string | null;
  dimensions: RubricDimensionRead[];
}

interface RubricRecord {
  rubric: RubricRead;
  versions: VersionRecord[];
}

const RUBRICS = new Map<number, RubricRecord>();

function checkItem(
  name: string,
  severity: CheckItemSeverity,
  required: boolean,
  description: string | null = null,
  sortOrder = 0,
): RubricCheckItemRead {
  nextItemId += 1;
  return { id: nextItemId, name, description, severity, required, sort_order: sortOrder };
}

function dimension(
  key: string,
  name: string,
  weight: string,
  total: string,
  options: Partial<RubricDimensionRead> & { check_items?: RubricCheckItemRead[] } = {},
): RubricDimensionRead {
  nextDimId += 1;
  const enabled = options.enabled ?? true;
  return {
    id: nextDimId,
    key,
    name,
    description: options.description ?? null,
    weight_percent: weight,
    max_score: enabled ? money(Number(weight) * Number(total) / 100) : null,
    enabled,
    sort_order: options.sort_order ?? 0,
    check_items: options.check_items ?? [],
  };
}

function money(value: number): string {
  return (Math.round((value + Number.EPSILON) * 100) / 100).toFixed(2);
}

function seed() {
  // 401：实验 5 的量规，v1 已取代 / v2 生效 / v3 草案——版本状态机三态齐活。
  const v2Total = "100.00";
  const activeDims = [
    dimension("data", "数据完整性", "30.00", v2Total, {
      sort_order: 0,
      description: "看数据记录表与正文数值是否一致、是否覆盖全部频点。",
      check_items: [checkItem("表格与正文数值一致", "BLOCKING", true, "不一致则产生 DATA_CONTRADICTION 疑点。")],
    }),
    dimension("analysis", "结果分析", "40.00", v2Total, {
      sort_order: 1,
      description: "看结论是否有实测支撑，误差讨论是否具体。",
      check_items: [checkItem("结论有实测支撑", "BLOCKING", true, "缺支撑则产生 EVIDENCE_MISSING 疑点。")],
    }),
    dimension("circuit", "电路搭建", "30.00", v2Total, {
      sort_order: 2,
      description: "看电路拓扑与要求是否一致、接线与仪器使用是否规范。",
      check_items: [checkItem("电路拓扑与要求一致", "MAJOR", false, "不一致产生 UNRECOGNIZED_CIRCUIT 疑点。")],
    }),
  ];
  const v3Dims = [
    dimension("data", "数据完整性", "30.00", v2Total, {
      sort_order: 0,
      description: "看数据记录表与正文数值是否一致、是否覆盖全部频点。",
      check_items: [checkItem("表格与正文数值一致", "BLOCKING", true, "不一致则产生 DATA_CONTRADICTION 疑点。")],
    }),
    dimension("analysis", "结果分析", "35.00", v2Total, {
      sort_order: 1,
      description: "看结论是否有实测支撑，误差讨论是否具体。",
      check_items: [checkItem("结论有实测支撑", "BLOCKING", true, "缺支撑则产生 EVIDENCE_MISSING 疑点。"), checkItem("误差原因讨论", "MAJOR", false)],
    }),
    dimension("presentation", "报告规范", "15.00", v2Total, {
      sort_order: 2,
      description: "图表单位、图注与结论表达。",
      check_items: [checkItem("图表单位与图注", "MINOR", true)],
    }),
    dimension("data_tool", "仿真与数据处理", "20.00", v2Total, {
      sort_order: 3,
      description: "仿真参数与数据处理脚本是否可复现。",
      check_items: [checkItem("仿真条件与截图可复现", "MAJOR", true)],
    }),
  ];
  RUBRICS.set(nextRubricId + 1, {
    rubric: {
      id: nextRubricId + 1,
      name: "RC 电路报告量规",
      description: "数据 / 分析 / 搭建三段式评分，维度满分即权重占比。",
      experiment_id: 5,
      course_id: null,
      owner_id: 2001,
      status: "ACTIVE",
      created_at: FIXED_NOW,
      updated_at: FIXED_NOW,
    },
    versions: [
      {
        id: ++nextVersionId,
        version: 1,
        status: "SUPERSEDED",
        total_score: "100.00",
        confirmed_by: 2001,
        confirmed_at: FIXED_NOW,
        dimensions: [
          dimension("data", "数据完整性", "40.00", "100.00", { sort_order: 0 }),
          dimension("analysis", "结果分析", "60.00", "100.00", { sort_order: 1 }),
        ],
      },
      {
        id: ++nextVersionId,
        version: 2,
        status: "ACTIVE",
        total_score: v2Total,
        confirmed_by: 2001,
        confirmed_at: FIXED_NOW,
        dimensions: activeDims,
      },
      {
        id: ++nextVersionId,
        version: 3,
        status: "DRAFT",
        total_score: v2Total,
        confirmed_by: null,
        confirmed_at: null,
        dimensions: v3Dims,
      },
    ],
  });
  nextRubricId += 1;

  // 402：实验 9（#26 草案实验）只有一版 DRAFT——无生效版本，评阅受理该报 NO_ACTIVE_VERSION。
  RUBRICS.set(nextRubricId + 1, {
    rubric: {
      id: nextRubricId + 1,
      name: "有源滤波器设计量规",
      description: "按默认五维起步，教师可裁维度调权重。",
      experiment_id: 9,
      course_id: null,
      owner_id: 2001,
      status: "ACTIVE",
      created_at: FIXED_NOW,
      updated_at: FIXED_NOW,
    },
    versions: [
      {
        id: ++nextVersionId,
        version: 1,
        status: "DRAFT",
        total_score: "100.00",
        confirmed_by: null,
        confirmed_at: null,
        dimensions: DEFAULT_RUBRIC_DIMENSIONS.map((d, i) =>
          dimension(d.key, d.name, String(d.weight_percent), "100.00", {
            sort_order: i,
            description: d.description ?? null,
          }),
        ),
      },
    ],
  });
  nextRubricId += 1;

  // 403：归档示例，列表默认过滤掉。
  RUBRICS.set(nextRubricId + 1, {
    rubric: {
      id: nextRubricId + 1,
      name: "旧版模电综合量规",
      description: "已被新课量规替代，保留供历史结果追溯。",
      experiment_id: null,
      course_id: 7,
      owner_id: 2001,
      status: "ARCHIVED",
      created_at: FIXED_NOW,
      updated_at: FIXED_NOW,
    },
    versions: [
      {
        id: ++nextVersionId,
        version: 1,
        status: "SUPERSEDED",
        total_score: "100.00",
        confirmed_by: 2001,
        confirmed_at: FIXED_NOW,
        dimensions: DEFAULT_RUBRIC_DIMENSIONS.map((d, i) =>
          dimension(d.key, d.name, String(d.weight_percent), "100.00", { sort_order: i }),
        ),
      },
    ],
  });
  nextRubricId += 1;
}

seed();

function teacherOnly(request: Request) {
  const identity = identityFromToken(request.headers.get("Authorization"));
  if (!identity) return fail(401, "AUTH_UNAUTHORIZED", "缺少或无效的访问令牌");
  if (identity.role !== "TEACHER") return fail(403, "AUTH_FORBIDDEN", "仅教师可管理量规");
  return null;
}

function toVersionRead(record: RubricRecord, v: VersionRecord): RubricVersionRead {
  return {
    id: v.id,
    rubric_id: record.rubric.id,
    version: v.version,
    status: v.status,
    total_score: v.total_score,
    confirmed_by: v.confirmed_by,
    confirmed_at: v.confirmed_at,
  };
}

function toVersionDetail(record: RubricRecord, v: VersionRecord): RubricVersionDetailRead {
  return { ...toVersionRead(record, v), dimensions: v.dimensions.map((d) => ({ ...d, check_items: [...(d.check_items ?? [])] })) };
}

/**
 * 权重与 key 校验，口径同后端 `_validate_weights`：
 * key 重复 400 DIMENSION_DUPLICATE；无启用维度或启用权重和 != 100 400 WEIGHT_INVALID。
 */
function validateDimensions(dims: RubricDimensionInput[]): ReturnType<typeof fail> | null {
  const keys = dims.map((d) => d.key);
  const dup = [...new Set(keys.filter((k, i) => keys.indexOf(k) !== i))].sort();
  if (dup.length) {
    return fail(400, "AI_RUBRIC_DIMENSION_DUPLICATE", "维度 key 在同一版本内必须唯一", { duplicate_keys: dup });
  }
  const enabled = dims.filter((d) => d.enabled);
  if (!enabled.length) return fail(400, "AI_RUBRIC_WEIGHT_INVALID", "至少需要一个启用维度");
  const sum = enabled.reduce((acc, d) => acc + Number(d.weight_percent), 0);
  if (Math.abs(sum - 100) > 0.005) {
    return fail(400, "AI_RUBRIC_WEIGHT_INVALID", `启用维度权重之和必须为 100，当前为 ${money(sum)}`, { weight_sum: money(sum) });
  }
  return null;
}

function buildDimensions(totalScore: string, dims: RubricDimensionInput[]): RubricDimensionRead[] {
  return dims.map((d, i) => {
    nextDimId += 1;
    const weight = money(Number(d.weight_percent));
    const max = d.max_score !== null && d.max_score !== undefined
      ? money(Number(d.max_score))
      : d.enabled
        ? money((Number(totalScore) * Number(d.weight_percent)) / 100)
        : null;
    return {
      id: nextDimId,
      key: d.key,
      name: d.name,
      description: d.description ?? null,
      weight_percent: weight,
      max_score: max,
      enabled: d.enabled,
      sort_order: d.sort_order ?? i,
      check_items: (d.check_items ?? []).map((c, ci) => {
        nextItemId += 1;
        return {
          id: nextItemId,
          name: c.name,
          description: c.description ?? null,
          severity: c.severity ?? "MINOR",
          required: c.required ?? true,
          sort_order: c.sort_order ?? ci,
        };
      }),
    };
  });
}

function findRubric(rubricId: number): RubricRecord | null {
  return RUBRICS.get(rubricId) ?? null;
}

export const rubricsHandlers = [
  http.get(`${API_BASE_URL}/ai-reviews/rubrics`, ({ request }) => {
    const denied = teacherOnly(request);
    if (denied) return denied;
    const url = new URL(request.url);
    const experimentId = url.searchParams.get("experiment_id");
    const courseId = url.searchParams.get("course_id");
    const statusFilter = url.searchParams.get("status");
    const page = Number(url.searchParams.get("page") ?? "1");
    const pageSize = Number(url.searchParams.get("page_size") ?? "20");
    let rows = [...RUBRICS.values()];
    if (experimentId) rows = rows.filter((r) => r.rubric.experiment_id === Number(experimentId));
    if (courseId) rows = rows.filter((r) => r.rubric.course_id === Number(courseId));
    if (statusFilter) rows = rows.filter((r) => r.rubric.status === statusFilter);
    rows.sort((a, b) => a.rubric.id - b.rubric.id);
    const start = (Math.max(1, page) - 1) * pageSize;
    return ok({ items: rows.slice(start, start + pageSize).map((r) => r.rubric), total: rows.length, page, page_size: pageSize });
  }),

  http.post(`${API_BASE_URL}/ai-reviews/rubrics`, async ({ request }) => {
    const denied = teacherOnly(request);
    if (denied) return denied;
    const body = (await request.json()) as components["schemas"]["CreateRubricRequest"];
    const first = body.first_version;
    const total = first?.total_score !== undefined && first?.total_score !== null ? money(Number(first.total_score)) : "100.00";
    const dims = first?.dimensions ?? DEFAULT_RUBRIC_DIMENSIONS;
    const invalid = validateDimensions(dims);
    if (invalid) return invalid;
    nextRubricId += 1;
    const id = nextRubricId;
    const record: RubricRecord = {
      rubric: {
        id,
        name: body.name,
        description: body.description ?? null,
        experiment_id: body.experiment_id ?? null,
        course_id: body.course_id ?? null,
        owner_id: 2001,
        status: "ACTIVE",
        created_at: FIXED_NOW,
        updated_at: FIXED_NOW,
      },
      versions: [
        { id: ++nextVersionId, version: 1, status: "DRAFT", total_score: total, confirmed_by: null, confirmed_at: null, dimensions: buildDimensions(total, dims) },
      ],
    };
    RUBRICS.set(id, record);
    return ok(record.rubric, 201);
  }),

  http.get(`${API_BASE_URL}/ai-reviews/rubrics/:rubricId`, ({ request, params }) => {
    const denied = teacherOnly(request);
    if (denied) return denied;
    const record = findRubric(Number(params.rubricId));
    if (!record) return fail(404, "AI_RUBRIC_NOT_FOUND", "量规不存在或无权访问");
    return ok(record.rubric);
  }),

  http.put(`${API_BASE_URL}/ai-reviews/rubrics/:rubricId`, async ({ request, params }) => {
    const denied = teacherOnly(request);
    if (denied) return denied;
    const record = findRubric(Number(params.rubricId));
    if (!record) return fail(404, "AI_RUBRIC_NOT_FOUND", "量规不存在或无权访问");
    const body = (await request.json()) as components["schemas"]["UpdateRubricRequest"];
    record.rubric = {
      ...record.rubric,
      name: body.name,
      description: body.description ?? record.rubric.description,
      status: body.status ?? record.rubric.status,
      updated_at: FIXED_NOW,
    };
    return ok(record.rubric);
  }),

  http.delete(`${API_BASE_URL}/ai-reviews/rubrics/:rubricId`, ({ request, params }) => {
    const denied = teacherOnly(request);
    if (denied) return denied;
    const record = findRubric(Number(params.rubricId));
    if (!record) return fail(404, "AI_RUBRIC_NOT_FOUND", "量规不存在或无权访问");
    record.rubric = { ...record.rubric, status: "ARCHIVED", updated_at: FIXED_NOW };
    return noContent();
  }),

  http.get(`${API_BASE_URL}/ai-reviews/rubrics/:rubricId/versions`, ({ request, params }) => {
    const denied = teacherOnly(request);
    if (denied) return denied;
    const record = findRubric(Number(params.rubricId));
    if (!record) return fail(404, "AI_RUBRIC_NOT_FOUND", "量规不存在或无权访问");
    return ok([...record.versions].sort((a, b) => b.version - a.version).map((v) => toVersionRead(record, v)));
  }),

  http.post(`${API_BASE_URL}/ai-reviews/rubrics/:rubricId/versions`, async ({ request, params }) => {
    const denied = teacherOnly(request);
    if (denied) return denied;
    const record = findRubric(Number(params.rubricId));
    if (!record) return fail(404, "AI_RUBRIC_NOT_FOUND", "量规不存在或无权访问");
    const body = (await request.json()) as components["schemas"]["RubricVersionInput"];
    const total = body.total_score !== undefined && body.total_score !== null ? money(Number(body.total_score)) : "100.00";
    let dims: RubricDimensionInput[];
    if (body.dimensions === undefined || body.dimensions === null) {
      const latest = record.versions.reduce((a, b) => (b.version > a.version ? b : a), record.versions[0]);
      dims = latest.dimensions.map((d) => ({
        key: d.key,
        name: d.name,
        description: d.description,
        weight_percent: d.weight_percent,
        max_score: d.max_score,
        enabled: d.enabled,
        sort_order: d.sort_order,
        check_items: (d.check_items ?? []).map((c) => ({
          name: c.name,
          description: c.description,
          severity: c.severity,
          required: c.required,
          sort_order: c.sort_order,
        })),
      }));
    } else {
      dims = body.dimensions;
    }
    const invalid = validateDimensions(dims);
    if (invalid) return invalid;
    const nextVersion = record.versions.reduce((max, v) => Math.max(max, v.version), 0) + 1;
    const created: VersionRecord = {
      id: ++nextVersionId,
      version: nextVersion,
      status: "DRAFT",
      total_score: total,
      confirmed_by: null,
      confirmed_at: null,
      dimensions: buildDimensions(total, dims),
    };
    record.versions.push(created);
    return ok(toVersionDetail(record, created), 201);
  }),

  http.get(`${API_BASE_URL}/ai-reviews/rubrics/:rubricId/versions/:version`, ({ request, params }) => {
    const denied = teacherOnly(request);
    if (denied) return denied;
    const record = findRubric(Number(params.rubricId));
    if (!record) return fail(404, "AI_RUBRIC_NOT_FOUND", "量规不存在或无权访问");
    const v = record.versions.find((item) => item.version === Number(params.version));
    if (!v) return fail(404, "AI_RUBRIC_VERSION_NOT_FOUND", "量规版本不存在");
    return ok(toVersionDetail(record, v));
  }),

  http.post(`${API_BASE_URL}/ai-reviews/rubrics/:rubricId/versions/:version/confirm`, ({ request, params }) => {
    const denied = teacherOnly(request);
    if (denied) return denied;
    const record = findRubric(Number(params.rubricId));
    if (!record) return fail(404, "AI_RUBRIC_NOT_FOUND", "量规不存在或无权访问");
    const v = record.versions.find((item) => item.version === Number(params.version));
    if (!v) return fail(404, "AI_RUBRIC_VERSION_NOT_FOUND", "量规版本不存在");
    if (v.status !== "DRAFT") {
      return fail(409, "AI_RUBRIC_VERSION_IMMUTABLE", "只有草案版本可以被确认", {
        rubric_id: record.rubric.id,
        version: v.version,
        status: v.status,
      });
    }
    for (const old of record.versions) {
      if (old.status === "ACTIVE") old.status = "SUPERSEDED";
    }
    v.status = "ACTIVE";
    v.confirmed_by = 2001;
    v.confirmed_at = FIXED_NOW;
    return ok(toVersionRead(record, v));
  }),
];

/** 供 #29 评阅受理 mock：实验是否有生效量规版本（无则按 errors.py 登记报 409 NO_ACTIVE_VERSION）。 */
export function experimentHasActiveRubricVersion(experimentId: number): boolean {
  for (const record of RUBRICS.values()) {
    if (record.rubric.experiment_id !== experimentId) continue;
    if (record.versions.some((v) => v.status === "ACTIVE")) return true;
  }
  return false;
}

export interface ActiveRubricSnapshot {
  rubricId: number;
  versionId: number;
  version: number;
  totalScore: string;
  dimensions: RubricDimensionRead[];
}

/** 供 #29 批阅 mock 钉维度：AI 结果与建议分都按生效版本的维度集成立，id 不硬编码。 */
export function activeRubricForExperiment(experimentId: number): ActiveRubricSnapshot | null {
  for (const record of RUBRICS.values()) {
    if (record.rubric.experiment_id !== experimentId) continue;
    const v = record.versions.find((item) => item.status === "ACTIVE");
    if (!v) continue;
    return {
      rubricId: record.rubric.id,
      versionId: v.id,
      version: v.version,
      totalScore: v.total_score,
      dimensions: v.dimensions ?? [],
    };
  }
  return null;
}

/** 闸门 rubric_version_stale：钉住的版本被改版取代后不再 ACTIVE。 */
export function rubricVersionStatus(versionId: number): string | null {
  for (const record of RUBRICS.values()) {
    const v = record.versions.find((item) => item.id === versionId);
    if (v) return v.status;
  }
  return null;
}
