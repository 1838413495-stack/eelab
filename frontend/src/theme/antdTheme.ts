import type { ThemeConfig } from "antd";
import { eelabTheme } from "@/design/antd-theme";

/**
 * #33 设计令牌（design/antd-theme.ts）与本工程主题的唯一合并点。
 * 令牌本体不在这里改——颜色、间距等调整归 C 线的 tokens.json 单一事实源。
 * 这里拿到的 eelabTheme 已由 tokens.json 派生，不需要再加一层覆盖。
 * 此前工程的 cssVar:true 工程选择在 antd 6 已由默认行为提供，无需覆盖。
 */
export const antdTheme: ThemeConfig = eelabTheme;
