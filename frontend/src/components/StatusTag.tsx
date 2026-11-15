import type { ReactNode } from "react";
import {
  CheckCircleOutlined,
  CloseCircleOutlined,
  ExclamationCircleOutlined,
  FileTextOutlined,
  SyncOutlined,
} from "@ant-design/icons";
import { tokens } from "@/design/tokens";

export type StatusTone = "neutral" | "processing" | "success" | "warning" | "error";

const DEFAULT_ICON: Record<StatusTone, ReactNode> = {
  neutral: <FileTextOutlined />,
  processing: <SyncOutlined />,
  success: <CheckCircleOutlined />,
  warning: <ExclamationCircleOutlined />,
  error: <CloseCircleOutlined />,
};

/** 状态双通道：文字主 + 线性图标辅，色值取 tokens 状态色，不允许只靠颜色。 */
export default function StatusTag({
  tone,
  icon,
  children,
}: {
  tone: StatusTone;
  icon?: ReactNode;
  children: ReactNode;
}) {
  const color = tokens.color.status[tone];
  return (
    <span
      style={{
        display: "inline-flex",
        alignItems: "center",
        gap: 6,
        padding: "2px 10px",
        fontSize: 12,
        lineHeight: "20px",
        color: color.fg,
        background: color.bg,
        border: `1px solid ${color.border}`,
        borderRadius: tokens.radius.sm,
        whiteSpace: "nowrap",
      }}
    >
      <span style={{ fontSize: 16, display: "inline-flex" }}>{icon ?? DEFAULT_ICON[tone]}</span>
      {children}
    </span>
  );
}
