import { useState } from "react";
import { Button, Space, Typography } from "antd";
import type { TaskDraftFieldRead } from "@/api/modules/taskDrafts";
import { TASK_FIELD_LABEL, TASK_FIELD_STATUS_LABEL } from "@/features/taskDraft";
import {
  PROVENANCE_LABEL,
  fieldStatusTone,
  formatConfidence,
  provenanceOf,
} from "@/features/aiState";
import { tokens } from "@/design/tokens";
import StatusTag from "@/components/StatusTag";
import type { StatusTone } from "@/components/StatusTag";

/**
 * 六字段审核卡（#26，视觉规范 docs/ai-visual-language.md 第 1、2 节）：
 * L1 来源决定卡体——AI 草案＝品牌青绿虚线「AI 生成 · 未确认」，教师修订＝成功绿实线「教师为准」；
 * L3 状态只进标签（MISSING 取样绿、UNCERTAIN 红、PRESENT 随来源），不再给卡体上色。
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

export default function TaskFieldReviewCard({ field, edited, locked, onEdit }: Props) {
  const [expanded, setExpanded] = useState(false);
  const origin = provenanceOf(edited);
  const accent = origin === "teacher" ? tokens.color.status.success.fg : tokens.color.brand.primary;
  // 浅底上的文字用 softText：primary 在 primarySoft 上只有 4.39:1，达不到正文 AA。
  const accentText =
    origin === "teacher" ? tokens.color.status.success.fg : tokens.color.brand.primarySoftText;
  const tone: StatusTone = fieldStatusTone(field.status, origin);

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
            <Typography.Text strong style={{ color: accentText }}>
              {TASK_FIELD_LABEL[field.field_kind]}
            </Typography.Text>
            <StatusTag tone={tone}>{TASK_FIELD_STATUS_LABEL[field.status]}</StatusTag>
            <Typography.Text
              style={{
                fontSize: 12,
                color: origin === "teacher" ? tokens.color.status.success.fg : tokens.color.brand.primarySoftText,
              }}
            >
              {PROVENANCE_LABEL[origin]}
            </Typography.Text>
          </Space>
          {!locked ? (
            <Button size="small" type="link" style={{ color: accentText }} onClick={() => onEdit(field)}>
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
