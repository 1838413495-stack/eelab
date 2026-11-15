import { useState } from "react";
import { Button, Space, Typography } from "antd";
import type { TaskDraftFieldRead } from "@/api/modules/taskDrafts";
import {
  fieldOriginLabel,
  formatConfidence,
  TASK_FIELD_LABEL,
  TASK_FIELD_STATUS_LABEL,
} from "@/features/taskDraft";
import { tokens } from "@/design/tokens";
import StatusTag from "@/components/StatusTag";
import type { StatusTone } from "@/components/StatusTag";

/**
 * 六字段审核卡（#26，视觉规范 ai-visual-language.md 第 1 节）：
 * AI 草案＝加工紫虚线「AI 生成 · 未确认」；教师修订＝成功绿实线「教师为准」；
 * MISSING/UNCERTAIN 的色由状态标签承担（琥珀/红），卡体边框仍随来源。
 * confidence 只作小字辅助，不换算成分数。
 */

interface Props {
  field: TaskDraftFieldRead;
  /** 教师本轮是否改过该字段；改过即「教师为准」绿实线。 */
  edited: boolean;
  /** 草案已确认：只读，隐藏编辑入口。 */
  locked: boolean;
  onEdit: (field: TaskDraftFieldRead) => void;
}

/** 状态标签色：PRESENT 随来源、MISSING 琥珀、UNCERTAIN 红。 */
function statusTone(field: TaskDraftFieldRead): StatusTone {
  if (field.status === "MISSING") return "warning";
  if (field.status === "UNCERTAIN") return "error";
  return "success";
}

export default function TaskFieldReviewCard({ field, edited, locked, onEdit }: Props) {
  const [expanded, setExpanded] = useState(false);
  const origin = edited ? "teacher" : "ai";
  const accent =
    origin === "teacher"
      ? tokens.color.status.success.fg
      : field.status === "MISSING"
        ? tokens.color.status.warning.fg
        : field.status === "UNCERTAIN"
          ? tokens.color.status.error.fg
          : tokens.color.brand.primary;

  return (
    <div
      style={{
        borderColor: accent,
        borderStyle: origin === "teacher" ? "solid" : "dashed",
        borderWidth: 1,
        borderLeftWidth: 3,
        borderRadius: tokens.radius.md,
        background: origin === "teacher" ? tokens.color.status.success.bg : tokens.color.brand.primarySoft,
        padding: "12px 14px",
      }}
    >
      <Space orientation="vertical" size={6} style={{ width: "100%" }}>
        <Space size={8} wrap style={{ width: "100%", justifyContent: "space-between" }}>
          <Space size={8} wrap>
            <Typography.Text strong style={{ color: accent }}>
              {TASK_FIELD_LABEL[field.field_kind]}
            </Typography.Text>
            <StatusTag tone={statusTone(field)}>{TASK_FIELD_STATUS_LABEL[field.status]}</StatusTag>
            <Typography.Text
              style={{
                fontSize: 12,
                color: origin === "teacher" ? tokens.color.status.success.fg : tokens.color.brand.primarySoftText,
              }}
            >
              {fieldOriginLabel(edited)}
            </Typography.Text>
          </Space>
          {!locked ? (
            <Button size="small" type="link" onClick={() => onEdit(field)}>
              修订
            </Button>
          ) : null}
        </Space>

        {field.content ? (
          <Typography.Paragraph style={{ marginBottom: 0, whiteSpace: "pre-wrap" }}>
            {field.content}
          </Typography.Paragraph>
        ) : (
          <Typography.Text type="secondary">（该字段无内容）</Typography.Text>
        )}

        {field.uncertainty_reason ? (
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            疑点：{field.uncertainty_reason}
          </Typography.Text>
        ) : null}

        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          置信度 {formatConfidence(field.confidence)}
          {field.evidences.length ? ` · 证据 ${field.evidences.length} 条` : ""}
        </Typography.Text>

        {field.evidences.length ? (
          <div>
            <Button
              size="small"
              type="text"
              style={{ color: tokens.color.brand.primarySoftText, paddingLeft: 0 }}
              onClick={() => setExpanded((value) => !value)}
            >
              {expanded ? "收起证据" : `查看证据（${field.evidences.length}）`}
            </Button>
            {expanded ? (
              <Space orientation="vertical" size={6} style={{ width: "100%", marginTop: 4 }}>
                {field.evidences.map((item) => (
                  <div
                    key={item.id}
                    style={{
                      borderLeft: `2px dashed ${tokens.color.brand.primary}`,
                      paddingLeft: 10,
                      fontSize: 12,
                      color: tokens.color.neutral.textSecondary,
                    }}
                  >
                    <Typography.Text style={{ fontSize: 12 }}>
                      {item.excerpt ?? "（无摘录）"}
                    </Typography.Text>
                    <div style={{ fontSize: 11 }}>
                      {item.page != null ? `第 ${item.page} 页 · ` : ""}
                      置信度 {formatConfidence(item.confidence)}
                    </div>
                  </div>
                ))}
              </Space>
            ) : null}
          </div>
        ) : null}
      </Space>
    </div>
  );
}
