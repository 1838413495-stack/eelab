import { createElement } from "react";
import { ReactNodeViewRenderer } from "@tiptap/react";
import type { ReactNodeViewProps } from "@tiptap/react";
import type { ReportBlockKind } from "@/features/reportContent";
import { BlockView } from "./BlockView";
import { SectionView } from "./SectionView";

/**
 * 节点 → 视图的注册工厂单独一层：视图文件只导出组件，改一行样式不会让
 * Fast Refresh 整页重建，学生正在敲的那段字就不会被热更新抹掉。
 */

/** 文本块开 `selectedOnTextSelection`：光标落进去就是"编辑中"，不用先点一个按钮才允许改。 */
export function blockNodeView(kind: ReportBlockKind) {
  return ReactNodeViewRenderer(
    (props: ReactNodeViewProps) => createElement(BlockView, { ...props, kind }),
    kind === "TEXT" ? { selectedOnTextSelection: true } : {},
  );
}

export function sectionNodeView() {
  return ReactNodeViewRenderer(SectionView);
}
