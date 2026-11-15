import type { SectionAnswerType } from "@/api/modules/experiments";
import type { ReportContent } from "@/api/modules/reports";
import { formulaProblem } from "@/features/formula";

/**
 * #22 编辑器核心的内容模型（docs/content-blocks.md 第 1/4 节）。
 *
 * 放这里的是"能在浏览器和后端之间来回搬的那部分口径"：正文 JSON 形状、章节模型、
 * 图表编号派生、逐类块校验、纯文本提取。四态与编号都是 UI 派生态，不写进序列化。
 *
 * 纯文本必须与 `backend/app/modules/reports/parsing.py` 的 `section_plain_text` 逐字符一致：
 * 证据定位（#11/#13）按码点偏移落点，前端算出的偏移和后端不一致，高亮就会指到别的话上。
 * 因此这个函数是后段算法的直译，改动必须同步跑 parity 测试。
 */

export type ReportBlockKind = SectionAnswerType;

/** 上传后的文件引用：正文里只存引用，字节在 #8 的对象存储里。 */
export interface BlockFileRef {
  file_id: number;
  name: string;
  size_bytes: number;
  content_type: string;
}

/**
 * 块的可删除性。`free` 是前端写入的标记，不是后端字段：插入的块若不落库，
 * 刷新后就分不清"模板预置/教师导入"与"学生自己插的"，学生会被自己的内容卡住删不掉。
 * 后端纯文本按 DFS 取值，布尔值不进文本，所以这个键不改变证据偏移口径（有 parity 测试钉住）。
 */
interface BlockCore {
  block_id: string;
  free?: boolean;
}

export type ReportBlock =
  | (BlockCore & { kind: "TEXT"; text: string })
  | (BlockCore & { kind: "FORMULA"; src: string })
  | (BlockCore & { kind: "CODE"; lang: string; code: string })
  | (BlockCore & { kind: "DATA_TABLE"; caption: string; head: string[]; rows: string[][] })
  | (BlockCore & { kind: "CIRCUIT_IMAGE"; caption: string; file: BlockFileRef | null })
  | (BlockCore & { kind: "WAVEFORM_IMAGE"; caption: string; file: BlockFileRef | null })
  | (BlockCore & { kind: "ATTACHMENT"; file: BlockFileRef | null });

/** 一个章节的编辑器模型：模板章节 locked，自由章节可改名可删除。 */
export interface SectionModel {
  key: string;
  title: string;
  required: boolean;
  locked: boolean;
  answerType: ReportBlockKind;
  blocks: ReportBlock[];
}

/** 单个文本块的码点上限（#35 第 2 节，与后端正文容量闸是两件事）。 */
export const MAX_TEXT_CODEPOINTS = 20000;
/** 正文序列化上限：与后端 `REPORT_CONTENT_MAX_BYTES` 默认值同口径（api-conventions 第 13.3 节）。 */
export const MAX_CONTENT_BYTES = 1024 * 1024;
/** 与 `report_template_sections.key` / parsing.MAX_SECTION_KEY_LENGTH 对齐。 */
export const MAX_SECTION_KEY_LENGTH = 64;
/** 自由章节 key 前缀：不占用模板锚点（#34 第 2 节）。 */
export const FREE_SECTION_PREFIX = "free-";

const BLOCK_KINDS: readonly ReportBlockKind[] = [
  "TEXT",
  "FORMULA",
  "DATA_TABLE",
  "CIRCUIT_IMAGE",
  "WAVEFORM_IMAGE",
  "CODE",
  "ATTACHMENT",
];

/** 与后端 `_IGNORED_SECTION_KEYS` 同集合：这些键是元信息，不进纯文本。 */
const IGNORED_SECTION_KEYS = new Set([
  "key",
  "title",
  "block_id",
  "id",
  "kind",
  "type",
  "page",
  "bbox",
  "section_hint",
  "section_key",
  "file_id",
  "language",
  "style",
  "attrs",
  "marks",
  "metadata",
]);

const TEXT_FIELD_KEYS = ["text", "content", "latex", "code", "caption", "excerpt"] as const;

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/** 按 Unicode 码点计数：代理对算一个字，和 Python 的 len(str) 同口径。 */
export function codePointLength(text: string): number {
  return Array.from(text).length;
}

export function newBlockId(): string {
  const uuid = globalThis.crypto?.randomUUID?.() ?? Math.random().toString(16).slice(2);
  return `blk-${uuid}`;
}

export function newFreeSectionKey(models: SectionModel[]): string {
  for (let attempt = 0; attempt < 100; attempt += 1) {
    const key = `${FREE_SECTION_PREFIX}${newBlockId().slice(4, 12)}`;
    if (key.length <= MAX_SECTION_KEY_LENGTH && !models.some((model) => model.key === key)) {
      return key;
    }
  }
  return `${FREE_SECTION_PREFIX}${Date.now()}`.slice(0, MAX_SECTION_KEY_LENGTH);
}

/** 空态新块（#35 第 3 节）：编辑器插入的块默认 free，删除后编号自动重排。 */
export function emptyBlock(kind: ReportBlockKind, free = false): ReportBlock {
  const block_id = newBlockId();
  const core: BlockCore = free ? { block_id, free: true } : { block_id };
  switch (kind) {
    case "FORMULA":
      return { ...core, kind, src: "" };
    case "CODE":
      return { ...core, kind, lang: "python", code: "" };
    case "DATA_TABLE":
      return { ...core, kind, caption: "", head: ["", "", ""], rows: [["", "", ""], ["", "", ""]] };
    case "CIRCUIT_IMAGE":
    case "WAVEFORM_IMAGE":
      return { ...core, kind, caption: "", file: null };
    case "ATTACHMENT":
      return { ...core, kind, file: null };
    default:
      return { ...core, kind: "TEXT", text: "" };
  }
}

export function isBlockKind(value: unknown): value is ReportBlockKind {
  return typeof value === "string" && (BLOCK_KINDS as readonly string[]).includes(value);
}

/* ---------------------------------------------------------------- 正文 ↔ 编辑器模型 */

function sectionEntries(content: ReportContent | null | undefined): [string, unknown][] {
  const raw = isRecord(content) ? content.sections : undefined;
  if (isRecord(raw)) return Object.entries(raw);
  if (Array.isArray(raw)) {
    // 后端也接受带 key 的对象数组（parsing.structural_errors）；按数组顺序还原。
    return raw
      .filter(isRecord)
      .map((item) => [String(item.key ?? ""), item] as [string, unknown])
      .filter(([key]) => key !== "");
  }
  return [];
}

function fileRef(value: unknown): BlockFileRef | null {
  if (!isRecord(value)) return null;
  const name = typeof value.name === "string" ? value.name : "";
  if (!name) return null;
  return {
    file_id: Number(value.file_id ?? value.id ?? 0) || 0,
    name,
    size_bytes: Number(value.size_bytes ?? value.size ?? 0) || 0,
    content_type: typeof value.content_type === "string" ? value.content_type : "",
  };
}

function strings(value: unknown): string[] {
  if (!Array.isArray(value)) return [];
  return value.map((item) => (item === null || item === undefined ? "" : String(item)));
}

function cellMatrix(value: unknown): string[][] {
  if (!Array.isArray(value)) return [];
  return value.map((row) => (Array.isArray(row) ? strings(row) : [row === null || row === undefined ? "" : String(row)]));
}

/** 把一块的线格式还原成模型；#11 解析出的块（content 字段）与编辑器写的块都接得住。 */
function parseBlock(node: unknown, fallbackId: string): ReportBlock | null {
  if (!isRecord(node)) return null;
  const block_id = typeof node.block_id === "string" && node.block_id ? node.block_id : fallbackId;
  const free = node.free === true ? { free: true } : {};
  const legacy = typeof node.content === "string" ? node.content : "";
  const kind = node.kind;
  if (kind === "FORMULA") return { block_id, ...free, kind, src: String(node.src ?? legacy ?? "") };
  if (kind === "CODE") {
    return {
      block_id,
      ...free,
      kind,
      lang: String(node.lang ?? node.language ?? "python"),
      code: String(node.code ?? legacy ?? ""),
    };
  }
  if (kind === "DATA_TABLE") {
    return {
      block_id,
      ...free,
      kind,
      caption: String(node.caption ?? ""),
      head: strings(node.head),
      rows: cellMatrix(node.rows),
    };
  }
  if (kind === "CIRCUIT_IMAGE" || kind === "WAVEFORM_IMAGE") {
    return { block_id, ...free, kind, caption: String(node.caption ?? ""), file: fileRef(node.file) };
  }
  if (kind === "ATTACHMENT") return { block_id, ...free, kind, file: fileRef(node.file) };
  if (kind === "TEXT" || typeof node.text === "string") {
    return { block_id, ...free, kind: "TEXT", text: String(node.text ?? legacy) };
  }
  return null;
}

function parseBlocks(sectionNode: unknown, key: string): ReportBlock[] {
  if (!isRecord(sectionNode)) return [];
  const raw = sectionNode.blocks;
  if (Array.isArray(raw)) {
    return raw
      .map((item, index) => parseBlock(item, `${key}-${index}`))
      .filter((item): item is ReportBlock => item !== null);
  }
  // 兼容只读预览期的旧形状 sections[key].text：转成单个文本块，id 由章节 key 派生所以稳定。
  if (typeof sectionNode.text === "string") {
    return [{ block_id: `legacy-${key}`, kind: "TEXT", text: sectionNode.text }];
  }
  return [];
}

export interface TemplateSectionLike {
  key: string;
  title?: string | null;
  required?: boolean;
  answer_type?: string | null;
  sort_order?: number | null;
}

/**
 * 正文 + 生效模板 → 章节模型。模板章节恒在（缺正文就空块起步），
 * 正文里多出来的 key 作为自由章节保留——学生写过的东西不能因为结构不认识就丢掉。
 */
export function toSectionModel(
  content: ReportContent | null | undefined,
  templateSections: TemplateSectionLike[],
): SectionModel[] {
  const entries = new Map(sectionEntries(content));
  const models: SectionModel[] = [...templateSections]
    .sort((left, right) => (left.sort_order ?? 0) - (right.sort_order ?? 0))
    .map((section) => {
      const node = entries.get(section.key);
      const answerType = isBlockKind(section.answer_type) ? section.answer_type : "TEXT";
      const blocks = node === undefined ? [] : parseBlocks(node, section.key);
      entries.delete(section.key);
      return {
        key: section.key,
        title: section.title ?? section.key,
        required: Boolean(section.required),
        locked: true,
        answerType,
        blocks,
      };
    });

  for (const [key, node] of entries) {
    if (!isRecord(node)) continue;
    const blocks = parseBlocks(node, key);
    const answerType = blocks.find((block) => block.kind !== "TEXT")?.kind ?? "TEXT";
    models.push({
      key,
      title: typeof node.title === "string" && node.title ? node.title : key,
      required: false,
      locked: false,
      answerType,
      blocks,
    });
  }
  return models;
}

/** 模型 → 正文。键序固定（block_id/kind 在前，内容字段按 #35 第 1 节），纯文本口径才可复现。 */
export function fromSectionModel(models: SectionModel[]): ReportContent {
  const sections: Record<string, unknown> = {};
  for (const model of models) {
    const node: Record<string, unknown> = {};
    if (!model.locked) node.title = model.title;
    node.blocks = model.blocks.map(serializeBlock);
    sections[model.key] = node;
  }
  return { sections };
}

function serializeBlock(block: ReportBlock): Record<string, unknown> {
  const base: Record<string, unknown> = { block_id: block.block_id, kind: block.kind };
  if (block.free) base.free = true;
  switch (block.kind) {
    case "FORMULA":
      return { ...base, src: block.src };
    case "CODE":
      return { ...base, lang: block.lang, code: block.code };
    case "DATA_TABLE":
      return { ...base, caption: block.caption, head: block.head, rows: block.rows };
    case "CIRCUIT_IMAGE":
    case "WAVEFORM_IMAGE":
      return { ...base, caption: block.caption, file: serializeFile(block.file) };
    case "ATTACHMENT":
      return { ...base, file: serializeFile(block.file) };
    default:
      return { ...base, text: block.text };
  }
}

function serializeFile(file: BlockFileRef | null): Record<string, unknown> | null {
  if (!file) return null;
  return { file_id: file.file_id, name: file.name, size_bytes: file.size_bytes, content_type: file.content_type };
}

/** 与后端 `content_bytes` 同口径：序列化后 UTF-8 字节数，不是存储占用。 */
export function contentBytes(content: unknown): number {
  const text = JSON.stringify(content ?? null) ?? "null";
  return new TextEncoder().encode(text).length;
}

/* ---------------------------------------------------------------- 纯文本（与后端对齐） */

function inlineText(node: unknown): string {
  if (typeof node === "string") return node;
  if (isRecord(node)) {
    if (typeof node.text === "string" && !("content" in node)) return node.text;
    const parts: string[] = [];
    for (const key of TEXT_FIELD_KEYS) {
      if (key in node) parts.push(inlineText(node[key]));
    }
    return parts.join("");
  }
  if (Array.isArray(node)) return node.map(inlineText).join("");
  return "";
}

/**
 * 深度优先取文本叶子，块与块之间用 `\n` 拼接。
 *
 * 三处与直觉不同的地方是后段实现的行为，这里照搬而不是"修正"：
 * 表格是逐格一行（空单元格因此也占一行但值为空串被丢弃）、`code.lang` 与 `file.name`
 * 会进纯文本（忽略集里只有 `language`/`file_id`）。证据偏移两边一致比文案好看重要。
 */
export function sectionPlainText(sectionNode: unknown): string {
  const blocks: string[] = [];

  const walk = (node: unknown): void => {
    if (typeof node === "string") {
      if (node) blocks.push(node);
      return;
    }
    if (isRecord(node)) {
      const type = node.type;
      if (type === "text" && typeof node.text === "string") {
        if (node.text) blocks.push(node.text);
        return;
      }
      if ((type === "paragraph" || type === "heading" || type === "codeBlock") && "content" in node) {
        const text = inlineText(node.content);
        if (text) blocks.push(text);
        return;
      }
      if (Array.isArray(node.blocks)) {
        for (const item of node.blocks) walk(item);
        return;
      }
      if (Array.isArray(node.content)) {
        for (const item of node.content) walk(item);
        return;
      }
      if (typeof node.content === "string") {
        if (node.content) blocks.push(node.content);
        return;
      }
      if (typeof node.text === "string") {
        if (node.text) blocks.push(node.text);
        return;
      }
      for (const [key, value] of Object.entries(node)) {
        if (IGNORED_SECTION_KEYS.has(key)) continue;
        if (key === "rows" || key === "items" || key === "children" || isRecord(value) || Array.isArray(value) || typeof value === "string") {
          walk(value);
        }
      }
      return;
    }
    if (Array.isArray(node)) {
      for (const item of node) walk(item);
    }
  };

  walk(sectionNode);
  return blocks.join("\n");
}

/* ---------------------------------------------------------------- 图表编号 */

export interface BlockNumber {
  /** 图 = 电路图 + 波形图共用一个序列；表 = 数据表格。 */
  kind: "figure" | "table";
  ordinal: number;
  prefix: string;
}

/**
 * 按文档顺序（章节序 × 块序）派生图/表编号，空态块也占号。
 * 编号不入库、不进证据定位口径，增删或重排后整篇重算。
 */
export function blockNumbers(models: SectionModel[]): Map<string, BlockNumber> {
  const numbers = new Map<string, BlockNumber>();
  let figure = 0;
  let table = 0;
  for (const model of models) {
    for (const block of model.blocks) {
      if (block.kind === "CIRCUIT_IMAGE" || block.kind === "WAVEFORM_IMAGE") {
        figure += 1;
        numbers.set(block.block_id, { kind: "figure", ordinal: figure, prefix: "图" });
      } else if (block.kind === "DATA_TABLE") {
        table += 1;
        numbers.set(block.block_id, { kind: "table", ordinal: table, prefix: "表" });
      }
    }
  }
  return numbers;
}

export function numberLabel(number: BlockNumber | undefined): string {
  return number ? `${number.prefix} ${number.ordinal}` : "";
}

/* ---------------------------------------------------------------- 块校验（#35 第 2 节冻结文案） */

export type BlockValidation = { ok: true } | { ok: false; message: string };

const CODE_BRACKETS: Record<string, string> = { ")": "(", "]": "[", "}": "{" };

/**
 * MATLAB 的 `'` 既开字符串，又是共轭转置：`A'`、`A.'`、`x(1)'` 后面没有成对引号。
 * 前一个非空白字符若是操作数，这一撇就是转置，按普通字符放行，不能当字符串吞掉整行。
 */
function matlabTranspose(code: string, index: number): boolean {
  let prev = index - 1;
  while (prev >= 0 && /\s/.test(code[prev])) prev -= 1;
  // 不把 `'` 算作操作数：`['a' 'b']` 里第二个引号是新的字符串，不是对前一个字符串求转置。
  return prev >= 0 && /[\w.)\]}]/.test(code[prev]);
}

/**
 * 去掉字符串与注释，只留代码骨架（#35 第 2 节：括号配对只看字符串与注释之外）。
 *
 * 注释符随语言走：Python 是 #、MATLAB 是 %、C 是 // 与块注释。
 * 早先只剥 #，C 的 `int a[2]; // ]` 会被误判成"括号不配对"。
 */
function codeOutsideLiterals(code: string, lang: string): string {
  const cLike = lang === "c" || lang === "cpp";
  let out = "";
  let index = 0;
  while (index < code.length) {
    const char = code[index];
    if (cLike && char === "/" && code[index + 1] === "*") {
      const end = code.indexOf("*/", index + 2);
      index = end < 0 ? code.length : end + 2;
      continue;
    }
    if (cLike && char === "/" && code[index + 1] === "/") {
      const end = code.indexOf("\n", index);
      index = end < 0 ? code.length : end;
      continue;
    }
    if (!cLike && char === (lang === "matlab" ? "%" : "#")) {
      const end = code.indexOf("\n", index);
      index = end < 0 ? code.length : end;
      continue;
    }
    if (lang === "matlab" && char === "'" && matlabTranspose(code, index)) {
      out += char;
      index += 1;
      continue;
    }
    if (char === '"' || char === "'") {
      // Python 的三引号跨行串（文档字符串）整段跳过，否则里面的括号会被当真。
      const triple = code.startsWith(char.repeat(3), index);
      const close = triple ? char.repeat(3) : char;
      index += close.length;
      while (index < code.length) {
        if (!triple && code[index] === "\\") {
          index += 2;
          continue;
        }
        // MATLAB 字符串里连写两个引号表示一个引号（'it''s'），不能当成字符串结束。
        if (lang === "matlab" && !triple && code.startsWith(char.repeat(2), index)) {
          index += 2;
          continue;
        }
        if (code.startsWith(close, index)) {
          index += close.length;
          break;
        }
        index += 1;
      }
      continue;
    }
    out += char;
    index += 1;
  }
  return out;
}

function codeProblem(code: string, lang: string): string | null {
  if (!code.trim()) return "代码不能为空。";
  const stripped = codeOutsideLiterals(code, lang);
  const stack: string[] = [];
  for (const char of stripped) {
    if (char === "(" || char === "[" || char === "{") stack.push(char);
    else if (CODE_BRACKETS[char]) {
      const opener = stack.pop();
      if (opener !== CODE_BRACKETS[char]) return `括号不配对：${char}。`;
    }
  }
  if (stack.length) return `括号未闭合：${stack[stack.length - 1]}。`;
  return null;
}

export function validateBlock(block: ReportBlock): BlockValidation {
  switch (block.kind) {
    case "TEXT":
      if (!block.text.trim()) return { ok: false, message: "内容不能为空，先写一点再预览。" };
      if (codePointLength(block.text) > MAX_TEXT_CODEPOINTS) {
        return { ok: false, message: `单块文本超过 ${MAX_TEXT_CODEPOINTS} 字上限，请拆成多个块。` };
      }
      return { ok: true };
    case "FORMULA": {
      const problem = formulaProblem(block.src);
      return problem ? { ok: false, message: problem } : { ok: true };
    }
    case "CODE": {
      const problem = codeProblem(block.code, block.lang);
      return problem ? { ok: false, message: problem } : { ok: true };
    }
    case "DATA_TABLE": {
      if (!block.caption.trim()) return { ok: false, message: "表题不能为空（格式规范：表 n + 表题）。" };
      const blankColumn = block.head.findIndex((cell) => !cell.trim());
      if (blankColumn >= 0) return { ok: false, message: `表头第 ${blankColumn + 1} 列为空。` };
      const duplicate = block.head.find((cell, cellIndex) => block.head.indexOf(cell) !== cellIndex);
      if (duplicate) return { ok: false, message: `表头列名重复：${duplicate}。` };
      return { ok: true };
    }
    case "CIRCUIT_IMAGE":
    case "WAVEFORM_IMAGE":
      if (!block.file) return { ok: false, message: "请先上传图片。" };
      if (!block.caption.trim()) return { ok: false, message: "图题不能为空（格式规范：图 n + 图题）。" };
      return { ok: true };
    case "ATTACHMENT":
      if (!block.file) return { ok: false, message: "请先上传附件。" };
      return { ok: true };
    default:
      return { ok: true };
  }
}

/** 空态判定（进入预览态之前）：与校验不同，只看有没有内容。 */
export function isEmptyBlock(block: ReportBlock): boolean {
  switch (block.kind) {
    case "TEXT":
      return !block.text.trim();
    case "FORMULA":
      return !block.src.trim();
    case "CODE":
      return !block.code.trim();
    case "DATA_TABLE":
      return !block.caption.trim() && block.head.every((cell) => !cell.trim());
    case "CIRCUIT_IMAGE":
    case "WAVEFORM_IMAGE":
      return !block.file;
    case "ATTACHMENT":
      return !block.file;
    default:
      return false;
  }
}

/* ---------------------------------------------------------------- 必要项门槛 */

export interface SectionProgress {
  key: string;
  title: string;
  required: boolean;
  done: boolean;
  /** 未完成时给学生的下一步：还缺哪一类块。 */
  hint: string;
}

/**
 * 必要项完成度：模板 required 章节里，至少有一个与 answer_type 同类的内容块通过校验。
 * 这是前端产品门槛（#34 第 3 节），后端提交闸不查正文；自由块不参与判定。
 */
export function sectionProgress(models: SectionModel[]): SectionProgress[] {
  return models.map((model) => {
    const needed = model.blocks.filter((block) => block.kind === model.answerType);
    const done = needed.some((block) => validateBlock(block).ok);
    return {
      key: model.key,
      title: model.title,
      required: model.required,
      done,
      hint: done ? "" : model.required ? `${model.title}：还缺一个${ANSWER_TYPE_HINT[model.answerType]}内容块` : "",
    };
  });
}

export const ANSWER_TYPE_HINT: Record<ReportBlockKind, string> = {
  TEXT: "文本",
  FORMULA: "公式",
  DATA_TABLE: "数据表格",
  CIRCUIT_IMAGE: "电路图",
  WAVEFORM_IMAGE: "波形图",
  CODE: "代码",
  ATTACHMENT: "附件",
};

export function requiredProgress(
  models: SectionModel[],
): { done: number; total: number; missing: SectionProgress[] } {
  const progress = sectionProgress(models);
  const required = progress.filter((item) => item.required);
  const missing = required.filter((item) => !item.done);
  return { done: required.length - missing.length, total: required.length, missing };
}

/** 提交前的本地容量闸：与后端同一字节口径，超限先在这里拦下。 */
export function contentSizeProblem(content: ReportContent): string | null {
  const bytes = contentBytes(content);
  if (bytes > MAX_CONTENT_BYTES) {
    return `正文 ${bytes} 字节，超过 ${MAX_CONTENT_BYTES} 字节上限，请精简或拆成附件。`;
  }
  return null;
}

/** 章节 key 的合法性：证据定位按 key 落点，超长的键后端结构校验也会拒绝。 */
export function sectionKeyProblem(key: string): string | null {
  if (!key) return "章节 key 不能为空。";
  if (key.length > MAX_SECTION_KEY_LENGTH) {
    return `章节 key 超过 ${MAX_SECTION_KEY_LENGTH} 字符：${key.slice(0, 16)}…`;
  }
  return null;
}
