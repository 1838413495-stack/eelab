import { http } from "msw";
import { API_BASE_URL } from "@/api/config";
import { fail, ok } from "@/mocks/envelope";
import { identityFromToken } from "@/mocks/handlers/auth";

/**
 * 离线演示用的报告解析 mock（仅在 VITE_MOCK_MODULES 含 reports 时启用）。
 * 刻意复现契约行为：解析没有 SSE，详情轮询推进 SUBMITTED→PARSING→AWAITING_REVIEW；
 * 303 带 OPEN 的 PARSE_FAILED 异常，reparse（教师/管理员）清零预算重新排队；
 * 流转轨迹只记人工动作——Worker 推进不写 operation_logs，mock 不造假系统事件。
 */

type MockStatus =
  | "DRAFT"
  | "SUBMITTED"
  | "PARSING"
  | "AWAITING_REVIEW"
  | "CONFIRMED"
  | "PUBLISHED"
  | "RETURNED"
  | "WITHDRAWN";

interface MockAnomaly {
  id: number;
  report_id: number;
  kind: "DUPLICATE_SUBMISSION" | "PARSE_FAILED";
  status: "OPEN" | "RESOLVED";
  error_code: string | null;
  note: string | null;
  resolved_at: string | null;
  resolved_by: number | null;
  created_at: string;
}

interface MockEvent {
  id: number;
  action: string;
  actor_user_id: number | null;
  actor_role: string | null;
  request_id: string | null;
  created_at: string;
}

interface MockVersion {
  id: number;
  version: number;
  kind: "DRAFT" | "SUBMISSION" | "IMPORTED" | "ROLLBACK";
  content: { [key: string]: unknown };
  content_hash: string | null;
  file_id: number | null;
  created_by: number | null;
  created_at: string;
  updated_at: string;
}

interface MockReport {
  id: number;
  experiment_id: number;
  student_id: number;
  template_id: number;
  title: string;
  status: MockStatus;
  source: "ONLINE" | "IMPORTED";
  latest_version: number;
  submitted_version: number | null;
  parse_attempts: number;
  submitted_at: string | null;
  returned_at: string | null;
  import_batch_id: number | null;
  updated_at: string;
  created_at: string;
  polls: number;
  anomalies: MockAnomaly[];
  events: MockEvent[];
  versions: MockVersion[];
}

const stamp = () => new Date().toISOString();

/** 自动保存的两道闸与容量闸，参数与后端 settings 默认值同口径（api-conventions 第 13.3 节）。 */
const DRAFT_MIN_INTERVAL_S = 2;
const DRAFT_SNAPSHOT_INTERVAL_S = 300;
const CONTENT_MAX_BYTES = 1024 * 1024;
const EDITABLE: ReadonlySet<MockStatus> = new Set(["DRAFT", "RETURNED", "WITHDRAWN"]);

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function byteLength(value: unknown): number {
  return new TextEncoder().encode(JSON.stringify(value ?? null) ?? "null").length;
}

/** 秒差；mock 用真实时钟，测试因此能当场触发 429 而不必改时间。 */
function secondsSince(iso: string, now: Date): number {
  return (now.getTime() - new Date(iso).getTime()) / 1000;
}

function latestVersion(report: MockReport): MockVersion | null {
  return report.versions.find((item) => item.version === report.latest_version) ?? null;
}

/**
 * 学生自己的、处在可编辑状态的报告才允许 draft/rollback（后端 StudentDep + _load_own + 状态闸）。
 * 判定集中一处，两个动作共用同一份错误口径；`run` 只在通过时执行。
 */
function withEditable(
  reportId: number,
  request: Request,
  action: string,
  run: (report: MockReport, identity: { role: string; user_id: number }) => Response | Promise<Response>,
): Response | Promise<Response> {
  const identity = identityFromToken(request.headers.get("Authorization"));
  if (!identity) return fail(401, "AUTH_UNAUTHORIZED", "缺少或无效的访问令牌");
  if (identity.role !== "STUDENT") {
    return fail(403, "AUTH_FORBIDDEN", "没有该操作的权限", { role: identity.role, required: ["STUDENT"] });
  }
  const report = reports.get(reportId);
  if (!report) return fail(404, "REPORT_NOT_FOUND", "报告不存在", { report_id: reportId });
  if (report.student_id !== identity.user_id) {
    return fail(403, "AUTH_FORBIDDEN", "没有该操作的权限", { report_id: reportId });
  }
  if (!EDITABLE.has(report.status)) {
    return fail(409, "REPORT_STATE_INVALID", "报告当前状态不允许该操作", {
      report_id: reportId,
      status: report.status,
      action,
    });
  }
  return run(report, identity);
}

/** 章节正文的 mock 形状：sections[key].text，与前端只读预览的取数口径一致。 */
function body(
  entries: Record<string, string>,
): { [key: string]: unknown } {
  return { sections: Object.fromEntries(Object.entries(entries).map(([key, text]) => [key, { text }])) };
}

/**
 * 块形状正文（#22 线格式）：`sections[key].blocks[]`。
 * 301 用块形状、其余保留 legacy `text`，两条读路径都常有真实数据可验：
 * 只读预览按 sectionPlainText 取文本，编辑器按 toSectionModel 还原块，
 * 历史报告不会因为换了口径就显示成空。
 */
function blockBody(blocks: Record<string, unknown[]>): { [key: string]: unknown } {
  return { sections: Object.fromEntries(Object.entries(blocks).map(([key, items]) => [key, { blocks: items }])) };
}

function version(
  reportId: number,
  seq: number,
  kind: MockVersion["kind"],
  content: { [key: string]: unknown },
  at?: string,
): MockVersion {
  const created = at ?? stamp();
  return {
    id: reportId * 100 + seq,
    version: seq,
    kind,
    content,
    content_hash: `mock${reportId}v${seq}`,
    file_id: null,
    created_by: 1001,
    created_at: created,
    updated_at: created,
  };
}

function seed(
  id: number,
  title: string,
  status: MockStatus,
  extras: Partial<MockReport> = {},
): MockReport {
  const report: MockReport = {
    id,
    experiment_id: 5,
    student_id: 1001,
    template_id: 11,
    title,
    status,
    source: "ONLINE",
    latest_version: 2,
    submitted_version: status === "DRAFT" ? null : 2,
    parse_attempts: status === "DRAFT" ? 0 : 1,
    submitted_at: status === "DRAFT" ? null : stamp(),
    returned_at: null,
    import_batch_id: null,
    updated_at: stamp(),
    created_at: stamp(),
    polls: 0,
    anomalies: [],
    events: [
      { id: id * 10 + 1, action: "report.create", actor_user_id: 1001, actor_role: "STUDENT", request_id: null, created_at: stamp() },
    ],
    versions: [],
    ...extras,
  };
  // 模板指针跟着实验走，实验 mock 里 templateFor(id).id = 11 + id。
  report.template_id = 11 + report.experiment_id;
  if (report.versions.length === 0) {
    // 默认给两版草稿正文；提交/撤回按当前最新版内容推进，预览才有东西可看。
    const submissionKind = (seq: number): MockVersion["kind"] =>
      report.submitted_version === seq ? "SUBMISSION" : "DRAFT";
    report.versions = [
      version(id, 1, "DRAFT", body({ purpose: "验证静态工作点对波形的影响（初稿）。" }), "2026-11-05T09:12:00.000Z"),
      version(
        id,
        2,
        submissionKind(2),
        body({
          purpose: "验证静态工作点对波形的影响，并测量电压增益。",
          principle: "共射电路在中频段增益约为 -Rc/rbe；Rb 增大则 ICQ 减小、增益绝对值下降。",
          data: "Rb=240kΩ：IBQ=48μA，ICQ=2.4mA，UCEQ=6.1V，Av=-96（约 39.6dB）。",
        }),
        "2026-11-12T20:10:00.000Z",
      ),
    ];
  }
  return report;
}

/** 当前版正文：详情与预览都从这里取，保持 latest_version 与内容一致。 */
function currentBody(report: MockReport): { [key: string]: unknown } {
  return report.versions.find((item) => item.version === report.latest_version)?.content ?? { sections: {} };
}

const reports = new Map<number, MockReport>([
  [301, seed(301, "实验一 · 单级共射放大电路报告", "DRAFT", {
    experiment_id: 5,
    versions: [
      version(301, 1, "DRAFT", body({ purpose: "验证静态工作点对波形的影响。" }), "2026-11-04T19:05:00.000Z"),
      version(301, 2, "DRAFT", blockBody({
        purpose: [{ block_id: "b301-purpose", kind: "TEXT", text: "验证静态工作点对波形的影响，并测量电压增益。" }],
        principle: [
          { block_id: "b301-principle", kind: "TEXT", text: "共射电路在中频段增益约为 -Rc/rbe；Rb 增大则 ICQ 减小、增益下降。" },
          { block_id: "b301-formula", kind: "FORMULA", src: "A_v \\approx -\\frac{R_c}{r_{be}}" },
        ],
      }), "2026-11-12T21:30:00.000Z"),
    ],
  })],
  [302, seed(302, "实验二 · 负反馈对放大电路的影响", "SUBMITTED", {
    experiment_id: 6,
    submitted_at: "2026-11-14T10:20:00.000Z",
    events: [
      { id: 3021, action: "report.create", actor_user_id: 1001, actor_role: "STUDENT", request_id: null, created_at: "2026-11-10T09:00:00.000Z" },
      { id: 3022, action: "report.submit", actor_user_id: 1001, actor_role: "STUDENT", request_id: null, created_at: "2026-11-14T10:20:00.000Z" },
    ],
  })],
  [303, seed(303, "实验三 · 差分放大电路数据记录", "AWAITING_REVIEW", {
    experiment_id: 7,
    submitted_at: "2026-11-11T15:40:00.000Z",
    anomalies: [
      {
        id: 9001,
        report_id: 303,
        kind: "PARSE_FAILED",
        status: "OPEN",
        error_code: "REPORT_PARSE_UNWIRED",
        note: "解析步骤未接线，#11 交付后由教师点名补算",
        resolved_at: null,
        resolved_by: null,
        created_at: stamp(),
      },
    ],
    events: [
      { id: 3031, action: "report.create", actor_user_id: 1001, actor_role: "STUDENT", request_id: null, created_at: "2026-11-09T09:00:00.000Z" },
      { id: 3032, action: "report.submit", actor_user_id: 1001, actor_role: "STUDENT", request_id: null, created_at: "2026-11-11T15:40:00.000Z" },
    ],
  })],
  [304, seed(304, "实验四 · 集成运算放大器比例运算", "RETURNED", {
    experiment_id: 8,
    returned_at: "2026-11-13T08:30:00.000Z",
    submitted_at: "2026-11-12T20:10:00.000Z",
    submitted_version: 2,
    versions: [
      version(304, 1, "DRAFT", body({ purpose: "验证反相与同相比例的增益关系。" }), "2026-11-10T09:00:00.000Z"),
      version(304, 2, "SUBMISSION", body({
        purpose: "验证反相与同相比例运算的增益关系。",
        principle: "反相增益 -Rf/R1；同相增益 1+Rf/R1，输入阻抗近似 R1。",
        data: "Rf=10kΩ、R1=2kΩ：反相实测 -4.9，同相实测 5.8。",
        analysis: "偏差主要来自运放输入偏置电流与电阻精度（1%）。",
        conclusion: "反相与同相增益与理论一致，误差小于 3%。",
      }), "2026-11-12T20:10:00.000Z"),
    ],
    events: [
      { id: 3041, action: "report.create", actor_user_id: 1001, actor_role: "STUDENT", request_id: null, created_at: "2026-11-10T09:00:00.000Z" },
      { id: 3042, action: "report.submit", actor_user_id: 1001, actor_role: "STUDENT", request_id: null, created_at: "2026-11-12T20:10:00.000Z" },
      { id: 3043, action: "report.return", actor_user_id: 2001, actor_role: "TEACHER", request_id: null, created_at: "2026-11-13T08:30:00.000Z" },
    ],
  })],
  [305, seed(305, "实验七 · 数字时钟组合逻辑", "PUBLISHED", {
    experiment_id: 11,
    submitted_at: "2026-11-08T14:00:00.000Z",
    events: [
      { id: 3051, action: "report.create", actor_user_id: 1001, actor_role: "STUDENT", request_id: null, created_at: "2026-11-05T09:00:00.000Z" },
      { id: 3052, action: "report.submit", actor_user_id: 1001, actor_role: "STUDENT", request_id: null, created_at: "2026-11-08T14:00:00.000Z" },
      { id: 3053, action: "report.publish", actor_user_id: 2001, actor_role: "TEACHER", request_id: null, created_at: "2026-11-10T09:00:00.000Z" },
    ],
  })],
  // 未提交名单要能区分"没开过"（1002）与"交了又撤回"（1003，本行）。
  [306, seed(306, "实验一 · 单级共射放大电路报告", "WITHDRAWN", {
    experiment_id: 5,
    student_id: 1003,
    submitted_version: null,
    submitted_at: null,
    events: [
      { id: 3061, action: "report.create", actor_user_id: 1003, actor_role: "STUDENT", request_id: null, created_at: "2026-11-06T09:00:00.000Z" },
      { id: 3062, action: "report.withdraw", actor_user_id: 1003, actor_role: "STUDENT", request_id: null, created_at: "2026-11-07T09:00:00.000Z" },
    ],
  })],
  /*
   * —— #29 批阅工作台故事线（实验 5，量规 401 v2 生效）——
   * 三份 AWAITING_REVIEW 报告各挂一份 AI 结果（见 mocks/handlers/reviews.ts）：
   * 307 结果钉的是第 1 版、报告已重交到第 2 版（ai_result_stale）且带高危数据矛盾；
   * 308 分析维度是 NEEDS_HUMAN_REVIEW（建议分为 null）+ 中危疑点；309 干净可确认。
   */
  [307, seed(307, "实验一 · 共射放大电路（重交示例）", "AWAITING_REVIEW", {
    experiment_id: 5,
    student_id: 1001,
    submitted_version: 2,
    latest_version: 2,
    submitted_at: "2026-11-13T12:00:00.000Z",
    versions: [
      version(307, 1, "DRAFT", blockBody({
        purpose: [{ block_id: "b307-purpose", kind: "TEXT", text: "测量共射放大电路的静态工作点与中频电压增益。" }],
        principle: [{ block_id: "b307-principle", kind: "TEXT", text: "中频增益约等于集电极电阻与发射结电阻之比，取负号表示反相。" }],
        data: [
          { block_id: "b307-data-text", kind: "TEXT", text: "Rb=240kΩ 时测得 ICQ=2.4mA，增益实测约 10 倍，与理论值一致。" },
          {
            block_id: "b307-data-table",
            kind: "DATA_TABLE",
            caption: "频率响应实测",
            head: ["频率(Hz)", "增益实测", "增益理论"],
            rows: [
              ["100", "9.8", "10.0"],
              ["1000", "9.6", "10.0"],
              ["10000", "8.9", "10.0"],
            ],
          },
        ],
        analysis: [
          {
            block_id: "b307-code",
            kind: "CODE",
            lang: "python",
            code: "import numpy as np\nfreq = np.array([100, 1000, 10000])\ngain = np.array([9.8, 9.6, 8.9])\nprint(\"最大偏差:\", abs(gain - 10).max())\nprint(\"均值:\", gain.mean())\n# 理论值 10.0 来自 Rc/rbe",
          },
          { block_id: "b307-analysis", kind: "TEXT", text: "高频段增益下降符合极间电容的分流作用。" },
        ],
        conclusion: [{ block_id: "b307-conclusion", kind: "TEXT", text: "电路工作点合适，增益与理论一致。" }],
      }), "2026-11-11T09:00:00.000Z"),
      version(307, 2, "SUBMISSION", blockBody({
        purpose: [{ block_id: "b307-purpose", kind: "TEXT", text: "测量共射放大电路的静态工作点与中频电压增益。" }],
        principle: [{ block_id: "b307-principle", kind: "TEXT", text: "中频增益约等于集电极电阻与发射结电阻之比，取负号表示反相。" }],
        data: [
          { block_id: "b307-data-text", kind: "TEXT", text: "Rb=240kΩ 时测得 ICQ=2.4mA，增益实测约 10 倍，与理论值一致。" },
          {
            block_id: "b307-data-table",
            kind: "DATA_TABLE",
            caption: "频率响应实测",
            head: ["频率(Hz)", "增益实测", "增益理论"],
            rows: [
              ["100", "9.8", "10.0"],
              ["1000", "9.6", "10.0"],
              ["10000", "3.9", "10.0"],
            ],
          },
          { block_id: "b307-image", kind: "CIRCUIT_IMAGE", caption: "Multisim 仿真截图", file: { file_id: 9001, name: "circuit-307.png", size_bytes: 64, content_type: "image/png" } },
        ],
        analysis: [
          {
            block_id: "b307-code",
            kind: "CODE",
            lang: "python",
            code: "import numpy as np\nfreq = np.array([100, 1000, 10000])\ngain = np.array([9.8, 9.6, 3.9])\nprint(\"最大偏差:\", abs(gain - 10).max())\nprint(\"均值:\", gain.mean())\n# 理论值 10.0 来自 Rc/rbe",
          },
          { block_id: "b307-analysis", kind: "TEXT", text: "高频段增益下降符合极间电容的分流作用。" },
        ],
        conclusion: [{ block_id: "b307-conclusion", kind: "TEXT", text: "电路工作点合适，增益与理论一致。" }],
      }), "2026-11-13T12:00:00.000Z"),
    ],
    events: [
      { id: 3071, action: "report.create", actor_user_id: 1001, actor_role: "STUDENT", request_id: null, created_at: "2026-11-10T08:00:00.000Z" },
      { id: 3072, action: "report.submit", actor_user_id: 1001, actor_role: "STUDENT", request_id: null, created_at: "2026-11-11T09:05:00.000Z" },
      { id: 3073, action: "report.submit", actor_user_id: 1001, actor_role: "STUDENT", request_id: null, created_at: "2026-11-13T12:00:00.000Z" },
    ],
  })],
  [308, seed(308, "实验一 · 共射放大电路（待人工判断示例）", "AWAITING_REVIEW", {
    experiment_id: 5,
    student_id: 1002,
    submitted_version: 2,
    latest_version: 2,
    submitted_at: "2026-11-13T14:30:00.000Z",
    versions: [
      version(308, 1, "DRAFT", blockBody({
        purpose: [{ block_id: "b308-purpose", kind: "TEXT", text: "观察静态工作点对输出波形的影响。" }],
        data: [{ block_id: "b308-data", kind: "TEXT", text: "Rb=200kΩ：ICQ=2.8mA，UCEQ=5.6V。" }],
        analysis: [{ block_id: "b308-analysis", kind: "TEXT", text: "波形整体正常。" }],
      }), "2026-11-12T09:00:00.000Z"),
      version(308, 2, "SUBMISSION", blockBody({
        purpose: [{ block_id: "b308-purpose", kind: "TEXT", text: "观察静态工作点对输出波形的影响。" }],
        data: [
          { block_id: "b308-data", kind: "TEXT", text: "Rb=200kΩ：IBQ=52μA，ICQ=2.8mA，UCEQ=5.6V，Av=-84（约 38.5dB）。" },
          { block_id: "b308-formula", kind: "FORMULA", src: "A_v \\approx -\\beta \\frac{R_c}{r_{be}}" },
        ],
        analysis: [{ block_id: "b308-analysis", kind: "TEXT", text: "输出波形未见失真，增益大致符合预期。" }],
        conclusion: [{ block_id: "b308-conclusion", kind: "TEXT", text: "工作点选择合理，电路满足要求。" }],
      }), "2026-11-13T14:30:00.000Z"),
    ],
    events: [
      { id: 3081, action: "report.create", actor_user_id: 1002, actor_role: "STUDENT", request_id: null, created_at: "2026-11-11T09:00:00.000Z" },
      { id: 3082, action: "report.submit", actor_user_id: 1002, actor_role: "STUDENT", request_id: null, created_at: "2026-11-13T14:30:00.000Z" },
    ],
  })],
  [309, seed(309, "实验一 · 共射放大电路（干净示例）", "AWAITING_REVIEW", {
    experiment_id: 5,
    student_id: 1003,
    submitted_version: 2,
    latest_version: 2,
    submitted_at: "2026-11-13T16:00:00.000Z",
    versions: [
      version(309, 1, "DRAFT", blockBody({
        purpose: [{ block_id: "b309-purpose", kind: "TEXT", text: "测量共射电路的增益与频带。" }],
        data: [{ block_id: "b309-data", kind: "TEXT", text: "Rb=240kΩ：ICQ=2.4mA，Av=-95。" }],
      }), "2026-11-11T10:00:00.000Z"),
      version(309, 2, "SUBMISSION", blockBody({
        purpose: [{ block_id: "b309-purpose", kind: "TEXT", text: "测量共射电路的增益与频带。" }],
        principle: [
          { block_id: "b309-principle", kind: "TEXT", text: "中频段增益由 Rc 与 rbe 决定；rbe 随发射极电流增大而减小。" },
          { block_id: "b309-formula", kind: "FORMULA", src: "A_v \\approx -\\frac{R_c}{r_{be}}" },
        ],
        data: [
          { block_id: "b309-data", kind: "TEXT", text: "Rb=240kΩ：IBQ=48μA，ICQ=2.4mA，Av=-95；上限频率约 120kHz。" },
          {
            block_id: "b309-table",
            kind: "DATA_TABLE",
            caption: "增益随 Rb 变化",
            head: ["Rb(kΩ)", "Av 实测", "Av 理论"],
            rows: [
              ["180", "-118", "-120"],
              ["240", "-95", "-96"],
              ["300", "-78", "-80"],
            ],
          },
        ],
        analysis: [
          {
            block_id: "b309-code",
            kind: "CODE",
            lang: "python",
            code: "rb = [180, 240, 300]\nav = [-118, -95, -78]\ntheory = [-120, -96, -80]\nerr = [abs(a - t) / abs(t) for a, t in zip(av, theory)]\nprint(max(err))",
          },
          { block_id: "b309-analysis", kind: "TEXT", text: "三组偏差均小于 2%，与 rbe 的温度系数一致，可判数据可信。" },
        ],
        conclusion: [{ block_id: "b309-conclusion", kind: "TEXT", text: "增益实测与理论吻合，频带上限 120kHz。" }],
      }), "2026-11-13T16:00:00.000Z"),
    ],
    events: [
      { id: 3091, action: "report.create", actor_user_id: 1003, actor_role: "STUDENT", request_id: null, created_at: "2026-11-10T15:00:00.000Z" },
      { id: 3092, action: "report.submit", actor_user_id: 1003, actor_role: "STUDENT", request_id: null, created_at: "2026-11-13T16:00:00.000Z" },
    ],
  })],
]);

/** Worker 推进不写操作日志：轮询详情时按次数推进状态，模拟解析队列。 */
function advance(report: MockReport): void {
  if (report.status !== "SUBMITTED" && report.status !== "PARSING") return;
  report.polls += 1;
  report.parse_attempts += 1;
  report.status = report.polls >= 3 ? "AWAITING_REVIEW" : "PARSING";
  report.updated_at = stamp();
}

function publicView(report: MockReport) {
  const {
    polls: _polls,
    anomalies: _anomalies,
    events: _events,
    versions: _versions,
    ...rest
  } = report;
  return rest;
}

function visible(report: MockReport, role: string, userId: number): boolean {
  // 教师班级范围在 mock 从简：种子报告都属演示班级；真实可见性以后端 list_visible 为准。
  return role !== "STUDENT" || report.student_id === userId;
}

/**
 * #29 批阅工作台共用同一份报告账：队列从这张表派生，确认/发布直接改这里的状态，
 * 不再复制第二份"待批阅名单"（后端的 queue SQL 也是 join reports 现算）。
 */
export interface QueueReportView {
  id: number;
  experiment_id: number;
  student_id: number;
  title: string;
  status: MockStatus;
  submitted_version: number | null;
  submitted_at: string | null;
}

export function queueReports(): QueueReportView[] {
  return [...reports.values()]
    .map((r) => ({
      id: r.id,
      experiment_id: r.experiment_id,
      student_id: r.student_id,
      title: r.title,
      status: r.status,
      submitted_version: r.submitted_version,
      submitted_at: r.submitted_at,
    }))
    .sort((a, b) => a.id - b.id);
}

/** 复核确认/批次发布回写报告状态；与后端一样把流转记进事件轨迹。 */
export function setReportStatus(
  reportId: number,
  to: MockStatus,
  actorUserId: number,
  action: string,
): boolean {
  const report = reports.get(reportId);
  if (!report) return false;
  report.status = to;
  report.updated_at = stamp();
  report.events.push({
    id: reportId * 1000 + report.events.length + 1,
    action,
    actor_user_id: actorUserId,
    actor_role: "TEACHER",
    request_id: null,
    created_at: stamp(),
  });
  return true;
}

/** 队列行的学生名与 #28 名单同源。 */
export function studentNameById(studentId: number): string {
  return ROSTER.find((s) => s.student_id === studentId)?.name ?? `学生${studentId}`;
}

/*
 * —— #28 教师提交管理台 ——
 * 名单与导入批次是 mock 自己的一份账：未提交由"名单 × 报告现状"现算（后端也不复制第二份账），
 * 导入的部分失败是 200 + 逐条原因，不抛异常。
 */

const ROSTER = [
  { student_id: 1001, student_no: "20260001", name: "演示学生" },
  { student_id: 1002, student_no: "20260002", name: "演示学生二" },
  { student_id: 1003, student_no: "20260003", name: "演示学生三" },
];

const SUBMITTED_STATUSES: ReadonlySet<MockStatus> = new Set([
  "SUBMITTED",
  "PARSING",
  "AWAITING_REVIEW",
  "CONFIRMED",
  "PUBLISHED",
]);

interface MockImportItem {
  id: number;
  student_no: string;
  file_id: number;
  student_id: number | null;
  report_id: number | null;
  outcome: "CREATED" | "FAILED";
  error_code: string | null;
  reason: string | null;
}

interface MockImportBatch {
  id: number;
  experiment_id: number;
  imported_by: number;
  total: number;
  created: number;
  failed: number;
  idempotency_key: string | null;
  created_at: string;
  items: MockImportItem[];
}

const importBatches = new Map<number, MockImportBatch>();
const importBatchByKey = new Map<string, number>();
let nextBatchId = 7001;
let nextImportItemId = 1;
let nextImportedReportId = 401;

function batchOut(batch: MockImportBatch) {
  const { items: _items, ...rest } = batch;
  return rest;
}

function failedItemOut(batch: MockImportBatch) {
  return batch.items
    .filter((item) => item.outcome === "FAILED")
    .map((item) => ({
      student_no: item.student_no,
      file_id: item.file_id,
      error_code: item.error_code ?? "COMMON_INTERNAL_ERROR",
      reason: item.reason ?? "导入失败",
    }));
}

function importOut(batch: MockImportBatch, replayed: boolean) {
  return {
    batch_id: batch.id,
    experiment_id: batch.experiment_id,
    total: batch.total,
    created: batch.created,
    failed: batch.failed,
    failed_items: failedItemOut(batch),
    replayed,
  };
}

function canManageReports(role: string): boolean {
  return role === "TEACHER" || role === "ADMIN";
}

function pageOfRows<T>(rows: T[], url: URL) {
  const page = Number(url.searchParams.get("page") ?? 1);
  const pageSize = Number(url.searchParams.get("page_size") ?? 20);
  return {
    items: rows.slice((page - 1) * pageSize, page * pageSize),
    total: rows.length,
    page,
    page_size: pageSize,
  };
}

/** 名单里已有报告但还没进入提交后管线的（草稿/退回/撤回）仍算未提交。 */
function rosterGap(experimentId: number) {
  return ROSTER.map((student) => {
    const report = [...reports.values()].find(
      (row) => row.experiment_id === experimentId && row.student_id === student.student_id,
    );
    const submitted = report ? SUBMITTED_STATUSES.has(report.status) : false;
    if (submitted) return null;
    return {
      student_id: student.student_id,
      student_no: student.student_no,
      name: student.name,
      report_id: report?.id ?? null,
      report_status: report?.status ?? null,
    };
  }).filter((row): row is NonNullable<typeof row> => row !== null);
}

export const reportsHandlers = [
  http.get(`${API_BASE_URL}/reports`, ({ request }) => {
    const identity = identityFromToken(request.headers.get("Authorization"));
    if (!identity) return fail(401, "AUTH_UNAUTHORIZED", "缺少或无效的访问令牌");
    const url = new URL(request.url);
    const status = url.searchParams.get("status");
    const experimentId = url.searchParams.get("experiment_id");
    const source = url.searchParams.get("source");
    const hasAnomaly = url.searchParams.get("has_anomaly");
    const rows = [...reports.values()].filter(
      (report) =>
        visible(report, identity.role, identity.user_id) &&
        (!status || report.status === status) &&
        (!experimentId || String(report.experiment_id) === experimentId) &&
        (!source || report.source === source) &&
        (hasAnomaly == null ||
          report.anomalies.some((item) => item.status === "OPEN") === (hasAnomaly === "true")),
    );
    const page = Number(url.searchParams.get("page") ?? 1);
    const pageSize = Number(url.searchParams.get("page_size") ?? 20);
    return ok({
      items: rows.slice((page - 1) * pageSize, page * pageSize).map(publicView),
      total: rows.length,
      page,
      page_size: pageSize,
    });
  }),

  /**
   * 未提交名单与异常待办这两个两段路径必须排在 `/reports/:reportId` 之前：
   * MSW 按注册顺序匹配，否则 "roster-gaps" 会被当成 reportId。
   */
  http.get(`${API_BASE_URL}/reports/roster-gaps`, ({ request }) => {
    const identity = identityFromToken(request.headers.get("Authorization"));
    if (!identity) return fail(401, "AUTH_UNAUTHORIZED", "缺少或无效的访问令牌");
    if (!canManageReports(identity.role)) return fail(403, "AUTH_FORBIDDEN", "没有该操作的权限");
    const url = new URL(request.url);
    const experimentId = Number(url.searchParams.get("experiment_id"));
    if (!Number.isInteger(experimentId)) {
      return fail(422, "COMMON_VALIDATION_ERROR", "experiment_id 必填", {
        fields: [{ field: "query.experiment_id", message: "必填", type: "missing" }],
      });
    }
    return ok(pageOfRows(rosterGap(experimentId), url));
  }),

  http.get(`${API_BASE_URL}/reports/anomalies`, ({ request }) => {
    const identity = identityFromToken(request.headers.get("Authorization"));
    if (!identity) return fail(401, "AUTH_UNAUTHORIZED", "缺少或无效的访问令牌");
    if (!canManageReports(identity.role)) return fail(403, "AUTH_FORBIDDEN", "没有该操作的权限");
    const url = new URL(request.url);
    const kind = url.searchParams.get("kind");
    const status = url.searchParams.get("status");
    const experimentId = url.searchParams.get("experiment_id");
    const reportId = url.searchParams.get("report_id");
    const rows = [...reports.values()]
      .filter((report) => !experimentId || String(report.experiment_id) === experimentId)
      .filter((report) => !reportId || String(report.id) === reportId)
      .flatMap((report) => report.anomalies)
      .filter((anomaly) => !kind || anomaly.kind === kind)
      .filter((anomaly) => !status || anomaly.status === status)
      .sort((a, b) => b.created_at.localeCompare(a.created_at));
    return ok(pageOfRows(rows, url));
  }),

  http.post(`${API_BASE_URL}/reports/anomalies/:anomalyId/resolve`, async ({ params, request }) => {
    const identity = identityFromToken(request.headers.get("Authorization"));
    if (!identity) return fail(401, "AUTH_UNAUTHORIZED", "缺少或无效的访问令牌");
    if (!canManageReports(identity.role)) return fail(403, "AUTH_FORBIDDEN", "没有该操作的权限");
    const payload = (await request.json().catch(() => null)) as { note?: string | null } | null;
    for (const report of reports.values()) {
      const anomaly = report.anomalies.find((item) => item.id === Number(params.anomalyId));
      if (!anomaly) continue;
      // 与后端一致：已处理再点一次是幂等回放，不是 409。
      if (anomaly.status === "RESOLVED") return ok(anomaly);
      anomaly.status = "RESOLVED";
      anomaly.note = payload?.note ?? null;
      anomaly.resolved_at = stamp();
      anomaly.resolved_by = identity.user_id;
      return ok(anomaly);
    }
    return fail(404, "COMMON_NOT_FOUND", "异常不存在");
  }),

  http.post(`${API_BASE_URL}/reports/import`, async ({ request }) => {
    const identity = identityFromToken(request.headers.get("Authorization"));
    if (!identity) return fail(401, "AUTH_UNAUTHORIZED", "缺少或无效的访问令牌");
    if (!canManageReports(identity.role)) return fail(403, "AUTH_FORBIDDEN", "没有该操作的权限");
    const payload = (await request.json().catch(() => null)) as
      | { experiment_id?: number; items?: { student_no?: string; file_id?: number; submitted_at?: string | null }[] }
      | null;
    const experimentId = Number(payload?.experiment_id);
    const items = Array.isArray(payload?.items) ? payload.items : [];
    if (!Number.isInteger(experimentId) || items.length === 0) {
      return fail(422, "COMMON_VALIDATION_ERROR", "至少导入一条", {
        fields: [{ field: "body.items", message: "不能为空", type: "missing" }],
      });
    }

    const key = request.headers.get("Idempotency-Key");
    if (key && importBatchByKey.has(key)) {
      const previous = importBatches.get(importBatchByKey.get(key) as number);
      if (previous) return ok(importOut(previous, true));
    }

    const batch: MockImportBatch = {
      id: nextBatchId++,
      experiment_id: experimentId,
      imported_by: identity.user_id,
      total: items.length,
      created: 0,
      failed: 0,
      idempotency_key: key,
      created_at: stamp(),
      items: [],
    };

    for (const item of items) {
      const studentNo = String(item.student_no ?? "");
      const fileId = Number(item.file_id);
      const student = ROSTER.find((row) => row.student_no === studentNo);
      const row: MockImportItem = {
        id: nextImportItemId++,
        student_no: studentNo,
        file_id: fileId,
        student_id: student?.student_id ?? null,
        report_id: null,
        outcome: "FAILED",
        error_code: null,
        reason: null,
      };
      if (!student) {
        row.error_code = "REPORT_IMPORT_STUDENT_UNKNOWN";
        row.reason = `学号 ${studentNo || "（空）"} 不在本实验的班级名单里`;
      } else if (!Number.isInteger(fileId) || fileId <= 0) {
        row.error_code = "COMMON_NOT_FOUND";
        row.reason = "报告原件不存在";
      } else if (
        [...reports.values()].some(
          (report) => report.experiment_id === experimentId && report.student_id === student.student_id,
        )
      ) {
        row.error_code = "REPORT_ALREADY_EXISTS";
        row.reason = "该学生已有这份实验的报告";
      } else {
        const submittedAt = item.submitted_at ?? stamp();
        const report = seed(nextImportedReportId, `${student.name} · 历史报告`, "SUBMITTED", {
          experiment_id: experimentId,
          student_id: student.student_id,
          source: "IMPORTED",
          submitted_at: submittedAt,
          import_batch_id: batch.id,
        });
        report.latest_version = 1;
        report.submitted_version = 1;
        report.versions = [version(report.id, 1, "IMPORTED", body({ purpose: "历史报告原件导入，正文待解析。" }), submittedAt)];
        report.events.push({
          id: report.id * 100 + report.events.length,
          action: "report.import",
          actor_user_id: identity.user_id,
          actor_role: identity.role,
          request_id: null,
          created_at: stamp(),
        });
        reports.set(report.id, report);
        nextImportedReportId += 1;
        row.outcome = "CREATED";
        row.report_id = report.id;
      }
      if (row.outcome === "CREATED") batch.created += 1;
      else batch.failed += 1;
      batch.items.push(row);
    }

    importBatches.set(batch.id, batch);
    if (key) importBatchByKey.set(key, batch.id);
    return ok(importOut(batch, false));
  }),

  http.get(`${API_BASE_URL}/reports/import/batches/:batchId`, ({ params, request }) => {
    const identity = identityFromToken(request.headers.get("Authorization"));
    if (!identity) return fail(401, "AUTH_UNAUTHORIZED", "缺少或无效的访问令牌");
    if (!canManageReports(identity.role)) return fail(403, "AUTH_FORBIDDEN", "没有该操作的权限");
    const batch = importBatches.get(Number(params.batchId));
    if (!batch) return fail(404, "COMMON_NOT_FOUND", "导入批次不存在");
    return ok({ ...batchOut(batch), items: batch.items });
  }),

  http.post(`${API_BASE_URL}/reports/:reportId/return`, async ({ params, request }) => {
    const identity = identityFromToken(request.headers.get("Authorization"));
    if (!identity) return fail(401, "AUTH_UNAUTHORIZED", "缺少或无效的访问令牌");
    if (!canManageReports(identity.role)) return fail(403, "AUTH_FORBIDDEN", "没有该操作的权限");
    const report = reports.get(Number(params.reportId));
    if (!report) return fail(404, "COMMON_NOT_FOUND", "报告不存在");
    if (report.status !== "SUBMITTED" && report.status !== "AWAITING_REVIEW") {
      return fail(409, "REPORT_STATE_INVALID", `当前状态 ${report.status} 不允许退回`);
    }
    report.status = "RETURNED";
    report.returned_at = stamp();
    report.updated_at = stamp();
    report.events.push({
      id: report.id * 100 + report.events.length,
      action: "report.return",
      actor_user_id: identity.user_id,
      actor_role: identity.role,
      request_id: null,
      created_at: stamp(),
    });
    return ok(publicView(report));
  }),

  http.post(`${API_BASE_URL}/reports/:reportId/confirm`, ({ params, request }) => {
    const identity = identityFromToken(request.headers.get("Authorization"));
    if (!identity) return fail(401, "AUTH_UNAUTHORIZED", "缺少或无效的访问令牌");
    if (!canManageReports(identity.role)) return fail(403, "AUTH_FORBIDDEN", "没有该操作的权限");
    const report = reports.get(Number(params.reportId));
    if (!report) return fail(404, "COMMON_NOT_FOUND", "报告不存在");
    if (report.status !== "AWAITING_REVIEW") {
      return fail(409, "REPORT_STATE_INVALID", `当前状态 ${report.status} 不允许确认`);
    }
    report.status = "CONFIRMED";
    report.updated_at = stamp();
    report.events.push({
      id: report.id * 100 + report.events.length,
      action: "report.confirm",
      actor_user_id: identity.user_id,
      actor_role: identity.role,
      request_id: null,
      created_at: stamp(),
    });
    return ok(publicView(report));
  }),

  http.get(`${API_BASE_URL}/reports/:reportId`, ({ params, request }) => {
    const identity = identityFromToken(request.headers.get("Authorization"));
    if (!identity) return fail(401, "AUTH_UNAUTHORIZED", "缺少或无效的访问令牌");
    const report = reports.get(Number(params.reportId));
    if (!report) return fail(404, "COMMON_NOT_FOUND", "报告不存在");
    if (!visible(report, identity.role, identity.user_id)) {
      return fail(403, "AUTH_FORBIDDEN", "没有该操作的权限");
    }
    advance(report);
    return ok({
      ...publicView(report),
      content: currentBody(report),
      anomalies: report.anomalies.filter((item) => item.status === "OPEN"),
    });
  }),

  /**
   * 自动保存（#22 编辑器）：先限流、再容量、后落版本，与后端 save_draft 的判定顺序一致。
   * 刻意不写流转轨迹——自动保存是编辑器行为而不是教学事件，证据在版本行的时间戳上。
   */
  http.patch(`${API_BASE_URL}/reports/:reportId/draft`, ({ params, request }) =>
    withEditable(Number(params.reportId), request, "draft", async (own, _identity) => {
      const payload = (await request.json().catch(() => null)) as { content?: unknown } | null;
      const content = payload?.content;
      if (!isRecord(content)) {
        return fail(422, "COMMON_VALIDATION_ERROR", "报告正文必须是 JSON 对象", {
          fields: [{ field: "body.content", message: "正文最外层必须是对象", type: "invalid" }],
        });
      }

      const now = new Date();
      const current = latestVersion(own);
      if (current) {
        const elapsed = secondsSince(current.updated_at, now);
        if (elapsed < DRAFT_MIN_INTERVAL_S) {
          const retryAfter = Math.max(1, Math.floor(DRAFT_MIN_INTERVAL_S - elapsed) + 1);
          return fail(
            429,
            "COMMON_RATE_LIMITED",
            "自动保存过于频繁",
            { report_id: own.id, retry_after: retryAfter },
            { headers: { "Retry-After": String(retryAfter) } },
          );
        }
      }

      const size = byteLength(content);
      if (size > CONTENT_MAX_BYTES) {
        return fail(422, "COMMON_VALIDATION_ERROR", "报告正文超过长度上限", {
          fields: [
            {
              field: "body.content",
              message: `序列化后 ${size} 字节，上限 ${CONTENT_MAX_BYTES} 字节`,
              type: "content_too_large",
            },
          ],
        });
      }

      const iso = now.toISOString();
      const withinWindow =
        current !== null &&
        current.kind === "DRAFT" &&
        secondsSince(current.updated_at, now) < DRAFT_SNAPSHOT_INTERVAL_S;
      if (current && withinWindow) {
        // 原地更新同一个草稿版本：两小时的编写只留几行历史，而不是几千行。
        current.content = content;
        current.content_hash = `mock${own.id}v${current.version}`;
        current.updated_at = iso;
        own.updated_at = iso;
        return ok({
          report_id: own.id,
          version: current.version,
          coalesced: true,
          status: own.status,
          saved_at: iso,
        });
      }
      const next = own.latest_version + 1;
      own.versions.push(version(own.id, next, "DRAFT", content, iso));
      own.latest_version = next;
      own.updated_at = iso;
      return ok({ report_id: own.id, version: next, coalesced: false, status: own.status, saved_at: iso });
    }),
  ),

  /**
   * 开一份报告（一人一实验一份）：重复调用返回已有的那一份，仍是 201——
   * "重复打开报告"不该让刷新页面变成一次报错。
   */
  http.post(`${API_BASE_URL}/reports`, async ({ request }) => {
    const identity = identityFromToken(request.headers.get("Authorization"));
    if (!identity) return fail(401, "AUTH_UNAUTHORIZED", "缺少或无效的访问令牌");
    if (identity.role !== "STUDENT") {
      return fail(403, "AUTH_FORBIDDEN", "没有该操作的权限", { role: identity.role, required: ["STUDENT"] });
    }
    const payload = (await request.json().catch(() => null)) as { experiment_id?: number; title?: string } | null;
    const experimentId = Number(payload?.experiment_id);
    if (!Number.isInteger(experimentId) || experimentId <= 0) {
      return fail(422, "COMMON_VALIDATION_ERROR", "缺少实验任务 ID", {
        fields: [{ field: "body.experiment_id", message: "必须给出实验任务 ID", type: "missing" }],
      });
    }
    // 生效模板此刻必须存在（reports.template_id 非空）：mock 沿用 templateFor(id).id = 11 + id。
    const existing = [...reports.values()].find(
      (report) => report.experiment_id === experimentId && report.student_id === identity.user_id,
    );
    if (existing) return ok(publicView(existing), 201);

    const id = Math.max(...reports.keys()) + 1;
    const created: MockReport = {
      id,
      experiment_id: experimentId,
      student_id: identity.user_id,
      template_id: 11 + experimentId,
      title: (payload?.title ?? "").trim() || `实验任务 ${experimentId} 报告`,
      status: "DRAFT",
      source: "ONLINE",
      latest_version: 0,
      submitted_version: null,
      parse_attempts: 0,
      submitted_at: null,
      returned_at: null,
      import_batch_id: null,
      updated_at: stamp(),
      created_at: stamp(),
      polls: 0,
      anomalies: [],
      // 后端 create 记一条审计；新建时还没有版本，正文要等第一次自动保存。
      events: [
        { id: id * 10 + 1, action: "report.create", actor_user_id: identity.user_id, actor_role: identity.role, request_id: null, created_at: stamp() },
      ],
      versions: [],
    };
    reports.set(id, created);
    return ok(publicView(created), 201);
  }),

  /** 回到某一版：复制成正文相同的新 ROLLBACK 版本，历史一行都不删。 */
  http.post(`${API_BASE_URL}/reports/:reportId/rollback`, ({ params, request }) =>
    withEditable(Number(params.reportId), request, "rollback", async (own, identity) => {
      const payload = (await request.json().catch(() => null)) as { to_version?: number } | null;
      const toVersion = Number(payload?.to_version);
      const source = own.versions.find((item) => item.version === toVersion);
      if (!source) {
        return fail(404, "REPORT_VERSION_NOT_FOUND", "报告版本不存在", {
          report_id: own.id,
          version: toVersion,
        });
      }
      const next = own.latest_version + 1;
      own.versions.push({
        ...version(own.id, next, "ROLLBACK", source.content, stamp()),
        content_hash: source.content_hash,
      });
      own.latest_version = next;
      own.updated_at = stamp();
      own.events.push({
        id: own.id * 100 + own.events.length,
        action: "report.rollback",
        actor_user_id: identity.user_id,
        actor_role: identity.role,
        request_id: null,
        created_at: stamp(),
      });
      return ok(publicView(own));
    }),
  ),

  /**
   * 提交：状态机 SUBMITTABLE={DRAFT,RETURNED,WITHDRAWN}，其余 409 REPORT_STATE_INVALID。
   * 成功后钉一个 SUBMISSION 快照（新版本号）、投递解析，返回带正文的详情。
   */
  http.post(`${API_BASE_URL}/reports/:reportId/submit`, ({ params, request }) => {
    const identity = identityFromToken(request.headers.get("Authorization"));
    if (!identity) return fail(401, "AUTH_UNAUTHORIZED", "缺少或无效的访问令牌");
    if (!request.headers.get("Idempotency-Key")) {
      return fail(400, "COMMON_VALIDATION_ERROR", "提交必须携带 Idempotency-Key");
    }
    const report = reports.get(Number(params.reportId));
    if (!report) return fail(404, "COMMON_NOT_FOUND", "报告不存在");
    if (!visible(report, identity.role, identity.user_id)) {
      return fail(403, "AUTH_FORBIDDEN", "没有该操作的权限");
    }
    if (report.status !== "DRAFT" && report.status !== "RETURNED" && report.status !== "WITHDRAWN") {
      return fail(409, "REPORT_STATE_INVALID", `当前状态 ${report.status} 不允许提交`);
    }
    // 先取当前草稿正文再递增版本号：currentBody 按 latest_version 查表，顺序反了会钉一个空快照。
    const snapshot = currentBody(report);
    report.latest_version += 1;
    report.versions.push(version(report.id, report.latest_version, "SUBMISSION", snapshot));
    report.submitted_version = report.latest_version;
    report.submitted_at = stamp();
    report.returned_at = null;
    report.status = "SUBMITTED";
    report.polls = 0;
    report.parse_attempts = 0;
    report.updated_at = stamp();
    report.events.push({
      id: report.id * 100 + report.events.length,
      action: "report.submit",
      actor_user_id: identity.user_id,
      actor_role: identity.role,
      request_id: null,
      created_at: stamp(),
    });
    return ok({
      ...publicView(report),
      content: currentBody(report),
      anomalies: report.anomalies.filter((item) => item.status === "OPEN"),
    });
  }),

  /** 撤回：仅 DRAFT/RETURNED 合法（SUBMITTED 已进管线，须先由教师退回），否则 409。 */
  http.post(`${API_BASE_URL}/reports/:reportId/withdraw`, ({ params, request }) => {
    const identity = identityFromToken(request.headers.get("Authorization"));
    if (!identity) return fail(401, "AUTH_UNAUTHORIZED", "缺少或无效的访问令牌");
    const report = reports.get(Number(params.reportId));
    if (!report) return fail(404, "COMMON_NOT_FOUND", "报告不存在");
    if (!visible(report, identity.role, identity.user_id)) {
      return fail(403, "AUTH_FORBIDDEN", "没有该操作的权限");
    }
    if (report.status !== "DRAFT" && report.status !== "RETURNED") {
      return fail(409, "REPORT_STATE_INVALID", `当前状态 ${report.status} 不允许撤回`);
    }
    report.status = "WITHDRAWN";
    report.submitted_at = null;
    report.submitted_version = null;
    report.updated_at = stamp();
    report.events.push({
      id: report.id * 100 + report.events.length,
      action: "report.withdraw",
      actor_user_id: identity.user_id,
      actor_role: identity.role,
      request_id: null,
      created_at: stamp(),
    });
    return ok(publicView(report));
  }),

  http.get(`${API_BASE_URL}/reports/:reportId/versions`, ({ params, request }) => {
    const identity = identityFromToken(request.headers.get("Authorization"));
    if (!identity) return fail(401, "AUTH_UNAUTHORIZED", "缺少或无效的访问令牌");
    const report = reports.get(Number(params.reportId));
    if (!report) return fail(404, "COMMON_NOT_FOUND", "报告不存在");
    if (!visible(report, identity.role, identity.user_id)) {
      return fail(403, "AUTH_FORBIDDEN", "没有该操作的权限");
    }
    const url = new URL(request.url);
    const page = Number(url.searchParams.get("page") ?? 1);
    const pageSize = Number(url.searchParams.get("page_size") ?? 20);
    const rows = [...report.versions]
      .sort((a, b) => b.version - a.version)
      .map(({ content: _content, ...meta }) => meta);
    return ok({
      items: rows.slice((page - 1) * pageSize, page * pageSize),
      total: rows.length,
      page,
      page_size: pageSize,
    });
  }),

  http.get(`${API_BASE_URL}/reports/:reportId/versions/:version`, ({ params, request }) => {
    const identity = identityFromToken(request.headers.get("Authorization"));
    if (!identity) return fail(401, "AUTH_UNAUTHORIZED", "缺少或无效的访问令牌");
    const report = reports.get(Number(params.reportId));
    if (!report) return fail(404, "COMMON_NOT_FOUND", "报告不存在");
    if (!visible(report, identity.role, identity.user_id)) {
      return fail(403, "AUTH_FORBIDDEN", "没有该操作的权限");
    }
    const row = report.versions.find((item) => item.version === Number(params.version));
    if (!row) return fail(404, "COMMON_NOT_FOUND", "版本不存在");
    return ok(row);
  }),

  http.post(`${API_BASE_URL}/reports/:reportId/reparse`, ({ params, request }) => {
    const identity = identityFromToken(request.headers.get("Authorization"));
    if (!identity) return fail(401, "AUTH_UNAUTHORIZED", "缺少或无效的访问令牌");
    if (identity.role !== "TEACHER" && identity.role !== "ADMIN") {
      return fail(403, "AUTH_FORBIDDEN", "没有该操作的权限", {
        role: identity.role,
        required: ["TEACHER", "ADMIN"],
      });
    }
    const report = reports.get(Number(params.reportId));
    if (!report) return fail(404, "COMMON_NOT_FOUND", "报告不存在");
    if (report.status !== "SUBMITTED" && report.status !== "AWAITING_REVIEW") {
      return fail(409, "REPORT_STATE_INVALID", `当前状态 ${report.status} 不允许重新解析`);
    }
    report.status = "SUBMITTED";
    report.polls = 0;
    report.parse_attempts = 0;
    report.updated_at = stamp();
    for (const anomaly of report.anomalies) {
      if (anomaly.kind === "PARSE_FAILED" && anomaly.status === "OPEN") {
        anomaly.status = "RESOLVED";
        anomaly.resolved_at = stamp();
        anomaly.resolved_by = identity.user_id;
      }
    }
    report.events.push({
      id: report.id * 100 + report.events.length,
      action: "report.reparse",
      actor_user_id: identity.user_id,
      actor_role: identity.role,
      request_id: null,
      created_at: stamp(),
    });
    return ok(publicView(report), 202);
  }),

  http.get(`${API_BASE_URL}/reports/:reportId/events`, ({ params, request }) => {
    const identity = identityFromToken(request.headers.get("Authorization"));
    if (!identity) return fail(401, "AUTH_UNAUTHORIZED", "缺少或无效的访问令牌");
    const report = reports.get(Number(params.reportId));
    if (!report) return fail(404, "COMMON_NOT_FOUND", "报告不存在");
    const url = new URL(request.url);
    const page = Number(url.searchParams.get("page") ?? 1);
    const pageSize = Number(url.searchParams.get("page_size") ?? 20);
    const rows = [...report.events].reverse();
    return ok({
      items: rows.slice((page - 1) * pageSize, page * pageSize),
      total: rows.length,
      page,
      page_size: pageSize,
    });
  }),
];
