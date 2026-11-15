import { createContext, useContext } from "react";
import type { BlockNumber } from "@/features/reportContent";

/**
 * 图/表编号的渲染期通道（#35 第 4 节）。
 *
 * 编号按文档顺序派生、不入库，所以它只能来自当前这份模型；NodeView 通过
 * `EditorContent` 的 React 树渲染（@tiptap/react 用 portal 挂在同一个根上），
 * 因此这里用 context 递下去，而不是每个块自己遍历一遍 doc——删除别的块时，
 * 本块的 node 引用没变，自己遍历会读到旧号。
 */
export const BlockNumbersContext = createContext<Map<string, BlockNumber>>(new Map());

export function useBlockNumber(blockId: string): BlockNumber | undefined {
  return useContext(BlockNumbersContext).get(blockId);
}
