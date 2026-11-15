import type { JSONContent } from "@tiptap/core";
import type { ReportContent } from "@/api/modules/reports";
import {
  fromSectionModel,
  toSectionModel,
  type BlockFileRef,
  type ReportBlock,
  type ReportBlockKind,
  type SectionModel,
  type TemplateSectionLike,
} from "@/features/reportContent";
import { BLOCK_KIND_BY_NODE, BLOCK_NODE_BY_KIND, SECTION_NODE } from "./nodeNames";

/**
 * 线格式 ⇄ Tiptap doc 的双向转换（#22）。
 *
 * 两个方向都借道 `SectionModel`：`reportContent` 里那套纯函数已经和后端逐字符对齐，
 * 这里再实现一遍序列化只会造出第二个口径。所以本文件只做形状映射，不做判定。
 */

function inlinePlainText(nodes: JSONContent[] | undefined): string {
  if (!nodes) return "";
  return nodes
    .map((node) => (node.type === "text" ? (typeof node.text === "string" ? node.text : "") : ""))
    .join("");
}

function blockToNode(block: ReportBlock): JSONContent {
  const attrs: Record<string, unknown> = { blockId: block.block_id, free: block.free === true };
  switch (block.kind) {
    case "FORMULA":
      attrs.src = block.src;
      break;
    case "CODE":
      attrs.lang = block.lang;
      attrs.code = block.code;
      break;
    case "DATA_TABLE":
      attrs.caption = block.caption;
      attrs.head = block.head;
      attrs.rows = block.rows;
      break;
    case "CIRCUIT_IMAGE":
    case "WAVEFORM_IMAGE":
      attrs.caption = block.caption;
      attrs.file = block.file;
      break;
    case "ATTACHMENT":
      attrs.file = block.file;
      break;
    default:
      attrs.text = block.text;
      break;
  }
  const node: JSONContent = { type: BLOCK_NODE_BY_KIND[block.kind], attrs };
  if (block.kind === "TEXT") {
    node.content = block.text ? [{ type: "text", text: block.text }] : [];
  }
  return node;
}

function blockFromNodeJSON(node: JSONContent, fallbackId: string): ReportBlock | null {
  const kind = node.type ? BLOCK_KIND_BY_NODE[node.type] : undefined;
  if (!kind) return null;
  const attrs = node.attrs ?? {};
  const block_id = typeof attrs.blockId === "string" && attrs.blockId ? attrs.blockId : fallbackId;
  const free = attrs.free === true ? { free: true } : {};
  const text = (value: unknown): string => (typeof value === "string" ? value : "");
  switch (kind) {
    case "FORMULA":
      return { block_id, ...free, kind, src: text(attrs.src) };
    case "CODE":
      return { block_id, ...free, kind, lang: text(attrs.lang) || "python", code: text(attrs.code) };
    case "DATA_TABLE":
      return {
        block_id,
        ...free,
        kind,
        caption: text(attrs.caption),
        head: Array.isArray(attrs.head) ? attrs.head.map((cell) => String(cell ?? "")) : [],
        rows: Array.isArray(attrs.rows)
          ? attrs.rows.map((row) => (Array.isArray(row) ? row.map((cell) => String(cell ?? "")) : []))
          : [],
      };
    case "CIRCUIT_IMAGE":
    case "WAVEFORM_IMAGE":
      return { block_id, ...free, kind, caption: text(attrs.caption), file: fileRef(attrs.file) };
    case "ATTACHMENT":
      return { block_id, ...free, kind, file: fileRef(attrs.file) };
    default:
      return { block_id, ...free, kind: "TEXT", text: inlinePlainText(node.content) };
  }
}

function fileRef(value: unknown): BlockFileRef | null {
  if (!value || typeof value !== "object" || Array.isArray(value)) return null;
  const raw = value as Record<string, unknown>;
  const name = typeof raw.name === "string" ? raw.name : "";
  if (!name) return null;
  return {
    file_id: Number(raw.file_id ?? 0) || 0,
    name,
    size_bytes: Number(raw.size_bytes ?? 0) || 0,
    content_type: typeof raw.content_type === "string" ? raw.content_type : "",
  };
}

function sectionToNode(model: SectionModel): JSONContent {
  return {
    type: SECTION_NODE,
    attrs: {
      key: model.key,
      title: model.title,
      required: model.required,
      locked: model.locked,
      answerType: model.answerType,
      free: !model.locked,
    },
    content: model.blocks.map(blockToNode),
  };
}

function sectionFromNode(node: JSONContent, index: number): SectionModel | null {
  if (node.type !== SECTION_NODE) return null;
  const attrs = node.attrs ?? {};
  const text = (value: unknown, fallback = ""): string => (typeof value === "string" ? value : fallback);
  const key = text(attrs.key) || `section-${index}`;
  const blocks = (node.content ?? [])
    .map((block, blockIndex) => blockFromNodeJSON(block, `${key}-${blockIndex}`))
    .filter((block): block is ReportBlock => block !== null);
  // answer_type 只认七值：脏值会让门槛去查一个不存在的块类型，永远算不出完成。
  const rawType = text(attrs.answerType);
  const answerType: ReportBlockKind =
    (Object.keys(BLOCK_NODE_BY_KIND) as ReportBlockKind[]).includes(rawType as ReportBlockKind)
      ? (rawType as ReportBlockKind)
      : "TEXT";
  return {
    key,
    title: text(attrs.title) || key,
    required: attrs.required === true,
    // 模板章节的锁定态来自模板，不来自正文：正文里多出来的 key 一律是可删的自由章节。
    locked: attrs.locked === true,
    answerType,
    blocks,
  };
}

/**
 * 单块节点 → 线格式块：NodeView 的校验与状态派生必须和序列化同一口径，
 * 再算一份就会造出"界面上通过了、存下来不通过"的第二个判据。
 */
export function blockFromNode(node: JSONContent): ReportBlock | null {
  const blockId = node.attrs && typeof node.attrs.blockId === "string" ? node.attrs.blockId : "";
  return blockFromNodeJSON(node, blockId || "block");
}

export function docFromSections(models: SectionModel[]): JSONContent {
  return { type: "doc", content: models.map(sectionToNode) };
}

export function sectionsFromDoc(doc: JSONContent): SectionModel[] {
  return (doc.content ?? [])
    .map((node, index) => sectionFromNode(node, index))
    .filter((model): model is SectionModel => model !== null);
}

/** 正文 → doc：模板章节恒在，正文不认识的结构由 `toSectionModel` 兜住。 */
export function docFromContent(
  content: ReportContent | null | undefined,
  templateSections: TemplateSectionLike[],
): JSONContent {
  return docFromSections(toSectionModel(content, templateSections));
}

/** doc → 正文：走 `fromSectionModel`，键序与字节口径和 #22 契约测试同一套。 */
export function contentFromDoc(doc: JSONContent): ReportContent {
  return fromSectionModel(sectionsFromDoc(doc));
}
