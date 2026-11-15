import { Extension, Node, mergeAttributes } from "@tiptap/core";
import type { Attribute, Attributes, Node as TiptapNode } from "@tiptap/core";
import { ANSWER_TYPE_HINT, type ReportBlockKind } from "@/features/reportContent";
import { BLOCK_GROUP, BLOCK_NODE_BY_KIND, SECTION_NODE } from "./nodeNames";
import { blockNodeView, sectionNodeView } from "./nodeViews";

/**
 * #22 编辑器的 ProseMirror schema（docs/content-blocks.md 第 5 节）。
 *
 * 线格式 `content.sections[key].blocks[]` 才是权威，doc 只是它的可编辑投影：
 * 章节节点带 key/title/required/locked，块节点带 blockId 与该类型的内容字段，
 * 因此来回转换是无损的（见 serialize.ts 的往返测试）。
 *
 * 这里刻意不开放富文本结构：标题、列表、引用、行内代码、硬换行都不在正文 JSON 的形状里，
 * 允许它们进来只会在序列化时静默丢内容。KaTeX 与 CodeMirror（#23）只换挂在节点上的 NodeView，
 * 下面这几条 content 表达式与字段一个都不动——线格式不因渲染库而变。
 */

function dataTag(name: string): string {
  return `data-${name.replace(/[A-Z]/g, (char) => `-${char.toLowerCase()}`)}`;
}

/** 字符串属性：DOM 往返只为编辑器内复制粘贴服务，序列化走 JSON 不经过这里。 */
function stringAttribute(name: string, tag = dataTag(name), fallback = ""): Attribute {
  return {
    default: fallback,
    parseHTML: (element) => element.getAttribute(tag) ?? fallback,
    renderHTML: (attributes) => ({ [tag]: String(attributes[name] ?? fallback) }),
  };
}

function booleanAttribute(name: string, fallback = false): Attribute {
  const tag = dataTag(name);
  return {
    default: fallback,
    parseHTML: (element) => element.getAttribute(tag) === "true",
    renderHTML: (attributes) => ({ [tag]: attributes[name] ? "true" : "false" }),
  };
}

/** 二维表头/单元格与文件引用是结构化值，属性里以 JSON 串过 DOM。 */
function jsonAttribute<T>(name: string, fallback: T): Attribute {
  const tag = dataTag(name);
  return {
    default: fallback,
    parseHTML: (element) => {
      const raw = element.getAttribute(tag);
      if (raw == null) return fallback;
      try {
        return JSON.parse(raw) as T;
      } catch {
        return fallback;
      }
    },
    renderHTML: (attributes) => ({ [tag]: JSON.stringify(attributes[name] ?? fallback) }),
  };
}

function blockIdentityAttributes(): Attributes {
  return {
    blockId: stringAttribute("blockId"),
    // 删除入口只认这个标记：模板预置与教师导入的块不带 free，刷新后依然删不掉。
    free: booleanAttribute("free"),
  };
}

interface BlockNodeConfig {
  name: string;
  kind: ReportBlockKind;
  /** 除 blockId/free 外，该类型在线格式里携带的内容字段。 */
  content?: Attributes;
  /** 文本块是唯一直接敲字的类型；其余类型的编辑界面是 NodeView 的事（#23/#35）。 */
  editable?: boolean;
}

function createBlockNode(config: BlockNodeConfig): TiptapNode {
  const editable = config.editable === true;
  return Node.create({
    name: config.name,
    group: BLOCK_GROUP,
    ...(editable ? { content: "inline*", marks: "" } : { atom: true }),
    // 四态与各类编辑器都挂在 NodeView 上（#35 第 2/5 节）；节点本身只管形状。
    addNodeView: () => blockNodeView(config.kind),
    parseHTML: () => [{ tag: `div[data-block-kind="${config.kind}"]` }],
    renderHTML: ({ HTMLAttributes }) => [
      "div",
      mergeAttributes(
        {
          "data-block-kind": config.kind,
          // 只给渲染期看的人话标签：#35 的块 NodeView 落地后由视图自己出标题，这里不入库也不参与解析。
          "data-block-label": ANSWER_TYPE_HINT[config.kind],
        },
        HTMLAttributes,
      ),
      ...(editable ? [0] : []),
    ],
    addAttributes: () => ({ ...blockIdentityAttributes(), ...(config.content ?? {}) }),
  });
}

const BLOCK_NODES: TiptapNode[] = [
  createBlockNode({ name: BLOCK_NODE_BY_KIND.TEXT, kind: "TEXT", editable: true }),
  createBlockNode({
    name: BLOCK_NODE_BY_KIND.FORMULA,
    kind: "FORMULA",
    content: { src: stringAttribute("src") },
  }),
  createBlockNode({
    name: BLOCK_NODE_BY_KIND.CODE,
    kind: "CODE",
    content: { lang: stringAttribute("lang", dataTag("lang"), "python"), code: stringAttribute("code") },
  }),
  createBlockNode({
    name: BLOCK_NODE_BY_KIND.DATA_TABLE,
    kind: "DATA_TABLE",
    content: {
      caption: stringAttribute("caption"),
      head: jsonAttribute<string[]>("head", []),
      rows: jsonAttribute<string[][]>("rows", []),
    },
  }),
  createBlockNode({
    name: BLOCK_NODE_BY_KIND.CIRCUIT_IMAGE,
    kind: "CIRCUIT_IMAGE",
    content: {
      caption: stringAttribute("caption"),
      file: jsonAttribute<Record<string, unknown> | null>("file", null),
    },
  }),
  createBlockNode({
    name: BLOCK_NODE_BY_KIND.WAVEFORM_IMAGE,
    kind: "WAVEFORM_IMAGE",
    content: {
      caption: stringAttribute("caption"),
      file: jsonAttribute<Record<string, unknown> | null>("file", null),
    },
  }),
  createBlockNode({
    name: BLOCK_NODE_BY_KIND.ATTACHMENT,
    kind: "ATTACHMENT",
    content: { file: jsonAttribute<Record<string, unknown> | null>("file", null) },
  }),
];

const ReportSection = Node.create({
  name: SECTION_NODE,
  group: "block",
  // 空章节必须能存在：模板章节恒在，学生还没写就是空块数组（#34 第 2 节）。
  content: `${BLOCK_GROUP}*`,
  isolating: true,
  addNodeView: () => sectionNodeView(),
  // 标题头是渲染出来的，不是正文：contentElement 让解析只认 body，往返不会把标题读成学生写的字。
  parseHTML: () => [{ tag: 'div[data-section="true"]', contentElement: "div[data-section-body]" }],
  renderHTML: ({ HTMLAttributes, node }) => [
    "div",
    mergeAttributes({ "data-section": "true", class: "eelab-editor-section" }, HTMLAttributes),
    [
      "div",
      { class: "eelab-editor-section-head" },
      ["span", { class: "eelab-editor-section-title" }, String(node.attrs.title ?? "")],
      [
        "span",
        { class: "eelab-editor-section-kind" },
        node.attrs.locked === true ? "模板章节" : "补充章节",
      ],
    ],
    ["div", { "data-section-body": "", class: "eelab-editor-section-body" }, 0],
  ],
  addAttributes: () => ({
    // key 是证据与批注的锚点，改名即破坏历史，所以只有自由章节允许编辑 title，key 恒不动。
    key: stringAttribute("key", "data-section-key"),
    title: stringAttribute("title"),
    required: booleanAttribute("required"),
    locked: booleanAttribute("locked"),
    answerType: stringAttribute("answerType"),
    free: booleanAttribute("free"),
  }),
});

/** 一次性注册章节 + 七类块的扩展，页面只引这个。 */
export const ReportContentSchema = Extension.create({
  name: "reportContentSchema",
  addExtensions: () => [ReportSection, ...BLOCK_NODES],
});
