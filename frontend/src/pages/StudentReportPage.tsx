import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { App, Button, Card, Descriptions, Modal, Skeleton, Space, Table, Typography } from "antd";
import type { ColumnsType } from "antd/es/table";
import { Link, useParams } from "react-router-dom";
import { fetchExperimentTemplate, type TemplateSectionRead } from "@/api/modules/experiments";
import {
  canEditReport,
  canSubmitReport,
  canWithdrawReport,
  fetchReportDetail,
  fetchReportVersion,
  isParseActive,
  listReportVersions,
  REPORT_STATUS_LABEL,
  REPORT_STATUS_TONE,
  rollbackReport,
  submitReport,
  withdrawReport,
  type ReportStatus,
  type ReportVersionOut,
} from "@/api/modules/reports";
import PageHeader from "@/components/PageHeader";
import ReportParseProgress from "@/components/ReportParseProgress";
import RequestState from "@/components/RequestState";
import StatusTag from "@/components/StatusTag";
import { requiredProgress, toSectionModel } from "@/features/reportContent";
import { auxChecks, partitionChecks, readCheckIgnores } from "@/features/checks";
import { tokens } from "@/design/tokens";
import { formatDateTime } from "@/features/datetime";
import { REPORT_STAGES, reportStageIndex, sectionTextFromContent } from "@/features/reportView";

function formatTime(value: string | null): string {
  return formatDateTime(value);
}

function idempotencyKeyFor(action: string, reportId: number): string {
  return globalThis.crypto?.randomUUID?.() ?? `${action}-${reportId}-${Date.now()}`;
}

/** 处理进度阶段条：文字主、完成/当前用色块辅，未到的阶段灰色。 */
function StageTrack({ current, status }: { current: number | null; status: ReportStatus }) {
  if (current === null) {
    return (
      <Typography.Text type="secondary" style={{ fontSize: 12 }}>
        {status === "DRAFT"
          ? "报告尚未提交，提交后依次进入解析、待评阅、已评阅、成绩发布。"
          : "这一轮提交流转已结束，重新提交后依次进入解析、待评阅、已评阅、成绩发布。"}
      </Typography.Text>
    );
  }
  return (
    <Space size={8} wrap>
      {REPORT_STAGES.map((stage, index) => {
        const done = index < current;
        const active = index === current;
        return (
          <span
            key={stage}
            style={{
              fontSize: 12,
              lineHeight: "20px",
              padding: "2px 10px",
              borderRadius: tokens.radius.sm,
              border: `1px solid ${active || done ? tokens.color.status.success.border : tokens.color.neutral.borderSubtle}`,
              background: active
                ? tokens.color.status.success.bg
                : tokens.color.neutral.bgContainer,
              color: active || done ? tokens.color.status.success.fg : tokens.color.neutral.textTertiary,
              fontWeight: active ? 500 : undefined,
            }}
          >
            {done ? `已完成 · ${stage}` : active ? `当前 · ${stage}` : stage}
          </span>
        );
      })}
    </Space>
  );
}

function SectionPreview({
  sections,
  content,
}: {
  sections: TemplateSectionRead[];
  content: Record<string, unknown> | null | undefined;
}) {
  if (sections.length === 0) {
    return (
      <Typography.Text type="secondary" style={{ fontSize: 12 }}>
        生效模板还没有章节，无法预览正文结构。
      </Typography.Text>
    );
  }
  return (
    <Space orientation="vertical" size={16} style={{ width: "100%" }}>
      {sections.map((section) => {
        const text = sectionTextFromContent(content, section.key);
        return (
          <div key={section.key}>
            <Space size={8} align="center" style={{ marginBottom: 4 }}>
              <Typography.Text strong>{section.title}</Typography.Text>
              {section.required && text.trim() === "" ? (
                <StatusTag tone="warning">必要项未填写</StatusTag>
              ) : null}
            </Space>
            {text.trim() === "" ? (
              <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                （空）
              </Typography.Text>
            ) : (
              <Typography.Paragraph style={{ whiteSpace: "pre-wrap", marginBottom: 0 }}>
                {text}
              </Typography.Paragraph>
            )}
          </div>
        );
      })}
    </Space>
  );
}

/**
 * #21 学生报告页：状态查看 + 提交 / 撤回 + 版本历史与单版预览。
 * 正文只读（撰写与编辑归 #22–#24），解析进度复用 #32 面板且学生侧不给重新解析入口。
 */
export default function StudentReportPage() {
  const { reportId } = useParams();
  const id = Number(reportId);
  const validId = Number.isInteger(id) && id > 0;
  const { message, modal } = App.useApp();
  const queryClient = useQueryClient();
  const [previewVersion, setPreviewVersion] = useState<number | null>(null);

  const detail = useQuery({
    queryKey: ["reports", "detail", id],
    queryFn: ({ signal }) => fetchReportDetail(id, signal),
    enabled: validId,
  });
  const experimentId = detail.data?.experiment_id;
  const template = useQuery({
    queryKey: ["experiments", "template", experimentId],
    queryFn: ({ signal }) => fetchExperimentTemplate(experimentId!, signal),
    enabled: experimentId != null,
  });
  const versions = useQuery({
    queryKey: ["reports", "versions", id],
    queryFn: ({ signal }) => listReportVersions(id, { page: 1, page_size: 20 }, signal),
    enabled: validId,
  });

  const submit = useMutation({
    mutationFn: () => submitReport(id, idempotencyKeyFor("submit", id)),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["reports"] });
      void queryClient.invalidateQueries({ queryKey: ["experiments", "list"] });
      message.success("已提交，报告进入「已提交 · 解析中」");
    },
  });
  const withdraw = useMutation({
    mutationFn: () => withdrawReport(id),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["reports"] });
      message.success("已撤回提交，报告回到草稿状态");
    },
  });

  if (!validId) {
    return (
      <>
        <PageHeader title="实验报告" />
        <Card className="eelab-panel">
          <Typography.Text type="secondary">报告编号无效，请从任务列表进入。</Typography.Text>
        </Card>
      </>
    );
  }

  const askSubmit = () => {
    const data = detail.data;
    const sections = template.data?.sections;
    // 模板没到手就不进入确认流程：按钮已禁用，这里再兜一层，避免把"没要求"当成"要求都满足了"。
    if (!sections) return;
    const models = toSectionModel(data?.content, sections);
    const progress = requiredProgress(models);
    const { open, ignored } = partitionChecks(auxChecks(models), readCheckIgnores(data?.content));
    modal.confirm({
      title: "提交这份报告？",
      content: (
        <Space orientation="vertical" size={8}>
          <Typography.Text>
            {progress.total === 0
              ? "生效模板未标必要项，提交前请自行核对内容完整。"
              : progress.done === progress.total
                ? `必要项 ${progress.done}/${progress.total} 已完成。`
                : `必要项 ${progress.done}/${progress.total} 已完成，仍有必要项未填写。`}
          </Typography.Text>
          <Typography.Text>
            辅助检查：{open.length} 条建议未处理，{ignored.length} 条已忽略。
          </Typography.Text>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            未处理与已忽略的建议都会随提交记录，供教师评阅参考；提交后进入「已提交 · 解析中」，教师评阅前可撤回修改。
          </Typography.Text>
        </Space>
      ),
      okText: "提交",
      cancelText: "再看看",
      onOk: () => submit.mutateAsync(),
    });
  };

  const askWithdraw = () => {
    modal.confirm({
      title: "撤回这次提交？",
      content: "报告将退回草稿状态，解析与评阅不再推进；改完可以重新提交。",
      okText: "撤回",
      okButtonProps: { danger: true },
      cancelText: "取消",
      onOk: () => withdraw.mutateAsync(),
    });
  };

  const columns: ColumnsType<ReportVersionOut> = [
    { title: "版本", key: "version", width: 90, render: (_, row) => `v${row.version}` },
    {
      title: "类型",
      key: "kind",
      width: 130,
      render: (_, row) => VERSION_KIND_LABEL[row.kind] ?? row.kind,
    },
    {
      title: "时间",
      key: "created_at",
      width: 200,
      render: (_, row) => formatTime(row.created_at),
    },
    {
      title: "操作",
      key: "action",
      width: 110,
      render: (_, row) => (
        <Button size="small" type="link" onClick={() => setPreviewVersion(row.version)}>
          查看
        </Button>
      ),
    },
  ];

  return (
    <RequestState query={detail}>
      {(report) => {
        const stage = reportStageIndex(report.status);
        const canSubmit = canSubmitReport(report.status);
        // 后端允许 DRAFT 撤回，但从没提交过的草稿撤回没有意义：只在确有提交时给这个入口。
        const canWithdraw = canWithdrawReport(report.status) && report.submitted_at != null;
        return (
          <>
            <PageHeader
              title={report.title}
              status={
                <StatusTag tone={REPORT_STATUS_TONE[report.status]}>
                  {REPORT_STATUS_LABEL[report.status]}
                </StatusTag>
              }
              extra={
                <Space size={4}>
                  {/* 成绩已发布才给入口；未发布时点进去只会是空态，不如不给。 */}
                  {report.status === "PUBLISHED" ? (
                    <Link to={`/student/grades/${report.experiment_id}`}>
                      <Button size="small" type="link">查看成绩</Button>
                    </Link>
                  ) : null}
                  <Link to={`/student/experiments/${report.experiment_id}/requirements`}>
                    <Button size="small" type="link">实验要求</Button>
                  </Link>
                </Space>
              }
            />
            <Space orientation="vertical" size={16} style={{ width: "100%" }}>
              <Card className="eelab-panel">
                <Space orientation="vertical" size={12} style={{ width: "100%" }}>
                  <Descriptions
                    size="small"
                    column={2}
                    items={[
                      { key: "latest", label: "最新版本", children: `v${report.latest_version}` },
                      {
                        key: "submitted",
                        label: "提交版本",
                        children:
                          report.submitted_version == null
                            ? "—"
                            : `v${report.submitted_version} · ${formatTime(report.submitted_at)}`,
                      },
                      {
                        key: "returned",
                        label: "教师退回",
                        children: report.returned_at ? formatTime(report.returned_at) : "未退回",
                      },
                      {
                        key: "attempts",
                        label: "解析尝试",
                        children: `${report.parse_attempts} 次`,
                      },
                    ]}
                  />
                  <StageTrack current={stage} status={report.status} />
                  {report.status === "RETURNED" ? (
                    <Typography.Text type="warning" style={{ fontSize: 12 }}>
                      教师已退回，请按批注修改后重新提交。
                    </Typography.Text>
                  ) : null}
                  <Space size={8}>
                    {canEditReport(report.status) ? (
                      <Link to={`/student/reports/${report.id}/edit`}>
                        <Button type="primary">继续撰写</Button>
                      </Link>
                    ) : null}
                    {canSubmit ? (
                      <Button
                        loading={submit.isPending}
                        onClick={askSubmit}
                        // 生效模板决定必要项，没到手时提交等于让学生盲签：禁用而不是给个 0/0 的确认框。
                        disabled={template.data == null}
                      >
                        {report.status === "RETURNED" ? "重新提交" : "提交报告"}
                      </Button>
                    ) : null}
                    {canWithdraw ? (
                      <Button danger loading={withdraw.isPending} onClick={askWithdraw}>
                        撤回提交
                      </Button>
                    ) : null}
                    {!canSubmit && !canWithdraw ? (
                      <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                        当前状态下学生侧不可操作，等教师处理；如有疑问，请联系任课教师。
                      </Typography.Text>
                    ) : null}
                  </Space>
                  {canSubmit && template.isError ? (
                    <Space size={8} wrap>
                      <Typography.Text type="warning" style={{ fontSize: 12 }}>
                        报告要求（生效模板）未加载成功，看不出必要项前不能提交。
                      </Typography.Text>
                      <Button
                        size="small"
                        loading={template.isFetching}
                        onClick={() => void template.refetch()}
                      >
                        重试加载要求
                      </Button>
                    </Space>
                  ) : null}
                  {submit.isError ? (
                    <Typography.Text type="danger" style={{ fontSize: 12 }}>
                      {submit.error.message}
                    </Typography.Text>
                  ) : null}
                  {withdraw.isError ? (
                    <Typography.Text type="danger" style={{ fontSize: 12 }}>
                      {withdraw.error.message}
                    </Typography.Text>
                  ) : null}
                </Space>
              </Card>

              {isParseActive(report.status) ? (
                <ReportParseProgress reportId={report.id} canReparse={false} />
              ) : null}

              <Card className="eelab-panel" title="报告内容（只读）">
                {template.isPending ? (
                  <Skeleton active paragraph={{ rows: 4 }} />
                ) : template.isError ? (
                  <RequestState query={template}>{() => null}</RequestState>
                ) : (
                  <SectionPreview sections={template.data.sections} content={report.content} />
                )}
              </Card>

              <Card className="eelab-panel" title="版本历史">
                <Table<ReportVersionOut>
                  size="small"
                  rowKey={(row) => row.id}
                  pagination={false}
                  dataSource={versions.data?.items ?? []}
                  columns={columns}
                  loading={versions.isPending}
                  locale={{ emptyText: "暂无版本记录" }}
                />
              </Card>

              <VersionPreview
                reportId={id}
                version={previewVersion}
                onClose={() => setPreviewVersion(null)}
              />
            </Space>
          </>
        );
      }}
    </RequestState>
  );
}

const VERSION_KIND_LABEL: Record<ReportVersionOut["kind"], string> = {
  DRAFT: "草稿",
  SUBMISSION: "提交快照",
  IMPORTED: "教师导入",
  ROLLBACK: "回滚副本",
};

/** 单版正文预览：正文按当前模板章节渲染，旧版章节缺失时显示（空）；可编辑态可回到该版。 */
function VersionPreview({
  reportId,
  version,
  onClose,
}: {
  reportId: number;
  version: number | null;
  onClose: () => void;
}) {
  const { message, modal } = App.useApp();
  const queryClient = useQueryClient();
  const detail = useQuery({
    queryKey: ["reports", "version", reportId, version],
    queryFn: ({ signal }) => fetchReportVersion(reportId, version!, signal),
    enabled: version != null,
  });
  const report = useQuery({
    queryKey: ["reports", "detail", reportId],
    queryFn: ({ signal }) => fetchReportDetail(reportId, signal),
    enabled: version != null,
  });
  const template = useQuery({
    queryKey: ["experiments", "template", report.data?.experiment_id],
    queryFn: ({ signal }) => fetchExperimentTemplate(report.data!.experiment_id, signal),
    enabled: report.data != null,
  });
  // 回到旧版不是"撤销"：后端复制成正文相同的新版本，历史一条不删（第 13.2 节）。
  const rollback = useMutation({
    mutationFn: (toVersion: number) => rollbackReport(reportId, toVersion),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["reports"] });
      message.success(`已回到 v${version}，正文复制为一个新版本`);
      onClose();
    },
  });
  const canRollback =
    version != null && report.data != null && canEditReport(report.data.status) && version !== report.data.latest_version;

  const askRollback = () => {
    if (version == null) return;
    modal.confirm({
      title: `回到 v${version}？`,
      content: "当前正文会被这一版覆盖，并保存成一个新版本；版本历史不会删除。",
      okText: "确认回到",
      cancelText: "取消",
      onOk: () => rollback.mutateAsync(version),
    });
  };

  return (
    <Modal
      open={version != null}
      title={version == null ? "" : `版本 v${version} 正文`}
      footer={
        <Space>
          {canRollback ? (
            <Button danger loading={rollback.isPending} onClick={askRollback}>
              回到这一版
            </Button>
          ) : null}
          <Button onClick={onClose}>关闭</Button>
        </Space>
      }
      onCancel={onClose}
      width={720}
    >
      {detail.isPending ? <Skeleton active paragraph={{ rows: 5 }} /> : null}
      {detail.isError ? <RequestState query={detail}>{() => null}</RequestState> : null}
      {detail.data && template.data ? (
        <SectionPreview sections={template.data.sections} content={detail.data.content} />
      ) : null}
      {rollback.isError ? (
        <Typography.Text type="danger" style={{ fontSize: 12 }}>
          {rollback.error.message}
        </Typography.Text>
      ) : null}
    </Modal>
  );
}
