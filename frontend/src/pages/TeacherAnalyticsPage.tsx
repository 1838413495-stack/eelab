import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { App, Alert, Button, Card, Empty, Progress, Select, Space, Typography } from "antd";
import { useMutation, useQuery } from "@tanstack/react-query";
import { apiErrorHint } from "@/api/envelope";
import { listAllExperiments } from "@/api/modules/experiments";
import {
  createGradeExport,
  getCommonIssues,
  getGradeDistribution,
  getGradeExport,
  getGradeSummary,
} from "@/api/modules/grades";
import PageHeader from "@/components/PageHeader";
import RequestState from "@/components/RequestState";
import type { ExportRead } from "@/api/modules/grades";

/**
 * 教师成绩分析页（#30）：全部数字来自 /grades/experiments/{id}/summary、
 * /distribution、/common-issues 三个真端点，口径随 definitions 返回；本页不做任何估算。
 * 导出是异步任务（POST 202 受理，GET /exports/{id} 轮询），SUCCEEDED 才出下载链接。
 */

function Stat({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div>
      <Typography.Text type="secondary" style={{ fontSize: 12 }}>
        {label}
      </Typography.Text>
      <div className="eelab-num" style={{ fontSize: 22, fontWeight: 600 }}>
        {value ?? "—"}
      </div>
    </div>
  );
}

function percent(value: number | null | undefined): string {
  return value === null || value === undefined ? "—" : `${Math.round(value * 100)}%`;
}

/** 后端口径（definitions.ratio）：mean/median/min/max/q1/q3 是得分/满分的比例，不是原始分；直接显示 0.7263 会被读成分数。 */
function ratioPercent(value: number | null | undefined): string {
  return value === null || value === undefined ? "—" : `${(value * 100).toFixed(2)}%`;
}

function exportStateLabel(job: ExportRead | null): string {
  if (!job) return "";
  switch (job.status) {
    case "QUEUED":
      return "导出排队中…";
    case "RUNNING":
      return "导出进行中…";
    case "SUCCEEDED":
      return "导出完成";
    case "FAILED":
      return `导出失败${job.error_code ? `（${job.error_code}）` : ""}`;
    default:
      return job.status;
  }
}

/**
 * 侧栏「成绩与分析」入口不带实验编号，而三个统计端点都按实验取数：
 * 所以无参地址给一个实验选择器，选了直接进对应分析页，而不是把人推到"编号无效"。
 */
function ExperimentPicker() {
  const navigate = useNavigate();
  const experiments = useQuery({
    queryKey: ["experiments", "teacher", "all"],
    queryFn: () => listAllExperiments(undefined, {}),
  });

  const options = (experiments.data?.items ?? []).map((exp) => ({
    value: exp.experiment_id,
    label: `#${exp.experiment_id} ${exp.title}`,
  }));

  return (
    <>
      <PageHeader
        title="成绩分析"
        description="统计与导出都按实验取数，先选一个实验。"
        extra={
          <Link to="/teacher">
            <Typography.Link>返回工作台</Typography.Link>
          </Link>
        }
      />
      <Card className="eelab-panel">
        <Space wrap size={12} align="center">
          <Select
            showSearch
            aria-label="选择实验"
            optionFilterProp="label"
            style={{ minWidth: 280 }}
            placeholder={experiments.isError ? "实验列表加载失败" : "选择实验（必选）"}
            loading={experiments.isPending}
            status={experiments.isError ? "error" : undefined}
            options={options}
            onChange={(value: number) => navigate(`/teacher/analytics/${value}`)}
          />
          {/* 取数失败与"没发布过实验"必须可区分：给一个原地重试，别让接口故障伪装成空业务。 */}
          {experiments.isError ? (
            <Button size="small" onClick={() => experiments.refetch()}>
              重试载入实验
            </Button>
          ) : null}
        </Space>
        {experiments.isSuccess && options.length === 0 ? (
          <Typography.Paragraph type="secondary" style={{ marginTop: 12, marginBottom: 0 }}>
            还没有已发布的实验任务，去「任务与模板」建好并发布后回来。
          </Typography.Paragraph>
        ) : null}
      </Card>
    </>
  );
}

export default function TeacherAnalyticsPage() {
  const { experimentId } = useParams<{ experimentId: string }>();
  const { message } = App.useApp();
  const [exportId, setExportId] = useState<number | null>(null);

  const id = Number(experimentId);
  const valid = Number.isInteger(id) && id > 0;

  const summary = useQuery({
    queryKey: ["grades", "summary", id],
    queryFn: ({ signal }) => getGradeSummary(id, { signal }),
    enabled: valid,
  });
  const distribution = useQuery({
    queryKey: ["grades", "distribution", id],
    queryFn: ({ signal }) => getGradeDistribution(id, { signal }),
    enabled: valid,
  });
  const issues = useQuery({
    queryKey: ["grades", "common-issues", id],
    queryFn: ({ signal }) => getCommonIssues(id, { signal }),
    enabled: valid,
  });

  const createExport = useMutation({
    mutationFn: () =>
      createGradeExport({ experiment_id: id, format: "XLSX", include_comments: true }),
    onSuccess: (job) => setExportId(job.id),
    onError: (error) => message.error(apiErrorHint(error)),
  });

  const exportJob = useQuery({
    queryKey: ["grades", "export", exportId],
    queryFn: ({ signal }) => getGradeExport(exportId as number, signal),
    enabled: exportId !== null,
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      return status === "QUEUED" || status === "RUNNING" ? 1500 : false;
    },
  });

  if (!valid) return <ExperimentPicker />;

  const job = exportJob.data ?? null;

  return (
    <>
      <PageHeader
        title="成绩分析"
        description={`实验 #${id} · 数字全部来自后端统计端点，口径随返回值 definitions 显示，本页不做估算。`}
        extra={
          <Link to="/teacher">
            <Typography.Link>返回工作台</Typography.Link>
          </Link>
        }
      />
      <Space orientation="vertical" size={16} style={{ width: "100%" }}>
        <Card className="eelab-panel" title="成绩导出" size="small">
          <Space wrap size={12} align="center">
            <Button
              type="primary"
              loading={createExport.isPending}
              disabled={job !== null && (job.status === "QUEUED" || job.status === "RUNNING")}
              onClick={() => createExport.mutate()}
            >
              导出成绩（XLSX）
            </Button>
            {job ? (
              <Typography.Text type="secondary">{exportStateLabel(job)}</Typography.Text>
            ) : null}
            {job?.status === "SUCCEEDED" && job.download_url ? (
              <Typography.Link href={job.download_url} target="_blank" rel="noreferrer">
                下载文件
              </Typography.Link>
            ) : null}
            {job?.status === "FAILED" ? (
              <Button size="small" onClick={() => createExport.mutate()} loading={createExport.isPending}>
                重试导出
              </Button>
            ) : null}
          </Space>
          {exportJob.isError ? (
            <Alert
              style={{ marginTop: 8 }}
              type="warning"
              showIcon
              title={`导出任务状态查询失败：${apiErrorHint(exportJob.error)}，可稍后重试`}
            />
          ) : null}
        </Card>

        <RequestState query={summary}>
          {(data) => (
            <Card className="eelab-panel" title="总览" size="small">
              <Space size={32} wrap>
                <Stat label="在册" value={data.coverage.roster_count} />
                <Stat label="已提交" value={data.coverage.submitted_count} />
                <Stat label="已确认" value={data.coverage.confirmed_count} />
                <Stat label="已发布" value={data.coverage.published_count} />
                <Stat label="有成绩人数" value={data.totals.count} />
                <Stat label="平均得分率" value={ratioPercent(data.totals.mean)} />
                <Stat label="中位得分率" value={ratioPercent(data.totals.median)} />
                <Stat label="最高 / 最低得分率" value={`${ratioPercent(data.totals.max_score)} / ${ratioPercent(data.totals.min_score)}`} />
                <Stat label={`通过率（≥${percent(Number(data.pass_ratio))}）`} value={percent(data.totals.pass_rate)} />
              </Space>
              <Typography.Paragraph type="secondary" style={{ fontSize: 12, marginTop: 12, marginBottom: 0 }}>
                口径：{Object.values(data.definitions).join("；")}
              </Typography.Paragraph>
            </Card>
          )}
        </RequestState>

        <RequestState query={distribution}>
          {(data) => {
            const max = Math.max(...data.bins.map((bin) => bin.count), 1);
            return (
              <Card className="eelab-panel" title="总分分布（按百分位 10 档）" size="small">
                {data.bins.length === 0 ? (
                  <Empty description="暂无已发布成绩，分布图待有数据后显示" />
                ) : (
                  <>
                    <div style={{ display: "flex", gap: 4, alignItems: "flex-end", height: 120 }}>
                      {data.bins.map((bin) => (
                        <div
                          key={bin.lower_percent}
                          style={{ flex: 1, textAlign: "center" }}
                          title={`${bin.lower_percent}%–${bin.upper_percent}%：${bin.count} 人`}
                        >
                          <div
                            style={{
                              height: `${(bin.count / max) * 100}px`,
                              minHeight: bin.count > 0 ? 4 : 0,
                              background: "var(--eelab-color-brand-primary)",
                              borderRadius: 2,
                              opacity: bin.count === 0 ? 0.15 : 1,
                              margin: "0 auto",
                              width: "70%",
                            }}
                          />
                        </div>
                      ))}
                    </div>
                    <div style={{ display: "flex", gap: 4, marginTop: 4 }}>
                      {data.bins.map((bin) => (
                        <Typography.Text
                          key={bin.lower_percent}
                          type="secondary"
                          style={{ flex: 1, fontSize: 11, textAlign: "center" }}
                        >
                          {bin.lower_percent}–{bin.upper_percent}
                        </Typography.Text>
                      ))}
                    </div>
                    <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                      四分位：Q1 {ratioPercent(data.totals.q1)} · 中位 {ratioPercent(data.totals.median)} · Q3{" "}
                      {ratioPercent(data.totals.q3)}
                    </Typography.Text>
                  </>
                )}
              </Card>
            );
          }}
        </RequestState>

        <RequestState query={summary}>
          {(data) => (
            <Card className="eelab-panel" title="维度表现" size="small">
              {(data.dimensions ?? []).length === 0 ? (
                <Empty description="暂无维度统计（该实验量规版本下还没有已确认成绩）" />
              ) : (
                <Space orientation="vertical" size={14} style={{ width: "100%" }}>
                  {(data.dimensions ?? []).map((dim) => (
                    <div key={dim.dimension_id}>
                      <Space wrap size={10} style={{ marginBottom: 4 }}>
                        <Typography.Text strong>{dim.dimension_name}</Typography.Text>
                        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                          权重 {dim.weight_percent}% · 均分率 {percent(dim.mean_ratio)} · 低分率{" "}
                          {percent(dim.low_share)} · 教师改分率 {percent(dim.override_share)}
                        </Typography.Text>
                      </Space>
                      <Progress
                        aria-label={`${dim.dimension_name} 平均得分率`}
                        percent={dim.mean_ratio === null ? 0 : Math.round(dim.mean_ratio * 100)}
                        showInfo={false}
                        size="small"
                      />
                    </div>
                  ))}
                </Space>
              )}
            </Card>
          )}
        </RequestState>

        <RequestState query={issues}>
          {(data) => {
            const heats = data.frequent_uncertainties ?? [];
            const lows = data.low_dimensions ?? [];
            const comments = data.recent_comments ?? [];
            return (
            <Card className="eelab-panel" title="共性问题" size="small">
              <Space orientation="vertical" size={14} style={{ width: "100%" }}>
                <div>
                  <Typography.Text strong>AI 疑点热度</Typography.Text>
                  {heats.length === 0 ? (
                    <Typography.Paragraph type="secondary" style={{ marginBottom: 0 }}>
                      暂无高频疑点。
                    </Typography.Paragraph>
                  ) : (
                    <ul style={{ margin: "6px 0 0", paddingLeft: 20 }}>
                      {heats.map((item) => (
                        <li key={item.code}>
                          {item.code} · {item.count} 次
                          {item.sample_reason ? (
                            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                              {" "}（示例：{item.sample_reason}）
                            </Typography.Text>
                          ) : null}
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
                <div>
                  <Typography.Text strong>弱项维度</Typography.Text>
                  {lows.length === 0 ? (
                    <Typography.Paragraph type="secondary" style={{ marginBottom: 0 }}>
                      暂无明显弱项维度。
                    </Typography.Paragraph>
                  ) : (
                    <Typography.Paragraph style={{ marginBottom: 0 }}>
                      {lows.map((dim) => dim.dimension_name).join("、")}
                    </Typography.Paragraph>
                  )}
                </div>
                <div>
                  <Typography.Text strong>最近可见批语</Typography.Text>
                  {comments.length === 0 ? (
                    <Typography.Paragraph type="secondary" style={{ marginBottom: 0 }}>
                      暂无学生可见批语。
                    </Typography.Paragraph>
                  ) : (
                    <ul style={{ margin: "6px 0 0", paddingLeft: 20 }}>
                      {comments.map((item, index) => (
                        <li key={`${item.student_name}-${index}`}>
                          {item.student_name}：{item.content}
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              </Space>
            </Card>
            );
          }}
        </RequestState>
      </Space>
    </>
  );
}
