import type { ReportBlockKind } from "@/features/reportContent";

/**
 * 节点名与块类型的映射（docs/content-blocks.md 第 5 节）。
 *
 * 单独一个叶子模块：schema 要引 NodeView、NodeView 要引序列化、序列化要认节点名，
 * 映射留在 schema 里就会转成一个循环。这里不放任何行为，只有名字。
 */

export const SECTION_NODE = "reportSection";
export const BLOCK_GROUP = "reportBlock";

/** 七类块一类一节点；kind ↔ 节点名的映射只在这里维护一次。 */
export const BLOCK_NODE_BY_KIND: Record<ReportBlockKind, string> = {
  TEXT: "reportTextBlock",
  FORMULA: "reportFormulaBlock",
  CODE: "reportCodeBlock",
  DATA_TABLE: "reportDataTableBlock",
  CIRCUIT_IMAGE: "reportCircuitImageBlock",
  WAVEFORM_IMAGE: "reportWaveformImageBlock",
  ATTACHMENT: "reportAttachmentBlock",
};

export const BLOCK_KIND_BY_NODE: Record<string, ReportBlockKind> = Object.fromEntries(
  Object.entries(BLOCK_NODE_BY_KIND).map(([kind, name]) => [name, kind as ReportBlockKind]),
);
