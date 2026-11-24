import { useState } from "react";
import type { ReactNode } from "react";
import {
  App,
  Button,
  Card,
  Descriptions,
  Divider,
  Input,
  InputNumber,
  Progress,
  Space,
  Typography,
} from "antd";
import {
  CheckCircleOutlined,
  DisconnectOutlined,
  LinkOutlined,
  ReloadOutlined,
  SyncOutlined,
} from "@ant-design/icons";
import { useMutation } from "@tanstack/react-query";
import { createReviewJob } from "@/api/modules/aiReviews";
import ReportParseProgress from "@/components/ReportParseProgress";
import PageHeader from "@/components/PageHeader";
import StatusTag, { type StatusTone } from "@/components/StatusTag";
import { tokens } from "@/design/tokens";
import { useReviewJobProgress, type ProgressConnection } from "@/hooks/useReviewJobProgress";

const CONNECTION_META: Record<ProgressConnection, { text: string; tone: StatusTone; icon: ReactNode }> = {
  idle: { text: "未连接", tone: "neutral", icon: <DisconnectOutlined /> },
  live: { text: "实时推送", tone: "success", icon: <LinkOutlined /> },
  reconnecting: { text: "断线重连中", tone: "warning", icon: <SyncOutlined /> },
  polling: { text: "轮询兜底", tone: "warning", icon: <SyncOutlined /> },
  closed: { text: "已结束", tone: "neutral", icon: <CheckCircleOutlined /> },
};

const JOB_STATUS_META: Record<string, { text: string; tone: StatusTone }> = {
  QUEUED: { text: "排队中", tone: "processing" },
  RUNNING: { text: "评阅中", tone: "processing" },
  COMPLETED: { text: "已完成", tone: "success" },
  PARTIAL_FAILED: { text: "部分失败", tone: "warning" },
  FAILED: { text: "失败", tone: "error" },
  CANCELLED: { text: "已取消", tone: "neutral" },
};

import { formatDateTime } from "@/features/datetime";

function formatTime(value: string | null): string {
  return formatDateTime(value);
}

/**
 * #32 异步任务进度接入：评阅任务走 SSE（断线退避重连、轮询兜底、resume 重试），
 * 报告解析走详情轮询 + reparse 重试。教师/管理员共用（后端两个通道都守卫这两角色）。
 * 报告的选择本身归 #29 批阅工作台，这里只提供最小触发口验证进度链。
 */
export default function ReviewJobProgress() {
  const { message } = App.useApp();
  const [jobId, setJobId] = useState<number | null>(null);
  const [watchInput, setWatchInput] = useState<number | null>(null);
  const [reportIds, setReportIds] = useState("");
  const [parseInput, setParseInput] = useState<number | null>(null);
  const [parseId, setParseId] = useState<number | null>(null);
  const { job, connection, error, resumeResult, resume, message: jobMessage } =
    useReviewJobProgress(jobId);

  const start = useMutation({
    mutationFn: () => {
      const ids = reportIds
        .split(",")
        .map((item) => Number(item.trim()))
        .filter((item) => Number.isFinite(item) && item > 0);
      if (ids.length === 0) throw new Error("请至少填一个有效报告 ID");
      return createReviewJob({ report_ids: ids });
    },
    onSuccess: (data) => {
      setJobId(data.id);
      message.success(`已受理任务 #${data.id}`);
    },
    onError: (err) => message.error(err.message),
  });

  const conn = CONNECTION_META[connection];
  const statusMeta = job
    ? (JOB_STATUS_META[job.status] ?? { text: job.status, tone: "neutral" as StatusTone })
    : null;
  const barTone: StatusTone = statusMeta?.tone ?? "processing";

  return (
    <>
      <PageHeader
        title="异步任务进度"
        description="调试台：按任务 ID 查看队列进度与连接状态；正式监控页归 #32，DEV 才放开入口。"
      />
      <Space orientation="vertical" size={16} style={{ width: "100%" }}>
        <Card className="eelab-panel" title="评阅任务">
          {jobId == null ? (
            <Space orientation="vertical" size={12} style={{ width: "100%" }}>
              <Typography.Text type="secondary">
                发起一批评阅（报告 ID 逗号分隔），或直接查看已有任务 ID。
              </Typography.Text>
              <Space.Compact style={{ width: "100%" }}>
                <Input
                  value={reportIds}
                  onChange={(e) => setReportIds(e.target.value)}
                  placeholder="报告 ID，逗号分隔"
                />
                <Button type="primary" loading={start.isPending} onClick={() => start.mutate()}>
                  发起评阅
                </Button>
              </Space.Compact>
              <Space.Compact style={{ width: "100%" }}>
                <InputNumber
                  min={1}
                  value={watchInput}
                  onChange={(value) => setWatchInput(value)}
                  placeholder="任务 ID"
                  style={{ flex: 1 }}
                />
                <Button
                  onClick={() => {
                    if (watchInput) setJobId(watchInput);
                    else message.warning("请输入任务 ID");
                  }}
                >
                  查看
                </Button>
              </Space.Compact>
            </Space>
          ) : (
            <>
              <Space align="center" style={{ marginBottom: 12 }} wrap>
                <StatusTag tone={conn.tone} icon={conn.icon}>
                  {conn.text}
                </StatusTag>
                {statusMeta ? <StatusTag tone={statusMeta.tone}>{statusMeta.text}</StatusTag> : null}
                <Button size="small" type="link" onClick={() => setJobId(null)}>
                  新建/切换
                </Button>
              </Space>

              <Progress
                percent={job?.progress ?? 0}
                strokeColor={tokens.color.status[barTone].fg}
                format={(percent) => `${percent ?? 0}%`}
              />
              <Typography.Text
                type="secondary"
                style={{ fontSize: 12, display: "block", marginTop: 4 }}
              >
                {jobMessage ??
                  (job && statusMeta ? `${statusMeta.text} · ${job.progress}%` : "等待进度帧…")}
              </Typography.Text>

              {job ? (
                <Descriptions column={2} size="small" style={{ marginTop: 12 }} bordered>
                  <Descriptions.Item label="任务 ID">{job.id}</Descriptions.Item>
                  <Descriptions.Item label="错误码">{job.error_code ?? "—"}</Descriptions.Item>
                  <Descriptions.Item label="成功">{job.succeeded}</Descriptions.Item>
                  <Descriptions.Item label="失败">{job.failed}</Descriptions.Item>
                  <Descriptions.Item label="总数">{job.total}</Descriptions.Item>
                  <Descriptions.Item label="开始">{formatTime(job.started_at)}</Descriptions.Item>
                  <Descriptions.Item label="结束">{formatTime(job.finished_at)}</Descriptions.Item>
                </Descriptions>
              ) : (
                <Typography.Text type="secondary">正在获取任务状态…</Typography.Text>
              )}

              {error ? (
                <Typography.Text
                  type="danger"
                  style={{ fontSize: 12, display: "block", marginTop: 12 }}
                >
                  {error}
                </Typography.Text>
              ) : null}

              <Divider style={{ margin: "16px 0" }} />
              <Space orientation="vertical" size={8} style={{ width: "100%" }}>
                <Button
                  icon={<ReloadOutlined />}
                  onClick={() => void resume()}
                  disabled={connection === "live" || job?.status === "COMPLETED"}
                >
                  恢复中断 / 重试失败行
                </Button>
                {resumeResult ? (
                  <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                    重放 {resumeResult.replayed} 行，跳过已成功 {resumeResult.skipped_succeeded}、进行中{" "}
                    {resumeResult.skipped_in_flight}、预算耗尽 {resumeResult.skipped_exhausted}
                  </Typography.Text>
                ) : null}
              </Space>
            </>
          )}
        </Card>

        <Card className="eelab-panel" title="报告解析">
          <Space orientation="vertical" size={12} style={{ width: "100%" }}>
            <Typography.Text type="secondary">
              解析没有 SSE，进度按详情状态轮询刷新；解析失败时教师/管理员可重新解析。
            </Typography.Text>
            <Space.Compact style={{ width: "100%" }}>
              <InputNumber
                min={1}
                value={parseInput}
                onChange={(value) => setParseInput(value)}
                placeholder="报告 ID"
                style={{ flex: 1 }}
              />
              <Button
                onClick={() => {
                  if (parseInput) setParseId(parseInput);
                  else message.warning("请输入报告 ID");
                }}
              >
                查看
              </Button>
            </Space.Compact>
            {parseId != null ? (
              <ReportParseProgress reportId={parseId} canReparse onClose={() => setParseId(null)} />
            ) : null}
          </Space>
        </Card>
      </Space>
    </>
  );
}
