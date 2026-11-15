import type { EvidenceRecordRead } from "@/api/modules/aiReviews";
import type { ReportContent } from "@/api/modules/reports";
import type { ReportBlock } from "@/features/reportContent";

/**
 * #29 证据定位的纯计算：把 `EvidenceRecordRead`（kind + locator + 偏移）翻译成
 * 正文渲染层能消费的目标形状。所有文本切片按码点（`Array.from`）计数，
 * 与后端 `parsing.section_plain_text` 的偏移口径一致——按 UTF-16 切会把高亮错半格。
 */

export type EvidenceTarget =
  /** TEXT/FORMULA：块内码点区间；缺偏移（如公式块）则整块高亮。 */
  | { kind: "text"; blockId: string | null; start: number | null; end: number | null }
  /** TABLE：0 基行列（不含表头）+ 表头文案，供"表头 · 第 n 行"说明用。 */
  | { kind: "cell"; blockId: string | null; row: number; column: number; header: string | null }
  /** CODE：1 基闭区间行号。 */
  | { kind: "lines"; blockId: string | null; from: number; to: number }
  /** IMAGE：归一化 0..1 包围盒；blockId 缺省由渲染层回退到章节内第一张图。 */
  | { kind: "box"; blockId: string | null; x: number; y: number; w: number; h: number }
  /** MATERIAL：指导书某页（file_id + 1 基页码）。 */
  | { kind: "page"; fileId: number | null; page: number | null }
  | { kind: "unsupported" };

function num(value: unknown): number | null {
  const n = typeof value === "string" ? Number(value) : value;
  return typeof n === "number" && Number.isFinite(n) ? n : null;
}

function str(value: unknown): string | null {
  return typeof value === "string" && value ? value : null;
}

function clamp01(value: number): number {
  return Math.min(1, Math.max(0, value));
}

export function evidenceTarget(ev: EvidenceRecordRead): EvidenceTarget {
  const locator = (ev.locator ?? {}) as Record<string, unknown>;
  const blockId = str(locator.block_id);

  if (ev.source === "MATERIAL") {
    return { kind: "page", fileId: ev.file_id, page: ev.page ?? num(locator.page) };
  }

  switch (ev.kind) {
    case "TEXT":
    case "FORMULA": {
      const start = num(ev.start_offset);
      const end = num(ev.end_offset);
      return { kind: "text", blockId, start: start === null ? null : Math.max(0, start), end };
    }
    case "TABLE": {
      const row = num(locator.row) ?? 0;
      const column = num(locator.column) ?? 0;
      return { kind: "cell", blockId, row: Math.max(0, row), column: Math.max(0, column), header: str(locator.header) };
    }
    case "CODE": {
      const from = Math.max(1, num(locator.line_from) ?? 1);
      const to = Math.max(from, num(locator.line_to) ?? from);
      return { kind: "lines", blockId, from, to };
    }
    case "IMAGE": {
      const x = clamp01(num(locator.x) ?? 0);
      const y = clamp01(num(locator.y) ?? 0);
      // 宽高各自截到 0..1 后还要保证盒不出画：w 上限是 1-x 而不是 1。
      const w = Math.min(clamp01(num(locator.w) ?? 1 - x), 1 - x);
      const h = Math.min(clamp01(num(locator.h) ?? 1 - y), 1 - y);
      return { kind: "box", blockId, x, y, w, h };
    }
    default:
      return { kind: "unsupported" };
  }
}

/** 按码点切片：`Array.from` 展开后取 [start,end)，与后端偏移同口径。 */
export function sliceCodePoints(text: string, start: number | null, end: number | null): string {
  const chars = Array.from(text);
  const from = start === null ? 0 : Math.max(0, start);
  const to = end === null ? chars.length : Math.min(chars.length, Math.max(from, end));
  return chars.slice(from, to).join("");
}

/** 把正文 JSON 里所有章节的块摊平，按 block_id 找回证据落点的块。 */
export function locateBlock(content: ReportContent | null | undefined, blockId: string | null): ReportBlock | null {
  if (!content || typeof content !== "object" || !blockId) return null;
  const sections = (content as { sections?: unknown }).sections;
  if (!sections || typeof sections !== "object") return null;
  for (const entry of Object.values(sections as Record<string, unknown>)) {
    if (!entry || typeof entry !== "object") continue;
    const blocks = (entry as { blocks?: unknown }).blocks;
    if (!Array.isArray(blocks)) continue;
    for (const block of blocks) {
      if (block && typeof block === "object" && (block as { block_id?: unknown }).block_id === blockId) {
        return block as ReportBlock;
      }
    }
  }
  return null;
}

/** 表格证据指向的单元格文本（行列越界返回 null，渲染层据此降级为整表高亮）。 */
export function tableCellText(block: ReportBlock | null, row: number, column: number): string | null {
  if (!block || block.kind !== "DATA_TABLE") return null;
  const value = block.rows[row]?.[column];
  return typeof value === "string" ? value : null;
}

/**
 * IMAGE 证据的 locator 可能不带 block_id（后端只给包围盒）：
 * 回退到证据章节里的第一张图，章节也没有就全文档找第一张。
 */
export function firstImageBlockId(content: ReportContent | null | undefined, sectionKey: string | null): string | null {
  if (!content || typeof content !== "object") return null;
  const sections = (content as { sections?: unknown }).sections;
  if (!sections || typeof sections !== "object") return null;
  const isImage = (block: ReportBlock) => block.kind === "CIRCUIT_IMAGE" || block.kind === "WAVEFORM_IMAGE";
  const inSection = (entry: unknown): string | null => {
    const blocks = entry && typeof entry === "object" ? (entry as { blocks?: unknown }).blocks : null;
    if (!Array.isArray(blocks)) return null;
    for (const block of blocks) {
      if (block && typeof block === "object" && isImage(block as ReportBlock)) {
        const id = (block as { block_id?: unknown }).block_id;
        if (typeof id === "string") return id;
      }
    }
    return null;
  };
  const record = sections as Record<string, unknown>;
  if (sectionKey && record[sectionKey] !== undefined) {
    const found = inSection(record[sectionKey]);
    if (found) return found;
  }
  for (const entry of Object.values(record)) {
    const found = inSection(entry);
    if (found) return found;
  }
  return null;
}

/** 代码证据的行区间（1 基闭区间）截到真实行数内。 */
export function codeLineRange(block: ReportBlock | null, from: number, to: number): [number, number] {
  if (!block || block.kind !== "CODE") return [0, 0];
  const lines = block.code.split(/\r\n|\r|\n/).length;
  return [Math.min(Math.max(1, from), lines), Math.min(Math.max(from, to), lines)];
}

/** 归一化包围盒 → 相对渲染尺寸的百分比定位样式。 */
export function boxPercentStyle(box: { x: number; y: number; w: number; h: number }): {
  left: string;
  top: string;
  width: string;
  height: string;
} {
  // 先化成百分数再舍入：0.55*100 在浮点下是 55.00000000000001，会写进 style 字符串。
  const pct = (v: number) => `${Math.round(v * 10000) / 100}%`;
  return { left: pct(box.x), top: pct(box.y), width: pct(box.w), height: pct(box.h) };
}

/** 证据一句话说明：给左栏列表与高亮浮层用，全部来自定位字段而非 LLM 文案。 */
export function describeTarget(ev: EvidenceRecordRead, target: EvidenceTarget): string {
  switch (target.kind) {
    case "text":
      return target.start === null ? "整块文字" : `第 ${target.start + 1}–${target.end ?? "?"} 字`;
    case "cell":
      return `表格${target.header ? `「${target.header}」列，` : ""}第 ${target.row + 1} 行`;
    case "lines":
      return target.from === target.to ? `代码第 ${target.from} 行` : `代码第 ${target.from}–${target.to} 行`;
    case "box":
      return "图像标注区域";
    case "page":
      return `指导书第 ${target.page ?? "?"} 页`;
    default:
      return ev.excerpt ?? "证据";
  }
}
