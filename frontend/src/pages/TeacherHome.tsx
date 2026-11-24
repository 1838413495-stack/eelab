import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { Alert, Button, Card, Empty, Segmented, Select, Space, Table, Typography } from "antd";
import { listAllExperiments } from "@/api/modules/experiments";
import { listReviewQueue, type QueueItemRead, type ReviewMode } from "@/api/modules/reviews";
import { REPORT_STATUS_LABEL, REPORT_STATUS_TONE, type ReportStatus } from "@/api/modules/reports";
import PageHeader from "@/components/PageHeader";
import RequestState from "@/components/RequestState";
import StatusTag from "@/components/StatusTag";
import { SEVERITY_LABEL, SEVERITY_TONE, VERDICT_NHR_LABEL } from "@/features/aiState";

/**
 * #29 批阅工作台首页：队列按实验组织（后端要求 experiment_id 必传），
 * FULL/FOCUS 两视图。AI 预评列守视觉硬规则——有「待人工判断」维度就不给总分。
 */

export default function TeacherHome() {
  const navigate = useNavigate();
  const [experimentId, setExperimentId] = useState<number | null>(null);
  const [mode, setMode] = useState<ReviewMode>("FULL");

  const experiments = useQuery({
    queryKey: ["experiments", "teacher", "all"],
    queryFn: () => listAllExperiments(undefined, {}),
  });

  const queue = useQuery({
    queryKey: ["reviews", "queue", experimentId, mode],
    queryFn: () => listReviewQueue(experimentId as number, mode),
    enabled: experimentId !== null,
  });

  const options = (experiments.data?.items ?? []).map((exp) => ({
    value: exp.experiment_id,
    label: `#${exp.experiment_id} ${exp.title}`,
  }));

  return (
    <>
      <PageHeader
        title="批阅工作台"
        description="队列按实验组织；AI 只给建议分与疑点，最终成绩由你确认后发布。"
        extra={
          <Space>
            <Select
              showSearch
              aria-label="选择实验"
              optionFilterProp="label"
              style={{ minWidth: 240 }}
              placeholder={experiments.isError ? "实验列表加载失败" : "选择实验（必选）"}
              value={experimentId ?? undefined}
              options={options}
              loading={experiments.isPending}
              status={experiments.isError ? "error" : undefined}
              onChange={(v: number) => setExperimentId(v)}
            />
            {/* 取数失败与"没发布过实验"必须可区分：给一个原地重试，别让接口故障伪装成空业务。 */}
            {experiments.isError ? (
              <Button size="small" onClick={() => experiments.refetch()}>
                重试载入实验
              </Button>
            ) : null}
            <Segmented
              value={mode}
              onChange={(v) => setMode(v as ReviewMode)}
              options={[
                { value: "FULL", label: "全量" },
                { value: "FOCUS", label: "重点复核" },
              ]}
            />
            <Button disabled={experimentId === null} onClick={() => navigate(`/teacher/analytics/${experimentId}`)}>
              成绩分析
            </Button>
          </Space>
        }
      />
      <Card className="eelab-panel">
        {experimentId === null ? (
          <Empty
            description={
              <Space orientation="vertical" size={4}>
                <Typography.Text>批阅队列按实验组织，先选一个实验。</Typography.Text>
                <Typography.Text type="secondary">
                  还没发布过实验任务？去「任务与模板」（#26）建好并发布后回来。
                </Typography.Text>
              </Space>
            }
          >
            <Button type="primary" onClick={() => navigate("/teacher/tasks")}>
              去任务与模板
            </Button>
          </Empty>
        ) : (
          <RequestState query={queue}>
            {(page) => (
              <>
                {mode === "FOCUS" && page.items.length === 0 ? (
                  <Alert
                    type="success"
                    showIcon
                    title="这个实验没有需要重点复核的报告"
                    description="「重点复核」只列有未处置高/中疑点或待人工判断维度的报告；切回「全量」可看全部待评阅。"
                    style={{ marginBottom: 12 }}
                  />
                ) : null}
                <Typography.Text type="secondary">
                  待评阅 {page.total} 份
                  {/* 后端截断时口径要说清：总数是队列全量，可见行可能少于此。 */}
                  {page.items.length < page.total ? `（本次取回 ${page.items.length} 份）` : ""}
                </Typography.Text>
                <Table<QueueItemRead>
                  rowKey="report_id"
                  size="small"
                  style={{ marginTop: 8 }}
                  dataSource={page.items}
                  pagination={
                    page.items.length > 20
                      ? { pageSize: 20, showTotal: (total) => `共 ${total} 份` }
                      : false
                  }
                  columns={[
                    {
                      title: "学生 / 报告",
                      render: (_, row) => (
                        <Space orientation="vertical" size={0}>
                          <Typography.Text strong>{row.student_name}</Typography.Text>
                          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                            报告 #{row.report_id}
                          </Typography.Text>
                        </Space>
                      ),
                    },
                    { title: "提交版本", render: (_, row) => `v${row.submitted_version}`, width: 90 },
                    {
                      title: "AI 预评",
                      width: 120,
                      render: (_, row) =>
                        row.needs_human_review_count > 0 ? (
                          <StatusTag tone="warning">{VERDICT_NHR_LABEL}</StatusTag>
                        ) : row.suggested_total_score ? (
                          <Typography.Text>{row.suggested_total_score} 分</Typography.Text>
                        ) : (
                          <Typography.Text type="secondary">未给总分</Typography.Text>
                        ),
                    },
                    {
                      title: "疑点",
                      width: 150,
                      render: (_, row) => (
                        <Space size={4}>
                          {row.unresolved_high_count > 0 ? (
                            <StatusTag tone={SEVERITY_TONE.HIGH}>{SEVERITY_LABEL.HIGH} {row.unresolved_high_count}</StatusTag>
                          ) : null}
                          {row.unresolved_medium_count > 0 ? (
                            <StatusTag tone={SEVERITY_TONE.MEDIUM}>{SEVERITY_LABEL.MEDIUM} {row.unresolved_medium_count}</StatusTag>
                          ) : null}
                          {row.unresolved_high_count === 0 && row.unresolved_medium_count === 0 ? (
                            <Typography.Text type="secondary">无未处置</Typography.Text>
                          ) : null}
                        </Space>
                      ),
                    },
                    {
                      title: "报告状态",
                      width: 110,
                      render: (_, row) => (
                        <StatusTag tone={REPORT_STATUS_TONE[row.report_status as ReportStatus] ?? "neutral"}>
                          {REPORT_STATUS_LABEL[row.report_status as ReportStatus] ?? row.report_status}
                        </StatusTag>
                      ),
                    },
                    {
                      title: "我的批阅",
                      width: 110,
                      render: (_, row) =>
                        row.review_status === "IN_PROGRESS" ? (
                          <StatusTag tone="processing">进行中</StatusTag>
                        ) : row.review_status === "CONFIRMED" ? (
                          <StatusTag tone="success">已确认</StatusTag>
                        ) : (
                          <Typography.Text type="secondary">未开始</Typography.Text>
                        ),
                    },
                    {
                      title: "",
                      width: 110,
                      render: (_, row) => (
                        <Button type="link" size="small" onClick={() => navigate(`/teacher/reviews/${row.report_id}`)}>
                          进入批阅
                        </Button>
                      ),
                    },
                  ]}
                />
              </>
            )}
          </RequestState>
        )}
      </Card>
    </>
  );
}
