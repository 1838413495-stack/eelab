import type { ReactNode } from "react";

const listStyle: React.CSSProperties = { listStyle: "none", margin: "8px 0 0", padding: 0 };

const rowStyle: React.CSSProperties = {
  display: "flex",
  justifyContent: "space-between",
  alignItems: "center",
  gap: 12,
  padding: "12px 0",
  borderBottom: "1px solid var(--eelab-color-neutral-border-subtle)",
};

/**
 * 三端首页占位列表的行结构：antd 6 已弃用 List，完整页面归 #21/#25/#29/#31 时用正式组件重写。
 * 分隔线取设计 token 变量（design-system 10.4），不自造颜色。
 */
export default function PlaceholderRows({ rows, empty }: { rows: ReactNode[]; empty: string }) {
  return (
    <ul style={listStyle}>
      {rows.length === 0 ? <li style={{ padding: "12px 0" }}>{empty}</li> : null}
      {rows}
    </ul>
  );
}

export function PlaceholderRow({ children }: { children: ReactNode }) {
  return <li style={rowStyle}>{children}</li>;
}
