import { Extension } from "@tiptap/core";
import type { CommandProps } from "@tiptap/core";
import type { Node as ProseMirrorNode } from "@tiptap/pm/model";
import { NodeSelection, TextSelection } from "@tiptap/pm/state";
import type { Transaction } from "@tiptap/pm/state";
import {
  emptyBlock,
  newFreeSectionKey,
  type ReportBlock,
  type ReportBlockKind,
} from "@/features/reportContent";
import { BLOCK_NODE_BY_KIND, SECTION_NODE } from "./nodeNames";
import { sectionsFromDoc } from "./serialize";

/**
 * 编辑器命令（docs/content-blocks.md 第 5 节）。
 *
 * 命令只改 doc，不碰线格式：正文由 serialize.ts 在保存/提交那一刻派生，
 * 四态与编号都是渲染期算出来的，所以这里没有"设置错误态"或"写编号"的命令。
 */

declare module "@tiptap/core" {
  interface Commands<ReturnType> {
    reportBlocks: {
      /** 在指定章节末尾插一块，新块一律空态且可删除（#35 第 3 节）。 */
      insertBlock: (sectionKey: string, kind: ReportBlockKind) => ReturnType;
      /** 改块的内容字段：NodeView 的输入落到这里，blockId 不参与修改。 */
      setBlockAttrs: (blockId: string, patch: Record<string, unknown>) => ReturnType;
      /** 只删自由块；模板预置与导入块删掉会破坏证据锚点，命令直接失败。 */
      removeBlock: (blockId: string) => ReturnType;
      addFreeSection: (title?: string) => ReturnType;
      removeFreeSection: (sectionKey: string) => ReturnType;
      setSectionTitle: (sectionKey: string, title: string) => ReturnType;
      focusSection: (sectionKey: string) => ReturnType;
      /** 辅助检查「定位」：选区落到具体块并滚进视口（#24）。 */
      focusBlock: (blockId: string) => ReturnType;
    };
  }
}

interface NodeLocation {
  pos: number;
  node: ProseMirrorNode;
}

function findSection(props: CommandProps, sectionKey: string): NodeLocation | null {
  let target: NodeLocation | null = null;
  props.state.doc.forEach((node, offset) => {
    if (node.type.name === SECTION_NODE && node.attrs.key === sectionKey) target = { pos: offset, node };
  });
  return target;
}

function findBlock(props: CommandProps, blockId: string): NodeLocation | null {
  let target: NodeLocation | null = null;
  props.state.doc.descendants((node, pos) => {
    if (target) return false;
    if (node.type.name !== SECTION_NODE && node.attrs.blockId === blockId) {
      target = { pos, node };
      return false;
    }
    return true;
  });
  return target;
}

function contentAttributes(block: ReportBlock): Record<string, unknown> {
  switch (block.kind) {
    case "FORMULA":
      return { src: block.src };
    case "CODE":
      return { lang: block.lang, code: block.code };
    case "DATA_TABLE":
      return { caption: block.caption, head: block.head, rows: block.rows };
    case "CIRCUIT_IMAGE":
    case "WAVEFORM_IMAGE":
      return { caption: block.caption, file: block.file };
    case "ATTACHMENT":
      return { file: block.file };
    default:
      return {};
  }
}

function createBlock(props: CommandProps, block: ReportBlock): ProseMirrorNode | null {
  const type = props.editor.schema.nodes[BLOCK_NODE_BY_KIND[block.kind]];
  if (!type) return null;
  const attrs = { blockId: block.block_id, free: block.free === true, ...contentAttributes(block) };
  // 文本块是唯一有内联内容的类型；空文本用无内容的节点表示，序列化回来仍是空串。
  if (block.kind === "TEXT" && block.text) return type.create(attrs, props.editor.schema.text(block.text));
  return type.create(attrs);
}

/**
 * 派发前的统一包装。
 *
 * `preventClearDocument` 不是可选的：报告刚打开时全篇都没有文字，ProseMirror 的初始选择是
 * AllSelection，Tiptap 的 clearDocument 插件会把"全选状态下的一次改动"当成"清格式重打"，
 * 用 schema 默认值重建节点——blockId 与 free 会被静默抹掉，证据锚点和对删除的判定一起失效。
 * 正文的所有改动都走这里，插件就没机会插手。
 */
function dispatch(props: CommandProps, tr: Transaction): void {
  if (props.dispatch) props.dispatch(tr.setMeta("preventClearDocument", true));
}

export const ReportCommands = Extension.create({
  name: "reportCommands",

  addCommands: () => ({
    insertBlock:
      (sectionKey, kind) =>
      (props) => {
        const section = findSection(props, sectionKey);
        if (!section) return false;
        const node = createBlock(props, emptyBlock(kind, true));
        if (!node) return false;
        // 章节末尾 = 节点起点 + 尺寸 - 1（闭合 token 之前）。
        const at = section.pos + section.node.nodeSize - 1;
        const tr = props.tr.insert(at, node);
        // 落到新块内：既是 #35 的"插入后定位"，也让选择离开 AllSelection，第一次敲字不会被当清格式。
        if (kind === "TEXT") tr.setSelection(TextSelection.near(tr.doc.resolve(at + 1)));
        dispatch(props, tr);
        return true;
      },

    setBlockAttrs:
      (blockId, patch) =>
      (props) => {
        const block = findBlock(props, blockId);
        if (!block) return false;
        dispatch(props, props.tr.setNodeMarkup(block.pos, undefined, { ...block.node.attrs, ...patch }));
        return true;
      },

    removeBlock:
      (blockId) =>
      (props) => {
        const block = findBlock(props, blockId);
        if (!block || block.node.attrs.free !== true) return false;
        dispatch(props, props.tr.delete(block.pos, block.pos + block.node.nodeSize));
        return true;
      },

    addFreeSection:
      (title) =>
      (props) => {
        const type = props.editor.schema.nodes[SECTION_NODE];
        if (!type) return false;
        const models = sectionsFromDoc(props.state.doc.toJSON());
        const textBlock = createBlock(props, emptyBlock("TEXT", true));
        const node = type.create(
          {
            key: newFreeSectionKey(models),
            title: title?.trim() || "补充章节",
            required: false,
            locked: false,
            answerType: "TEXT",
            free: true,
          },
          textBlock ? [textBlock] : [],
        );
        const at = props.state.doc.content.size;
        const tr = props.tr.insert(at, node);
        if (textBlock) tr.setSelection(TextSelection.near(tr.doc.resolve(at + 2)));
        dispatch(props, tr);
        return true;
      },

    removeFreeSection:
      (sectionKey) =>
      (props) => {
        const section = findSection(props, sectionKey);
        if (!section || section.node.attrs.locked === true) return false;
        dispatch(props, props.tr.delete(section.pos, section.pos + section.node.nodeSize));
        return true;
      },

    setSectionTitle:
      (sectionKey, title) =>
      (props) => {
        const section = findSection(props, sectionKey);
        if (!section || section.node.attrs.locked === true || !title.trim()) return false;
        dispatch(props, props.tr.setNodeMarkup(section.pos, undefined, { ...section.node.attrs, title: title.trim() }));
        return true;
      },

    focusSection:
      (sectionKey) =>
      (props) => {
        const section = findSection(props, sectionKey);
        if (!section) return false;
        // 空章节里没有一个可选中的文本位置，near 会就近落到可编辑处，比硬造 TextSelection 稳。
        const inside = Math.min(section.pos + 1, props.state.doc.content.size);
        dispatch(props, props.tr.setSelection(TextSelection.near(props.state.doc.resolve(inside))));
        return true;
      },

    focusBlock:
      (blockId) =>
      (props) => {
        const block = findBlock(props, blockId);
        if (!block) return false;
        // 文本块落到块内可接着敲；原子块（公式/代码/图/表）用 NodeSelection 选中整块。
        const selection = block.node.isTextblock
          ? TextSelection.near(props.state.doc.resolve(block.pos + 1))
          : NodeSelection.create(props.state.doc, block.pos);
        dispatch(props, props.tr.setSelection(selection).scrollIntoView());
        return true;
      },
  }),
});
