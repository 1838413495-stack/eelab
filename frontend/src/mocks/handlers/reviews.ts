import { http } from "msw";
import { API_BASE_URL } from "@/api/config";
import { fail, ok } from "@/mocks/envelope";
import { identityFromToken } from "@/mocks/handlers/auth";
import { queueReports, setReportStatus, studentNameById } from "@/mocks/handlers/reports";
import { activeRubricForExperiment, rubricVersionStatus } from "@/mocks/handlers/rubrics";

/**
 * 批阅工作台 mock（issue #29），规则逐条镜像 `backend/app/modules/review/service.py`：
 * 队列 = AWAITING_REVIEW 且有 AI 结果的报告（没结果的留在 #28 名单）；
 * 维度分是全量 PUT 两段式校验（先验全部再写）；确认闸门 reason 词表与 409 码一致；
 * 确认/发布直接回写 reports 同一张账，不复制第二份状态。
 *
 * 故事线钉在实验 5（量规 401 v2：data 30 / analysis 40 / circuit 30）：
 * 307 结果钉 v1、报告已重交 v2（stale）+ 高危数据矛盾 + 已有 IN_PROGRESS 会话；
 * 308 分析维度 NEEDS_HUMAN_REVIEW（建议分 null）+ 中危疑点；309 干净可确认。
 */

const FIXED_NOW = "2026-11-13T18:00:00.000Z";

function money(value: number): string {
  return (Math.round((value + Number.EPSILON) * 100) / 100).toFixed(2);
}

/** 码点偏移：证据锚点与后端 parsing 同口径，用 Array.from 而不是 UTF-16 下标。 */
function cpOffsets(text: string, sub: string): [number, number] {
  const chars = Array.from(text);
  const target = Array.from(sub);
  const start = chars.findIndex((_, i) => target.every((t, j) => chars[i + j] === t));
  if (start < 0) return [0, chars.length];
  return [start, start + target.length];
}

type Verdict = "SUGGEST" | "NEEDS_HUMAN_REVIEW";

interface MockScore {
  dimension_id: number;
  score: string | null;
  confidence: string | null;
  verdict: Verdict;
  rationale: string | null;
  evidence_ids: number[];
  uncertainty_ids: number[];
}

interface MockEvidence {
  id: number;
  result_id: number;
  dimension_id: number | null;
  source: "REPORT" | "MATERIAL";
  kind: "TEXT" | "FORMULA" | "TABLE" | "CODE" | "IMAGE";
  report_version: number | null;
  section_key: string | null;
  file_id: number | null;
  page: number | null;
  start_offset: number | null;
  end_offset: number | null;
  locator: Record<string, unknown> | null;
  excerpt: string | null;
  confidence: string | null;
  created_at: string;
}

interface MockUncertainty {
  id: number;
  result_id: number;
  dimension_id: number | null;
  evidence_id: number | null;
  code: string;
  reason: string;
  severity: "LOW" | "MEDIUM" | "HIGH";
  status: "UNRESOLVED" | "ACCEPTED" | "OVERRIDDEN";
  resolved_by: number | null;
  resolved_at: string | null;
  created_at: string;
}

interface MockResult {
  result_id: number;
  job_id: number;
  report_id: number;
  report_version: number;
  rubric_version_id: number;
  status: "PENDING_REVIEW" | "REVIEWED" | "SUPERSEDED";
  suggested_total_score: string | null;
  overall_confidence: string | null;
  summary: string | null;
  scores: MockScore[];
  evidences: MockEvidence[];
  uncertainties: MockUncertainty[];
  verification: Record<string, unknown> | null;
  partial_failures: string[];
  created_at: string;
}

interface ScoreRow {
  score: string;
  reason: string | null;
  changed_at: string;
}

interface MockSession {
  review_id: number;
  report_id: number;
  experiment_id: number;
  reviewer_id: number;
  ai_result_id: number;
  mode: "FULL" | "FOCUS";
  status: "IN_PROGRESS" | "CONFIRMED";
  total_score: string | null;
  note: string | null;
  started_at: string;
  confirmed_at: string | null;
  scoreRows: Map<number, ScoreRow>;
}

interface MockComment {
  id: number;
  review_id: number;
  author_id: number;
  dimension_id: number | null;
  section_key: string | null;
  content: string;
  visibility: "TEACHER_ONLY" | "STUDENT";
  created_at: string;
}

interface MockBatchItem {
  report_id: number;
  student_id: number;
  rubric_version_id: number;
  total_score: string;
}

interface MockBatch {
  id: number;
  experiment_id: number;
  class_id: number | null;
  publisher_id: number;
  status: "DRAFT" | "PUBLISHED" | "REVOKED";
  note: string | null;
  total_count: number;
  created_at: string;
  published_at: string | null;
  revoked_at: string | null;
  items: MockBatchItem[];
}

const results = new Map<number, MockResult>();
const sessions = new Map<number, MockSession>();
const comments: MockComment[] = [];
const batches = new Map<number, MockBatch>();
const batchByIdemKey = new Map<string, number>();
let nextReviewId = 6000;
let nextCommentId = 6100;
let nextBatchId = 7100;

function registerResult(result: MockResult): void {
  results.set(result.result_id, result);
}

/* ———————————————— 种子数据（维度 id 取生效量规，不硬编码） ———————————————— */

const rubric = activeRubricForExperiment(5);
if (rubric && rubric.dimensions.length >= 3) {
  const [dData, dAnalysis, dCircuit] = rubric.dimensions;

  // —— 307：钉 v1 的过期结果 + 高危数据矛盾（正文"与理论一致" vs 10kHz 点 8.9）——
  const b307DataText = "Rb=240kΩ 时测得 ICQ=2.4mA，增益实测约 10 倍，与理论值一致。";
  const e307Text: MockEvidence = {
    id: 5111, result_id: 5101, dimension_id: dData.id, source: "REPORT", kind: "TEXT",
    report_version: 1, section_key: "data", file_id: null, page: null,
    start_offset: cpOffsets(b307DataText, "增益实测约 10 倍")[0],
    end_offset: cpOffsets(b307DataText, "增益实测约 10 倍")[1],
    locator: { block_id: "b307-data-text" },
    excerpt: "增益实测约 10 倍，与理论值一致",
    confidence: "0.92", created_at: FIXED_NOW,
  };
  const e307CellLow: MockEvidence = {
    id: 5112, result_id: 5101, dimension_id: dData.id, source: "REPORT", kind: "TABLE",
    report_version: 1, section_key: "data", file_id: null, page: null,
    start_offset: null, end_offset: null,
    locator: { block_id: "b307-data-table", row: 2, column: 1, header: "增益实测" },
    excerpt: "8.9", confidence: "0.95", created_at: FIXED_NOW,
  };
  const e307CellTheo: MockEvidence = {
    id: 5113, result_id: 5101, dimension_id: dData.id, source: "REPORT", kind: "TABLE",
    report_version: 1, section_key: "data", file_id: null, page: null,
    start_offset: null, end_offset: null,
    locator: { block_id: "b307-data-table", row: 2, column: 2, header: "增益理论" },
    excerpt: "10.0", confidence: "0.95", created_at: FIXED_NOW,
  };
  const e307Code: MockEvidence = {
    id: 5114, result_id: 5101, dimension_id: dData.id, source: "REPORT", kind: "CODE",
    report_version: 1, section_key: "analysis", file_id: null, page: null,
    start_offset: null, end_offset: null,
    locator: { block_id: "b307-code", line_from: 3, line_to: 3 },
    excerpt: "gain = np.array([9.8, 9.6, 8.9])", confidence: "0.90", created_at: FIXED_NOW,
  };
  const e307Image: MockEvidence = {
    id: 5115, result_id: 5101, dimension_id: dCircuit.id, source: "REPORT", kind: "IMAGE",
    report_version: 1, section_key: "data", file_id: 9001, page: null,
    start_offset: null, end_offset: null,
    locator: { x: 0.62, y: 0.55, w: 0.3, h: 0.32 },
    excerpt: "仿真截图右下读数区", confidence: "0.55", created_at: FIXED_NOW,
  };
  const e307Guide: MockEvidence = {
    id: 5116, result_id: 5101, dimension_id: dAnalysis.id, source: "MATERIAL", kind: "TEXT",
    report_version: null, section_key: null, file_id: 9002, page: 3,
    start_offset: null, end_offset: null,
    locator: { page: 3 },
    excerpt: "给出增益与理论偏差超过 5% 的频点并分析原因。", confidence: "0.88", created_at: FIXED_NOW,
  };
  const u307High: MockUncertainty = {
    id: 5151, result_id: 5101, dimension_id: dData.id, evidence_id: 5112,
    code: "DATA_CONTRADICTION",
    reason: "正文声称与理论一致，但 10kHz 点实测 8.9，偏差 11% 超出 5% 容差。",
    severity: "HIGH", status: "UNRESOLVED", resolved_by: null, resolved_at: null, created_at: FIXED_NOW,
  };
  const u307Low: MockUncertainty = {
    id: 5152, result_id: 5101, dimension_id: dCircuit.id, evidence_id: 5115,
    code: "UNREADABLE_IMAGE", reason: "截图右下读数区反光，人工核对已采信。",
    severity: "LOW", status: "ACCEPTED", resolved_by: 2001, resolved_at: FIXED_NOW, created_at: FIXED_NOW,
  };
  // 已改判走 processing 并留处置人/时间：教师否定 AI 判断本身也要可追（#41 规范 3.3）。
  const u307Overridden: MockUncertainty = {
    id: 5153, result_id: 5101, dimension_id: dAnalysis.id, evidence_id: 5116,
    code: "CRITERIA_AMBIGUOUS", reason: "量规按面包板搭建写，这份用仿真平台完成，AI 判为不符。",
    severity: "MEDIUM", status: "OVERRIDDEN", resolved_by: 2001, resolved_at: FIXED_NOW, created_at: FIXED_NOW,
  };
  registerResult({
    result_id: 5101, job_id: 9501, report_id: 307, report_version: 1,
    rubric_version_id: rubric.versionId, status: "PENDING_REVIEW",
    suggested_total_score: money((26 / Number(dData.max_score) * 30 + 30 / 40 * 40 + 18 / 30 * 30) * Number(rubric.totalScore) / 100),
    overall_confidence: "0.79",
    summary: "数据面存在正文与表格的矛盾点；分析对高频衰减的解释成立；搭建证据来自仿真截图。",
    scores: [
      { dimension_id: dData.id, score: "26.00", confidence: "0.90", verdict: "SUGGEST", rationale: "数据表覆盖三个频点，但一处正文断言与表格不符。", evidence_ids: [5111, 5112, 5113, 5114], uncertainty_ids: [5151] },
      { dimension_id: dAnalysis.id, score: "30.00", confidence: "0.72", verdict: "SUGGEST", rationale: "高频衰减解释与极间电容原理一致。", evidence_ids: [5116], uncertainty_ids: [5153] },
      { dimension_id: dCircuit.id, score: "18.00", confidence: "0.80", verdict: "SUGGEST", rationale: "截图可辨认但局部反光。", evidence_ids: [5115], uncertainty_ids: [5152] },
    ],
    evidences: [e307Text, e307CellLow, e307CellTheo, e307Code, e307Image, e307Guide],
    uncertainties: [u307High, u307Low, u307Overridden],
    verification: {
      items: [
        {
          target_key: "midband_gain", measurement_key: "gain_10k", verdict: "OUT_OF_TOLERANCE",
          theoretical_value: 10.0, theoretical_unit: "倍", measured_value: 8.9, measured_unit: "倍",
          absolute_error: 1.1, relative_error_percent: 11.0, tolerance_percent: 5.0,
          topology_used: null, message: "10kHz 点偏差 11%，超出容差 5%。",
          anchors: [],
        },
      ],
      uncertainties: [],
      matched_count: 0, within_tolerance_count: 0, out_of_tolerance_count: 1,
      contradiction_count: 0, needs_review_count: 0,
    },
    partial_failures: [], created_at: FIXED_NOW,
  });

  // 307 的既有 IN_PROGRESS 会话（演示断点续批 + 一条改分记录）。
  const s307: MockSession = {
    review_id: ++nextReviewId, report_id: 307, experiment_id: 5, reviewer_id: 2001,
    ai_result_id: 5101, mode: "FULL", status: "IN_PROGRESS", total_score: null,
    note: null, started_at: FIXED_NOW, confirmed_at: null,
    scoreRows: new Map([[dData.id, { score: "24.00", reason: "10kHz 点矛盾按低值计，待学生澄清。", changed_at: FIXED_NOW }]]),
  };
  sessions.set(s307.review_id, s307);
  comments.push({
    id: ++nextCommentId, review_id: s307.review_id, author_id: 2001,
    dimension_id: dData.id, section_key: "data",
    content: "重交版只改了 10kHz 行，证据仍是第 1 版正文——先让学生说明。",
    visibility: "TEACHER_ONLY", created_at: FIXED_NOW,
  });

  // —— 308：分析维度 NHR（建议分 null）+ 中危把握不足 ——
  const b308DataText = "Rb=200kΩ：IBQ=52μA，ICQ=2.8mA，UCEQ=5.6V，Av=-84（约 38.5dB）。";
  const b308AnalysisText = "输出波形未见失真，增益大致符合预期。";
  const e308Data: MockEvidence = {
    id: 5211, result_id: 5201, dimension_id: dData.id, source: "REPORT", kind: "TEXT",
    report_version: 2, section_key: "data", file_id: null, page: null,
    start_offset: cpOffsets(b308DataText, "ICQ=2.8mA")[0],
    end_offset: cpOffsets(b308DataText, "Av=-84（约 38.5dB）")[1],
    locator: { block_id: "b308-data" },
    excerpt: "ICQ=2.8mA，UCEQ=5.6V，Av=-84（约 38.5dB）", confidence: "0.88", created_at: FIXED_NOW,
  };
  const e308Formula: MockEvidence = {
    id: 5212, result_id: 5201, dimension_id: dData.id, source: "REPORT", kind: "FORMULA",
    report_version: 2, section_key: "data", file_id: null, page: null,
    start_offset: null, end_offset: null,
    locator: { block_id: "b308-formula" },
    excerpt: "A_v ≈ -β·Rc/rbe", confidence: "0.90", created_at: FIXED_NOW,
  };
  const e308Analysis: MockEvidence = {
    id: 5213, result_id: 5201, dimension_id: dAnalysis.id, source: "REPORT", kind: "TEXT",
    report_version: 2, section_key: "analysis", file_id: null, page: null,
    start_offset: 0, end_offset: Array.from(b308AnalysisText).length,
    locator: { block_id: "b308-analysis" },
    excerpt: b308AnalysisText, confidence: "0.40", created_at: FIXED_NOW,
  };
  const e308Guide: MockEvidence = {
    id: 5214, result_id: 5201, dimension_id: dAnalysis.id, source: "MATERIAL", kind: "TEXT",
    report_version: null, section_key: null, file_id: 9002, page: 2,
    start_offset: null, end_offset: null,
    locator: { page: 2 },
    excerpt: "思考题：估算 rbe 并与实测增益对比。", confidence: "0.86", created_at: FIXED_NOW,
  };
  const u308Medium: MockUncertainty = {
    id: 5251, result_id: 5201, dimension_id: dAnalysis.id, evidence_id: 5213,
    code: "LOW_CONFIDENCE", reason: "“大致符合预期”无法量化核验，把握不足，交人工判断。",
    severity: "MEDIUM", status: "UNRESOLVED", resolved_by: null, resolved_at: null, created_at: FIXED_NOW,
  };
  const u308Low: MockUncertainty = {
    id: 5252, result_id: 5201, dimension_id: dData.id, evidence_id: 5211,
    code: "SECTION_MISSING", reason: "缺少 UCE 波形截图，仅有文字记录。",
    severity: "LOW", status: "UNRESOLVED", resolved_by: null, resolved_at: null, created_at: FIXED_NOW,
  };
  registerResult({
    result_id: 5201, job_id: 9502, report_id: 308, report_version: 2,
    rubric_version_id: rubric.versionId, status: "PENDING_REVIEW",
    suggested_total_score: null,
    overall_confidence: "0.62",
    summary: "数据记录完整；分析结论缺量化支撑，建议人工判断。",
    scores: [
      { dimension_id: dData.id, score: "24.00", confidence: "0.88", verdict: "SUGGEST", rationale: "静态点与增益数据齐且自洽。", evidence_ids: [5211, 5212], uncertainty_ids: [5252] },
      { dimension_id: dAnalysis.id, score: null, confidence: "0.40", verdict: "NEEDS_HUMAN_REVIEW", rationale: "结论缺少逐点误差支撑，需人工判断。", evidence_ids: [5213, 5214], uncertainty_ids: [5251] },
      { dimension_id: dCircuit.id, score: "21.00", confidence: "0.85", verdict: "SUGGEST", rationale: "无搭建截图，按数据可重复性给中间档。", evidence_ids: [], uncertainty_ids: [] },
    ],
    evidences: [e308Data, e308Formula, e308Analysis, e308Guide],
    uncertainties: [u308Medium, u308Low],
    verification: null, partial_failures: [], created_at: FIXED_NOW,
  });

  // —— 309：干净可确认（FULL only，FOCUS 视图应过滤掉）——
  const b309DataText = "Rb=240kΩ：IBQ=48μA，ICQ=2.4mA，Av=-95；上限频率约 120kHz。";
  const e309Text: MockEvidence = {
    id: 5311, result_id: 5301, dimension_id: dData.id, source: "REPORT", kind: "TEXT",
    report_version: 2, section_key: "data", file_id: null, page: null,
    start_offset: cpOffsets(b309DataText, "Av=-95")[0],
    end_offset: cpOffsets(b309DataText, "上限频率约 120kHz")[1],
    locator: { block_id: "b309-data" },
    excerpt: "Av=-95；上限频率约 120kHz", confidence: "0.92", created_at: FIXED_NOW,
  };
  const e309Cell: MockEvidence = {
    id: 5312, result_id: 5301, dimension_id: dData.id, source: "REPORT", kind: "TABLE",
    report_version: 2, section_key: "data", file_id: null, page: null,
    start_offset: null, end_offset: null,
    locator: { block_id: "b309-table", row: 1, column: 1, header: "Av 实测" },
    excerpt: "-95", confidence: "0.94", created_at: FIXED_NOW,
  };
  const e309Formula: MockEvidence = {
    id: 5313, result_id: 5301, dimension_id: dAnalysis.id, source: "REPORT", kind: "FORMULA",
    report_version: 2, section_key: "principle", file_id: null, page: null,
    start_offset: null, end_offset: null,
    locator: { block_id: "b309-formula" },
    excerpt: "A_v ≈ -Rc/rbe", confidence: "0.90", created_at: FIXED_NOW,
  };
  const e309Code: MockEvidence = {
    id: 5314, result_id: 5301, dimension_id: dAnalysis.id, source: "REPORT", kind: "CODE",
    report_version: 2, section_key: "analysis", file_id: null, page: null,
    start_offset: null, end_offset: null,
    locator: { block_id: "b309-code", line_from: 4, line_to: 5 },
    excerpt: "err = [abs(a - t) / abs(t) for a, t in zip(av, theory)]", confidence: "0.88", created_at: FIXED_NOW,
  };
  registerResult({
    result_id: 5301, job_id: 9503, report_id: 309, report_version: 2,
    rubric_version_id: rubric.versionId, status: "PENDING_REVIEW",
    suggested_total_score: money(28 + 34 + 27),
    overall_confidence: "0.90",
    summary: "三组增益与理论偏差均小于 2%，证据链完整，可快速确认。",
    scores: [
      { dimension_id: dData.id, score: "28.00", confidence: "0.92", verdict: "SUGGEST", rationale: "数据表与正文数值一致。", evidence_ids: [5311, 5312], uncertainty_ids: [] },
      { dimension_id: dAnalysis.id, score: "34.00", confidence: "0.90", verdict: "SUGGEST", rationale: "偏差计算脚本可复现，结论有量化支撑。", evidence_ids: [5313, 5314], uncertainty_ids: [] },
      { dimension_id: dCircuit.id, score: "27.00", confidence: "0.88", verdict: "SUGGEST", rationale: "参数扫描覆盖三组工作点。", evidence_ids: [], uncertainty_ids: [] },
    ],
    evidences: [e309Text, e309Cell, e309Formula, e309Code],
    uncertainties: [],
    verification: {
      items: [
        {
          target_key: "gain_rb240", measurement_key: "av_rb240", verdict: "WITHIN_TOLERANCE",
          theoretical_value: 96, theoretical_unit: "", measured_value: 95, measured_unit: "",
          absolute_error: 1, relative_error_percent: 1.04, tolerance_percent: 5.0,
          topology_used: null, message: "Rb=240kΩ 增益偏差 1.04%，在容差内。", anchors: [],
        },
      ],
      uncertainties: [],
      matched_count: 0, within_tolerance_count: 1, out_of_tolerance_count: 0,
      contradiction_count: 0, needs_review_count: 0,
    },
    partial_failures: [], created_at: FIXED_NOW,
  });
}

/* ———————————————— 内部读模型 ———————————————— */

function latestResultFor(reportId: number): MockResult | null {
  let best: MockResult | null = null;
  for (const r of results.values()) {
    if (r.report_id !== reportId || r.status === "SUPERSEDED") continue;
    if (!best || r.created_at >= best.created_at) best = r;
  }
  return best;
}

function sessionFor(reportId: number, reviewerId: number): MockSession | null {
  let best: MockSession | null = null;
  for (const s of sessions.values()) {
    if (s.report_id !== reportId || s.reviewer_id !== reviewerId) continue;
    if (!best || s.review_id > best.review_id) best = s;
  }
  return best;
}

function resultOut(r: MockResult) {
  return {
    result_id: r.result_id,
    job_id: r.job_id,
    report_id: r.report_id,
    report_version: r.report_version,
    rubric_version_id: r.rubric_version_id,
    status: r.status,
    suggested_total_score: r.suggested_total_score,
    overall_confidence: r.overall_confidence,
    summary: r.summary,
    scores: r.scores,
    evidences: r.evidences,
    uncertainties: r.uncertainties,
    verification: r.verification,
    partial_failures: r.partial_failures,
    created_at: r.created_at,
  };
}

function sessionOut(s: MockSession) {
  return {
    review_id: s.review_id,
    report_id: s.report_id,
    experiment_id: s.experiment_id,
    reviewer_id: s.reviewer_id,
    ai_result_id: s.ai_result_id,
    mode: s.mode,
    status: s.status,
    total_score: s.total_score,
    note: s.note,
    started_at: s.started_at,
    confirmed_at: s.confirmed_at,
  };
}

type RubricDim = NonNullable<ReturnType<typeof activeRubricForExperiment>>["dimensions"][number];

function enabledDims(): RubricDim[] {
  return rubric ? rubric.dimensions.filter((d) => d.enabled) : [];
}

function dimMax(d: RubricDim, totalScore: string): number {
  if (d.max_score !== null) return Number(d.max_score);
  return Math.round((Number(totalScore) * Number(d.weight_percent)) / 100 + Number.EPSILON) / 100;
}

/** 教师总分镜像（service.py _recompute_total）：Σ(score/max × weight) × total/100。 */
function recomputeTotal(s: MockSession): string {
  if (!rubric) return "0.00";
  const dims = enabledDims();
  let sum = 0;
  for (const d of dims) {
    const row = s.scoreRows.get(d.id);
    const max = dimMax(d, rubric.totalScore);
    if (!row || !max) continue;
    sum += (Number(row.score) / max) * Number(d.weight_percent);
  }
  return money((sum * Number(rubric.totalScore)) / 100);
}

function gateFor(report: { submitted_version: number | null }, result: MockResult, session: MockSession | null) {
  const dims = enabledDims();
  const missing = dims.filter((d) => !session?.scoreRows.has(d.id)).map((d) => d.id);
  const aiResultStale = result.report_version !== report.submitted_version;
  const rubricStale = rubricVersionStatus(result.rubric_version_id) !== "ACTIVE";
  const unresolvedHigh = result.uncertainties.filter(
    (u) => u.status === "UNRESOLVED" && u.severity === "HIGH",
  ).length;
  const reasons: string[] = [];
  if (aiResultStale) reasons.push("ai_result_stale");
  if (rubricStale) reasons.push("rubric_version_stale");
  if (missing.length > 0) reasons.push("missing_dimension_scores");
  if (unresolvedHigh > 0) reasons.push("unresolved_high_uncertainties");
  return {
    ai_result_stale: aiResultStale,
    rubric_version_stale: rubricStale,
    can_confirm: reasons.length === 0,
    missing_dimension_ids: missing,
    reasons,
    unresolved_high_count: unresolvedHigh,
  };
}

function teacherScoresFor(session: MockSession | null, result: MockResult) {
  if (!rubric) return [];
  return enabledDims().map((d) => {
    const ai = result.scores.find((s) => s.dimension_id === d.id) ?? null;
    const row = session?.scoreRows.get(d.id) ?? null;
    const score = row ? row.score : ai?.score ?? null;
    return {
      dimension_id: d.id,
      key: d.key,
      name: d.name,
      max_score: dimMax(d, rubric.totalScore).toFixed(2),
      ai_score: ai?.score ?? null,
      score,
      is_overridden: row !== null && row.score !== (ai?.score ?? null),
      verdict: ai?.verdict ?? null,
    };
  });
}

/**
 * 编辑闸（_require_editable）：无会话 404；本人已确认 409 ALREADY_CONFIRMED；
 * 会话结果被取代 409 AI_RESULT_STALE。返回错误 Response 或会话本体。
 */
function requireEditable(
  reportId: number,
  identity: { role: string; user_id: number },
): { session: MockSession } | { error: Response } {
  const session = sessionFor(reportId, identity.user_id);
  if (!session) {
    return { error: fail(404, "REVIEW_NOT_FOUND", "尚未开始复核会话", { report_id: reportId }) };
  }
  if (session.status === "CONFIRMED") {
    return { error: fail(409, "REVIEW_ALREADY_CONFIRMED", "本会话已确认", { review_id: session.review_id }) };
  }
  const result = results.get(session.ai_result_id);
  if (!result) return { error: fail(404, "REVIEW_AI_RESULT_NOT_FOUND", "AI 结果不存在", { report_id: reportId }) };
  if (result.status === "SUPERSEDED") {
    return { error: fail(409, "REVIEW_AI_RESULT_STALE", "AI 结果已被更新的结果取代", { report_id: reportId, result_id: result.result_id }) };
  }
  return { session };
}

function requireTeacher(request: Request): { role: string; user_id: number } | Response {
  const identity = identityFromToken(request.headers.get("Authorization"));
  if (!identity) return fail(401, "AUTH_UNAUTHORIZED", "缺少或无效的访问令牌");
  if (identity.role !== "TEACHER" && identity.role !== "ADMIN") {
    return fail(403, "AUTH_FORBIDDEN", "没有该操作的权限", { role: identity.role, required: ["TEACHER"] });
  }
  return identity;
}

/* ———————————————— 供 aiReviews mock 复用的读取接口 ———————————————— */

export function aiReviewResultRead(reportId: number, resultId?: number | null) {
  const r = resultId ? results.get(resultId) ?? null : latestResultFor(reportId);
  return r ? resultOut(r) : null;
}

export function aiReviewEvidenceRows(
  reportId: number,
  filter: { report_version?: number | null; dimension_id?: number | null; kind?: string | null },
) {
  const r = latestResultFor(reportId);
  if (!r) return [];
  return r.evidences.filter(
    (e) =>
      (!filter.report_version || e.report_version === filter.report_version) &&
      (!filter.dimension_id || e.dimension_id === filter.dimension_id) &&
      (!filter.kind || e.kind === filter.kind),
  );
}

export function aiReviewUncertaintyRows(
  reportId: number,
  filter: { report_version?: number | null; status?: string | null; severity?: string | null },
) {
  const r = latestResultFor(reportId);
  if (!r) return [];
  return r.uncertainties.filter(
    (u) =>
      (!filter.status || u.status === filter.status) &&
      (!filter.severity || u.severity === filter.severity),
  );
}

/* ———————————————— handlers ———————————————— */

export const reviewsHandlers = [
  http.get(`${API_BASE_URL}/reviews/queue`, ({ request }) => {
    const guard = requireTeacher(request);
    if (guard instanceof Response) return guard;
    const url = new URL(request.url);
    const experimentId = Number(url.searchParams.get("experiment_id"));
    if (!Number.isInteger(experimentId) || experimentId <= 0) {
      return fail(422, "COMMON_VALIDATION_ERROR", "experiment_id 必填", {
        fields: [{ field: "experiment_id", message: "队列按实验任务组织，缺任务无从排批", type: "missing" }],
      });
    }
    const mode = url.searchParams.get("mode") === "FOCUS" ? "FOCUS" : "FULL";
    const page = Number(url.searchParams.get("page") ?? 1);
    const pageSize = Number(url.searchParams.get("page_size") ?? 20);

    const rows = queueReports()
      .filter((r) => r.status === "AWAITING_REVIEW" && r.experiment_id === experimentId)
      .map((r) => {
        const result = latestResultFor(r.id);
        if (!result) return null; // 没有 AI 结果的报告不进队列（#28 名单负责催办）
        const nhr = result.scores.filter((s) => s.verdict === "NEEDS_HUMAN_REVIEW").length;
        const high = result.uncertainties.filter((u) => u.status === "UNRESOLVED" && u.severity === "HIGH").length;
        const medium = result.uncertainties.filter((u) => u.status === "UNRESOLVED" && u.severity === "MEDIUM").length;
        if (mode === "FOCUS" && high + medium + nhr === 0) return null;
        const session = sessionFor(r.id, guard.user_id);
        return {
          report_id: r.id,
          experiment_id: r.experiment_id,
          student_id: r.student_id,
          student_name: studentNameById(r.student_id),
          submitted_version: r.submitted_version ?? 0,
          report_status: r.status,
          review_id: session?.review_id ?? null,
          review_status: session?.status ?? null,
          ai_result_id: result.result_id,
          suggested_total_score: result.suggested_total_score,
          needs_human_review_count: nhr,
          unresolved_high_count: high,
          unresolved_medium_count: medium,
        };
      })
      .filter((row): row is NonNullable<typeof row> => row !== null)
      .sort((a, b) => a.report_id - b.report_id);

    return ok({
      items: rows.slice((page - 1) * pageSize, page * pageSize),
      total: rows.length,
      page,
      page_size: pageSize,
    });
  }),

  http.post(`${API_BASE_URL}/reviews/reports/:reportId/start`, async ({ request, params }) => {
    const guard = requireTeacher(request);
    if (guard instanceof Response) return guard;
    const reportId = Number(params.reportId);
    const report = queueReports().find((r) => r.id === reportId);
    if (!report) return fail(404, "REVIEW_NOT_FOUND", "报告不存在", { report_id: reportId });
    if (report.status !== "AWAITING_REVIEW") {
      return fail(409, "REVIEW_REPORT_NOT_REVIEWABLE", "报告当前状态不可复核", {
        report_id: reportId,
        status: report.status,
      });
    }
    const existing = sessionFor(reportId, guard.user_id);
    if (existing) {
      if (existing.status === "CONFIRMED") {
        return fail(409, "REVIEW_ALREADY_CONFIRMED", "本会话已确认", { review_id: existing.review_id });
      }
      return ok(sessionOut(existing)); // 幂等：同一教师重进拿回原会话
    }
    const result = latestResultFor(reportId);
    if (!result) {
      return fail(404, "REVIEW_AI_RESULT_NOT_FOUND", "该报告还没有 AI 预评结果", { report_id: reportId });
    }
    const body = (await request.json().catch(() => null)) as { mode?: string } | null;
    const mode = body?.mode === "FOCUS" ? "FOCUS" : "FULL";
    const session: MockSession = {
      review_id: ++nextReviewId,
      report_id: reportId,
      experiment_id: report.experiment_id,
      reviewer_id: guard.user_id,
      ai_result_id: result.result_id,
      mode,
      status: "IN_PROGRESS",
      total_score: null,
      note: null,
      started_at: new Date().toISOString(),
      confirmed_at: null,
      scoreRows: new Map(),
    };
    sessions.set(session.review_id, session);
    return ok(sessionOut(session));
  }),

  http.get(`${API_BASE_URL}/reviews/reports/:reportId`, ({ request, params }) => {
    const guard = requireTeacher(request);
    if (guard instanceof Response) return guard;
    const reportId = Number(params.reportId);
    const report = queueReports().find((r) => r.id === reportId);
    if (!report) return fail(404, "REVIEW_NOT_FOUND", "报告不存在", { report_id: reportId });
    const result = latestResultFor(reportId);
    if (!result) return fail(404, "REVIEW_AI_RESULT_NOT_FOUND", "该报告还没有 AI 预评结果", { report_id: reportId });
    const session = sessionFor(reportId, guard.user_id);
    return ok({
      report: {
        report_id: report.id,
        experiment_id: report.experiment_id,
        student_id: report.student_id,
        title: report.title,
        status: report.status,
        submitted_version: report.submitted_version ?? 0,
        submitted_at: report.submitted_at,
      },
      review: session ? sessionOut(session) : null,
      ai_result: resultOut(result),
      teacher_scores: teacherScoresFor(session, result),
      comments: session ? comments.filter((c) => c.review_id === session.review_id) : [],
      gate: gateFor(report, result, session),
    });
  }),

  http.put(`${API_BASE_URL}/reviews/reports/:reportId/dimension-scores`, async ({ request, params }) => {
    const guard = requireTeacher(request);
    if (guard instanceof Response) return guard;
    const reportId = Number(params.reportId);
    const editable = requireEditable(reportId, guard);
    if ("error" in editable) return editable.error;
    const { session } = editable;
    const result = results.get(session.ai_result_id);
    if (!result) return fail(404, "REVIEW_AI_RESULT_NOT_FOUND", "AI 结果不存在", { report_id: reportId });

    const body = (await request.json().catch(() => null)) as {
      scores?: { dimension_id: number; score: number | string; reason?: string | null }[];
    } | null;
    const payload = body?.scores ?? [];
    const dims = enabledDims();
    const dimIds = new Set(dims.map((d) => d.id));
    const unknown = payload.filter((s) => !dimIds.has(s.dimension_id)).map((s) => s.dimension_id);
    if (unknown.length > 0) {
      return fail(400, "REVIEW_DIMENSION_SCORE_INVALID", "存在未知维度", { unknown_dimension_ids: unknown });
    }
    const submitted = new Set(payload.map((s) => s.dimension_id));
    const missing = dims.filter((d) => !submitted.has(d.id)).map((d) => d.id);
    if (missing.length > 0) {
      return fail(400, "REVIEW_DIMENSION_SCORE_INVALID", "维度分未提交完整", { missing_dimension_ids: missing });
    }
    // 两段式：先把全部行验完再落库，不留半个坏批次。
    for (const item of payload) {
      const dim = dims.find((d) => d.id === item.dimension_id);
      const max = dimMax(dim!, rubric?.totalScore ?? "100");
      if (Number(item.score) < 0 || Number(item.score) > max) {
        return fail(400, "REVIEW_DIMENSION_SCORE_INVALID", `维度 ${dim!.key} 的分数超出满分`, {
          dimension_id: dim!.id,
          max_score: max.toFixed(2),
          received: String(item.score),
        });
      }
      const ai = result.scores.find((s) => s.dimension_id === item.dimension_id) ?? null;
      const overridden = ai === null || ai.score === null || Number(item.score) !== Number(ai.score);
      if (overridden && !(item.reason ?? "").trim()) {
        return fail(400, "REVIEW_SCORE_REASON_REQUIRED", "偏离 AI 建议必须写明理由", {
          dimension_id: item.dimension_id,
        });
      }
    }
    for (const item of payload) {
      const next = money(Number(item.score));
      const prev = session.scoreRows.get(item.dimension_id)?.score ?? null;
      if (prev !== next) {
        session.scoreRows.set(item.dimension_id, {
          score: next,
          reason: item.reason?.trim() || null,
          changed_at: new Date().toISOString(),
        });
      }
    }
    session.total_score = recomputeTotal(session);
    return ok(sessionOut(session));
  }),

  http.post(`${API_BASE_URL}/reviews/reports/:reportId/comments`, async ({ request, params }) => {
    const guard = requireTeacher(request);
    if (guard instanceof Response) return guard;
    const reportId = Number(params.reportId);
    const editable = requireEditable(reportId, guard);
    if ("error" in editable) return editable.error;
    const { session } = editable;
    const body = (await request.json().catch(() => null)) as {
      content?: string;
      dimension_id?: number | null;
      section_key?: string | null;
      visibility?: string;
    } | null;
    const content = (body?.content ?? "").trim();
    if (!content) {
      return fail(422, "COMMON_VALIDATION_ERROR", "批语不能为空", {
        fields: [{ field: "body.content", message: "content 必填", type: "missing" }],
      });
    }
    if (body?.dimension_id != null && !enabledDims().some((d) => d.id === body.dimension_id)) {
      return fail(422, "COMMON_VALIDATION_ERROR", "维度不属于钉住的量规版本", {
        fields: [{ field: "body.dimension_id", message: "dimension_id 无效", type: "value_error" }],
      });
    }
    const comment: MockComment = {
      id: ++nextCommentId,
      review_id: session.review_id,
      author_id: guard.user_id,
      dimension_id: body?.dimension_id ?? null,
      section_key: body?.section_key ?? null,
      content,
      visibility: body?.visibility === "TEACHER_ONLY" ? "TEACHER_ONLY" : "STUDENT",
      created_at: new Date().toISOString(),
    };
    comments.push(comment);
    return ok(comment, 201);
  }),

  http.post(
    `${API_BASE_URL}/reviews/reports/:reportId/uncertainties/:uncertaintyId/resolve`,
    async ({ request, params }) => {
      const guard = requireTeacher(request);
      if (guard instanceof Response) return guard;
      const reportId = Number(params.reportId);
      const editable = requireEditable(reportId, guard);
      if ("error" in editable) return editable.error;
      const { session } = editable;
      const result = results.get(session.ai_result_id);
      if (!result) return fail(404, "REVIEW_AI_RESULT_NOT_FOUND", "AI 结果不存在", { report_id: reportId });
      const uncertainty = result.uncertainties.find((u) => u.id === Number(params.uncertaintyId));
      if (!uncertainty) {
        return fail(404, "REVIEW_UNCERTAINTY_NOT_FOUND", "疑点不存在或不属于本报告", {
          uncertainty_id: Number(params.uncertaintyId),
        });
      }
      const body = (await request.json().catch(() => null)) as { status?: string; note?: string | null } | null;
      const to = body?.status;
      if (to !== "ACCEPTED" && to !== "OVERRIDDEN") {
        return fail(422, "COMMON_VALIDATION_ERROR", "处置状态只能是 ACCEPTED 或 OVERRIDDEN", {
          fields: [{ field: "body.status", message: "status 取值非法", type: "value_error" }],
        });
      }
      if (uncertainty.status !== "UNRESOLVED") {
        return fail(409, "REVIEW_UNCERTAINTY_ALREADY_RESOLVED", "疑点已处置", {
          uncertainty_id: uncertainty.id,
          status: uncertainty.status,
        });
      }
      uncertainty.status = to;
      uncertainty.resolved_by = guard.user_id;
      uncertainty.resolved_at = new Date().toISOString();
      if (body?.note?.trim()) uncertainty.reason = `${uncertainty.reason}（处置说明：${body.note.trim()}）`;
      return ok(uncertainty);
    },
  ),

  http.post(`${API_BASE_URL}/reviews/reports/:reportId/confirm`, async ({ request, params }) => {
    const guard = requireTeacher(request);
    if (guard instanceof Response) return guard;
    const reportId = Number(params.reportId);
    const editable = requireEditable(reportId, guard);
    if ("error" in editable) return editable.error;
    const { session } = editable;
    const report = queueReports().find((r) => r.id === reportId);
    const result = results.get(session.ai_result_id);
    if (!report || !result) {
      return fail(404, "REVIEW_AI_RESULT_NOT_FOUND", "报告或 AI 结果不存在", { report_id: reportId });
    }
    const gate = gateFor(report, result, session);
    if (gate.ai_result_stale) {
      return fail(409, "REVIEW_AI_RESULT_STALE", "AI 结果对应的报告版本已过期", {
        result_version: result.report_version,
        submitted_version: report.submitted_version,
      });
    }
    if (gate.rubric_version_stale) {
      return fail(409, "REVIEW_RUBRIC_VERSION_STALE", "钉住的量规版本已不再生效", {
        rubric_version_id: result.rubric_version_id,
      });
    }
    if (!gate.can_confirm) {
      return fail(409, "REVIEW_NOT_CONFIRMABLE", "确认闸门未通过", {
        reasons: gate.reasons,
        missing_dimension_ids: gate.missing_dimension_ids,
        unresolved_high_count: gate.unresolved_high_count,
      });
    }
    const body = (await request.json().catch(() => null)) as { note?: string | null } | null;
    session.status = "CONFIRMED";
    session.confirmed_at = new Date().toISOString();
    session.note = body?.note ?? session.note;
    session.total_score = recomputeTotal(session);
    result.status = "REVIEWED";
    setReportStatus(reportId, "CONFIRMED", guard.user_id, "review.confirm");
    return ok(sessionOut(session));
  }),

  http.post(`${API_BASE_URL}/reviews/batches`, async ({ request }) => {
    const guard = requireTeacher(request);
    if (guard instanceof Response) return guard;
    const idem = request.headers.get("Idempotency-Key");
    if (idem && batchByIdemKey.has(idem)) {
      const batch = batches.get(batchByIdemKey.get(idem)!);
      if (batch) return ok(batchOut(batch), 201);
    }
    const body = (await request.json().catch(() => null)) as {
      experiment_id?: number;
      report_ids?: number[];
      class_id?: number | null;
      note?: string | null;
    } | null;
    const reportIds = body?.report_ids ?? [];
    if (!body?.experiment_id || reportIds.length === 0) {
      return fail(422, "COMMON_VALIDATION_ERROR", "experiment_id 与 report_ids 必填", {
        fields: [{ field: "body", message: "批次按实验组织且至少一份报告", type: "missing" }],
      });
    }
    const rows = queueReports().filter((r) => reportIds.includes(r.id));
    const notConfirmed = rows.filter((r) => r.status !== "CONFIRMED").map((r) => r.id);
    if (notConfirmed.length > 0) {
      return fail(409, "REVIEW_NOT_CONFIRMABLE", "批次内存在未确认报告", { report_ids: notConfirmed });
    }
    const batch: MockBatch = {
      id: ++nextBatchId,
      experiment_id: body.experiment_id,
      class_id: body.class_id ?? null,
      publisher_id: guard.user_id,
      status: "DRAFT",
      note: body.note ?? null,
      total_count: rows.length,
      created_at: new Date().toISOString(),
      published_at: null,
      revoked_at: null,
      items: rows.map((r) => {
        const session = sessionFor(r.id, guard.user_id);
        return {
          report_id: r.id,
          student_id: r.student_id,
          rubric_version_id: session ? results.get(session.ai_result_id)?.rubric_version_id ?? 0 : 0,
          total_score: session?.total_score ?? "0.00",
        };
      }),
    };
    batches.set(batch.id, batch);
    if (idem) batchByIdemKey.set(idem, batch.id);
    return ok(batchOut(batch), 201);
  }),

  http.get(`${API_BASE_URL}/reviews/batches/:batchId`, ({ request, params }) => {
    const guard = requireTeacher(request);
    if (guard instanceof Response) return guard;
    const batch = batches.get(Number(params.batchId));
    if (!batch) return fail(404, "REVIEW_NOT_FOUND", "批次不存在", { batch_id: Number(params.batchId) });
    return ok(batchOut(batch));
  }),

  http.post(`${API_BASE_URL}/reviews/batches/:batchId/publish`, ({ request, params }) => {
    const guard = requireTeacher(request);
    if (guard instanceof Response) return guard;
    const batch = batches.get(Number(params.batchId));
    if (!batch) return fail(404, "REVIEW_NOT_FOUND", "批次不存在", { batch_id: Number(params.batchId) });
    if (batch.status !== "DRAFT") {
      return fail(409, "REVIEW_NOT_CONFIRMABLE", "批次当前状态不可发布", { batch_id: batch.id, status: batch.status });
    }
    batch.status = "PUBLISHED";
    batch.published_at = new Date().toISOString();
    for (const item of batch.items) {
      setReportStatus(item.report_id, "PUBLISHED", guard.user_id, "publication.publish");
    }
    return ok(publicationOut(batch));
  }),

  http.post(`${API_BASE_URL}/reviews/batches/:batchId/revoke`, async ({ request, params }) => {
    const guard = requireTeacher(request);
    if (guard instanceof Response) return guard;
    const batch = batches.get(Number(params.batchId));
    if (!batch) return fail(404, "REVIEW_NOT_FOUND", "批次不存在", { batch_id: Number(params.batchId) });
    if (batch.status !== "PUBLISHED") {
      return fail(409, "REVIEW_NOT_CONFIRMABLE", "只有已发布批次可撤回", { batch_id: batch.id, status: batch.status });
    }
    const body = (await request.json().catch(() => null)) as { note?: string | null } | null;
    batch.status = "REVOKED";
    batch.revoked_at = new Date().toISOString();
    if (body?.note?.trim()) batch.note = body.note.trim();
    for (const item of batch.items) {
      setReportStatus(item.report_id, "CONFIRMED", guard.user_id, "publication.revoke");
    }
    return ok(publicationOut(batch));
  }),
];

function batchOut(batch: MockBatch) {
  return { ...publicationOut(batch), items: batch.items };
}

function publicationOut(batch: MockBatch) {
  return {
    id: batch.id,
    experiment_id: batch.experiment_id,
    class_id: batch.class_id,
    publisher_id: batch.publisher_id,
    status: batch.status,
    total_count: batch.total_count,
    note: batch.note,
    created_at: batch.created_at,
    published_at: batch.published_at,
    revoked_at: batch.revoked_at,
  };
}
