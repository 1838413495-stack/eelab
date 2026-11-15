import { Alert, App, Button, Skeleton, Space, Typography } from "antd";
import { CloseOutlined, ReloadOutlined, SyncOutlined } from "@ant-design/icons";
import { useQuery } from "@tanstack/react-query";
import {
  canReparseReport,
  fetchReportEvents,
  REPORT_STATUS_LABEL,
  REPORT_STATUS_TONE,
} from "@/api/modules/reports";
import { tokens } from "@/design/tokens";
import StatusTag from "@/components/StatusTag";
import { useReportParseProgress } from "@/hooks/useReportParseProgress";

const EVENT_LABEL: Record<string, string> = {
  "report.create": "创建报告",
  "report.submit": "学生提交",
  "report.withdraw": "学生撤回",
  "report.rollback": "回滚版本",
  "report.return": "教师退回",
  "report.confirm": "教师确认",
  "report.publish": "成绩发布",
  "report.reparse": "教师重新解析",
  "report.import": "教师导入",
  "report.anomaly_resolve": "异常处理",
};

const ROLE_LABEL: Record<string, string> = {
  STUDENT: "学生",
  TEACHER: "教师",
  ADMIN: "管理员",
};

import { formatDateTime } from "@/features/datetime";

function formatTime(value: string): string {
  return formatDateTime(value);
}

/**
 * #32 解析进度面板：详情轮询（解析无 SSE），异常给重试入口。
 * reparse 是教师/管理员权限（ReviewerDep），学生只读——canReparse 由路由侧传入。
 */
export default function ReportParseProgress({
  reportId,
  canReparse,
  onClose,
}: {
  reportId: number;
  canReparse: boolean;
  onClose?: () => void;
}) {
  const { modal, message } = App.useApp();
  const { detail, reparse, parsing, openAnomalies } = useReportParseProgress(reportId);
  const data = detail.data;
  const events = useQuery({
    queryKey: ["reports", "events", reportId],
    queryFn: ({ signal }) => fetchReportEvents(reportId, { page: 1, page_size: 8 }, signal),
    refetchInterval: parsing ? 2_000 : false,
  });

  const confirmReparse = () => {
    modal.confirm({
      title: "重新解析这份报告？",
      content: "将把报告重新排入解析队列，并清零上一轮重试预算。进度会在下方自动刷新。",
      okText: "重新解析",
      cancelText: "取消",
      onOk: async () => {
        await reparse.mutateAsync();
        message.success("已重新排入解析队列");
      },
    });
  };

  return (
    <section
      style={{
        border: `1px solid ${tokens.color.neutral.borderSubtle}`,
        borderRadius: tokens.radius.lg,
        padding: 16,
        background: tokens.color.neutral.bgContainer,
      }}
    >
      <Space align="center" style={{ width: "100%", marginBottom: 12 }} wrap>
        <Typography.Text strong>{data?.title ?? `报告 #${reportId}`}</Typography.Text>
        {data ? (
          <StatusTag tone={REPORT_STATUS_TONE[data.status]}>
            {REPORT_STATUS_LABEL[data.status]}
          </StatusTag>
        ) : null}
        {parsing ? (
          <StatusTag tone="processing" icon={<SyncOutlined />}>
            每 2 秒自动刷新
          </StatusTag>
        ) : null}
        <div style={{ flex: 1 }} />
        {onClose ? (
          <Button
            type="text"
            size="small"
            icon={<CloseOutlined />}
            onClick={onClose}
            aria-label="关闭解析进度"
          />
        ) : null}
      </Space>

      {detail.isPending ? (
        <Skeleton active paragraph={{ rows: 2 }} />
      ) : detail.isError ? (
        <Alert
          type="error"
          showIcon
          title="解析进度获取失败"
          description={detail.error.message}
          action={
            <Button size="small" onClick={() => void detail.refetch()} loading={detail.isFetching}>
              重试
            </Button>
          }
        />
      ) : data ? (
        <Space orientation="vertical" size={12} style={{ width: "100%" }}>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            更新于 {formatTime(data.updated_at)} · 已尝试解析 {data.parse_attempts} 次
          </Typography.Text>

          {openAnomalies.map((anomaly) => (
            <Alert
              key={anomaly.id}
              type={anomaly.kind === "PARSE_FAILED" ? "error" : "warning"}
              showIcon
              title={anomaly.kind === "PARSE_FAILED" ? "解析失败" : "重复提交待处理"}
              description={
                <Space orientation="vertical" size={8}>
                  <Typography.Text style={{ fontSize: 12 }}>
                    {anomaly.error_code ?? "—"}
                    {anomaly.note ? ` · ${anomaly.note}` : ""}
                  </Typography.Text>
                  {anomaly.kind === "PARSE_FAILED" ? (
                    canReparse ? (
                      <Button
                        size="small"
                        icon={<ReloadOutlined />}
                        loading={reparse.isPending}
                        disabled={!canReparseReport(data.status)}
                        onClick={confirmReparse}
                      >
                        重新解析
                      </Button>
                    ) : (
                      <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                        等待教师处理，无需重复提交。
                      </Typography.Text>
                    )
                  ) : null}
                </Space>
              }
            />
          ))}

          <div>
            <Typography.Text strong style={{ fontSize: 13 }}>
              流转轨迹
            </Typography.Text>
            {events.isPending ? (
              <Skeleton active paragraph={{ rows: 1 }} title={false} />
            ) : (events.data?.items.length ?? 0) === 0 ? (
              <Typography.Text
                type="secondary"
                style={{ fontSize: 12, display: "block", marginTop: 8 }}
              >
                暂无流转记录
              </Typography.Text>
            ) : (
              <ul style={{ margin: "8px 0 0", padding: 0, listStyle: "none" }}>
                {events.data?.items.map((event) => (
                  <li
                    key={event.id}
                    style={{
                      display: "flex",
                      gap: 12,
                      padding: "6px 0",
                      borderBottom: `1px solid ${tokens.color.neutral.borderSubtle}`,
                      fontSize: 12,
                    }}
                  >
                    <Typography.Text style={{ fontSize: 12 }}>
                      {EVENT_LABEL[event.action] ?? event.action}
                    </Typography.Text>
                    <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                      {event.actor_user_id == null
                        ? "系统"
                        : (ROLE_LABEL[event.actor_role ?? ""] ?? event.actor_role)}
                    </Typography.Text>
                    <Typography.Text
                      type="secondary"
                      style={{ fontSize: 12, marginLeft: "auto" }}
                    >
                      {formatTime(event.created_at)}
                    </Typography.Text>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </Space>
      ) : null}
    </section>
  );
}
