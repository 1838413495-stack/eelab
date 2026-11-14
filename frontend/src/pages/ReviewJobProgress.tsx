import { useState } from "react";
import {
  Alert,
  App,
  Button,
  Card,
  Descriptions,
  Divider,
  Input,
  InputNumber,
  Progress,
  Space,
  Tag,
  Typography,
} from "antd";
import { useMutation } from "@tanstack/react-query";
import { createReviewJob } from "@/api/modules/aiReviews";
import { useReviewJobProgress, type ProgressConnection } from "@/hooks/useReviewJobProgress";

const CONNECTION_LABEL: Record<ProgressConnection, { text: string; color: string }> = {
  idle: { text: "未连接", color: "default" },
  live: { text: "实时推送", color: "green" },
  reconnecting: { text: "断线重连中", color: "orange" },
  polling: { text: "轮询兜底", color: "gold" },
  closed: { text: "已结束", color: "blue" },
};

function statusColor(status: string): string {
  if (status === "COMPLETED") return "green";
  if (status === "PARTIAL_FAILED") return "orange";
  if (status === "FAILED" || status === "CANCELLED") return "red";
  return "blue";
}

/**
 * #32 异步任务进度接入：发起或查看一个批量评阅任务，实时看进度、断线自动恢复、失败可重试。
 * 报告的选择本身归 #29 批阅工作台，这里只提供最小触发口，便于脱离选择界面验证进度链。
 */
export default function ReviewJobProgress() {
  const { message } = App.useApp();
  const [jobId, setJobId] = useState<number | null>(null);
  const [watchInput, setWatchInput] = useState<number | null>(null);
  const [reportIds, setReportIds] = useState("18,19,20");
  const { job, connection, error, resumeResult, resume } = useReviewJobProgress(jobId);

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

  const conn = CONNECTION_LABEL[connection];

  return (
    <Space orientation="vertical" size={16} style={{ width: "100%" }}>
      <Card title="管理员端 · 异步任务进度">
        {jobId == null ? (
          <Space orientation="vertical" size={12} style={{ width: "100%" }}>
            <Typography.Text type="secondary">
              发起一批评阅（报告 ID 逗号分隔），或直接查看已有任务 ID。
            </Typography.Text>
            <Space.Compact style={{ width: "100%" }}>
              <Input
                value={reportIds}
                onChange={(e) => setReportIds(e.target.value)}
                placeholder="如 18,19,20"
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
            <Space align="center" style={{ marginBottom: 12 }}>
              <Tag color={conn.color}>{conn.text}</Tag>
              {job ? <Tag color={statusColor(job.status)}>{job.status}</Tag> : null}
              <Button size="small" type="link" onClick={() => setJobId(null)}>
                新建/切换
              </Button>
            </Space>

            <Progress
              percent={job?.progress ?? 0}
              status={
                job && (job.status === "FAILED" || job.status === "CANCELLED")
                  ? "exception"
                  : job?.status === "COMPLETED"
                    ? "success"
                    : "active"
              }
            />

            {job ? (
              <Descriptions column={2} size="small" style={{ marginTop: 12 }} bordered>
                <Descriptions.Item label="任务 ID">{job.id}</Descriptions.Item>
                <Descriptions.Item label="阶段">{job.stage}</Descriptions.Item>
                <Descriptions.Item label="成功">{job.succeeded}</Descriptions.Item>
                <Descriptions.Item label="失败">{job.failed}</Descriptions.Item>
                <Descriptions.Item label="总数">{job.total}</Descriptions.Item>
                <Descriptions.Item label="错误码">{job.error_code ?? "—"}</Descriptions.Item>
                <Descriptions.Item label="开始">{job.started_at ?? "—"}</Descriptions.Item>
                <Descriptions.Item label="结束">{job.finished_at ?? "—"}</Descriptions.Item>
              </Descriptions>
            ) : (
              <Typography.Text type="secondary">正在获取任务状态…</Typography.Text>
            )}

            {error ? <Alert style={{ marginTop: 12 }} type="error" showIcon title={error} /> : null}

            <Divider style={{ margin: "16px 0" }} />
            <Space orientation="vertical" size={8} style={{ width: "100%" }}>
              <Button onClick={() => void resume()} disabled={connection === "live"}>
                恢复/重放无人认领的行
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
    </Space>
  );
}
