import type { StatusTone } from "@/components/StatusTag";
import { REPORT_UPLOAD_POLICY, type ReportUploadKind } from "@/api/modules/files";
import {
  isEmptyBlock,
  validateBlock,
  type ReportBlock,
  type ReportBlockKind,
} from "@/features/reportContent";

/**
 * 内容块四态的渲染期口径（docs/content-blocks.md 第 2/3 节）。
 *
 * 四态只活在界面上，一个字节都不写进正文 JSON：错误态是"这一次校验的结果"，
 * 刷新之后必须按内容重新派生，否则学生看到的是自己没犯过的错。
 * 编号同理（第 4 节），所以这里也不碰 ordinal。
 */

export type BlockState = "empty" | "editing" | "error" | "preview";

/** 状态标签：文字为主、状态色为辅（#33 v1.2 的双通道口径）。 */
export const STATE_TAG: Record<BlockState, { label: string; tone: StatusTone }> = {
  empty: { label: "空", tone: "neutral" },
  editing: { label: "编辑中", tone: "processing" },
  error: { label: "错误", tone: "error" },
  preview: { label: "预览", tone: "success" },
};

/**
 * 加载时的派生态：有有效内容→预览，没内容→空态。
 * 有内容但校验不过→编辑态而非错误态：文案要等学生按下「预览」才出现，
 * 一开屏就飘红等于把后端还没判过的事情先定罪了。
 */
export function deriveBlockState(block: ReportBlock): BlockState {
  if (isEmptyBlock(block)) return "empty";
  return validateBlock(block).ok ? "preview" : "editing";
}

/**
 * 插入菜单七项（第 3 节）＝ answer_type 能力清单，每项一行说明。
 * 上传类的说明取本服务的真实白名单而不是产品文档：承诺一个后端必拒的格式，
 * 学生只会得到一次失败。SVG / CSV 的口径差异已记在交付说明里等后端裁定。
 */
export const INSERT_ITEMS: { kind: ReportBlockKind; name: string; desc: string }[] = [
  { kind: "TEXT", name: "文本", desc: "段落文字，直接在这里写" },
  { kind: "FORMULA", name: "公式", desc: "LaTeX 源码 · KaTeX 即时渲染" },
  { kind: "DATA_TABLE", name: "数据表格", desc: "表头 + 数据行 · 表号自动派生" },
  { kind: "CIRCUIT_IMAGE", name: "电路图", desc: `上传 ${REPORT_UPLOAD_POLICY.image.extensions}` },
  { kind: "WAVEFORM_IMAGE", name: "波形图", desc: `上传 ${REPORT_UPLOAD_POLICY.image.extensions}` },
  { kind: "CODE", name: "代码", desc: "语言 + 源码 · CodeMirror 编辑" },
  { kind: "ATTACHMENT", name: "附件", desc: `上传 ${REPORT_UPLOAD_POLICY.attachment.extensions}` },
];

/** 空态里说清楚下一步（文案沿用 #35 原型）。 */
export const EMPTY_HINT: Record<ReportBlockKind, string> = {
  TEXT: "文本块为空。点进来直接输入段落文字。",
  FORMULA: "公式块为空。点「开始填写」输入 LaTeX 源码，预览态渲染。",
  CODE: "代码块为空。点「开始填写」选择语言并输入源码。",
  DATA_TABLE: "表格块为空。点「创建表格」生成表头与数据行。",
  CIRCUIT_IMAGE: "电路图待补充。点「上传」选择电路截图。",
  WAVEFORM_IMAGE: "波形图待补充。点「上传」选择示波器截图。",
  ATTACHMENT: "附件待补充。点「上传」选择原始数据等文件。",
};

export function uploadKindFor(kind: ReportBlockKind): ReportUploadKind | null {
  if (kind === "CIRCUIT_IMAGE" || kind === "WAVEFORM_IMAGE") return "image";
  if (kind === "ATTACHMENT") return "attachment";
  return null;
}

/** 空态的入口动作：表格说"创建"、上传类说"上传"，其余说"开始填写"（第 3 节）。 */
export function startLabel(kind: ReportBlockKind): string {
  if (kind === "DATA_TABLE") return "创建表格";
  if (uploadKindFor(kind)) return "上传";
  return "开始填写";
}

/** 代码块的语言候选：与后端解析侧认识的取值一致，#23 换 CodeMirror 时只换编辑器不换值。 */
export const CODE_LANGS = ["python", "matlab", "c"] as const;

/** 表格默认 3 列 2 行（第 3 节）；空单元格序列化为 ""，与 #24 检查同一口径。 */
export const TABLE_DEFAULT_COLUMNS = 3;
export const TABLE_DEFAULT_ROWS = 2;
