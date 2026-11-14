import type { ThemeConfig } from "antd";

/**
 * 设计令牌插槽：色板、间距、字号与状态色归 #33 设计系统与 #41 状态视觉语言，
 * B 线不自造视觉语言，只保证 #33 交付时有一个确定要改的地方。
 * cssVar 是工程选择（令牌可被运行时覆盖，也便于 #44 的角色入口做主题切换），不是设计选择。
 */
export const antdTheme: ThemeConfig = {
  cssVar: true,
  token: {},
};
