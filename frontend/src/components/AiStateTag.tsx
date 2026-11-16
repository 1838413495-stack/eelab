import { Space, Typography } from "antd";
import type { UncertaintyRecordRead } from "@/api/modules/aiReviews";
import { formatDateTime } from "@/features/datetime";
import {
  RESOLVED_STATUS_ICON,
  RESOLVED_STATUS_LABEL,
  RESOLVED_STATUS_TONE,
  SEVERITY_LABEL,
  SEVERITY_TONE,
  severityIcon,
  uncertaintyCodeIcon,
  uncertaintyCodeLabel,
} from "@/features/aiState";
import StatusTag from "@/components/StatusTag";

/**
 * 疑点标签组（docs/ai-visual-language.md 第 2、3.3 节）：严重度 + code + 处置态与留痕。
 * 未处置不贴标签——可操作入口由调用方在场，这里只负责"是什么、多严重、处置过没有"。
 */
export default function UncertaintyTags({
  uncertainty,
  resolverLabel,
}: {
  uncertainty: UncertaintyRecordRead;
  /** 处置人姓名；取不到时退回 `#id`，留痕不能因为查不到名字就消失。 */
  resolverLabel?: string | null;
}) {
  const CodeIcon = uncertaintyCodeIcon(uncertainty.code);
  const SeverityIcon = severityIcon(uncertainty.severity);
  const resolved = uncertainty.status !== "UNRESOLVED";
  const resolvedBy = uncertainty.resolved_by == null
    ? null
    : resolverLabel ?? `#${uncertainty.resolved_by}`;

  return (
    <Space size={6} wrap>
      <StatusTag tone={SEVERITY_TONE[uncertainty.severity]} icon={<SeverityIcon />}>
        {SEVERITY_LABEL[uncertainty.severity]}
      </StatusTag>
      <Space size={4} style={{ alignItems: "center" }}>
        {CodeIcon ? <CodeIcon /> : null}
        <Typography.Text strong>{uncertaintyCodeLabel(uncertainty.code)}</Typography.Text>
      </Space>
      {resolved ? (
        <StatusTag tone={RESOLVED_STATUS_TONE[uncertainty.status as "ACCEPTED" | "OVERRIDDEN"]} icon={<ResolvedIcon status={uncertainty.status} />}>
          {RESOLVED_STATUS_LABEL[uncertainty.status as "ACCEPTED" | "OVERRIDDEN"]}
        </StatusTag>
      ) : null}
      {resolved ? (
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          {resolvedBy ? `${resolvedBy} · ` : ""}
          {formatDateTime(uncertainty.resolved_at)}
        </Typography.Text>
      ) : null}
    </Space>
  );
}

function ResolvedIcon({ status }: { status: UncertaintyRecordRead["status"] }) {
  const Icon = status === "UNRESOLVED" ? null : RESOLVED_STATUS_ICON[status];
  return Icon ? <Icon /> : null;
}
