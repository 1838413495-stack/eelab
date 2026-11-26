import { useMemo, useState } from "react";
import type { Key } from "react";
import {
  Alert,
  App,
  Button,
  Card,
  Descriptions,
  Drawer,
  Empty,
  Input,
  Modal,
  Select,
  Space,
  Table,
  Tabs,
  Typography,
} from "antd";
import type { ColumnsType } from "antd/es/table";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { listAllExperiments } from "@/api/modules/experiments";
import {
  confirmReport,
  fetchImportBatch,
  fetchReportDetail,
  importReports,
  listAllReportAnomalies,
  listAllReports,
  listAllRosterGaps,
  REPORT_STATUS_LABEL,
  REPORT_STATUS_TONE,
  canReparseReport,
  reparseReport,
  resolveReportAnomaly,
  returnReport,
} from "@/api/modules/reports";
import type {
  ImportBatchOut,
  ImportItemOut,
  ReportAnomalyOut,
  ReportOut,
  RosterGapOut,
} from "@/api/modules/reports";
import { listAllClasses, listAllClassStudents, listCourses } from "@/api/modules/teaching";
import { reportOriginalRejection, uploadReportOriginal } from "@/api/modules/files";
import PageHeader from "@/components/PageHeader";
import RequestState from "@/components/RequestState";
import StatusTag from "@/components/StatusTag";
import {
  allRowsMatch,
  anomalyKindLabel,
  canConfirmReport,
  canReturnReport,
  gapDisplay,
  openAnomalies,
  SUBMISSION_TABS,
} from "@/features/submissions";
import type { SubmissionTab } from "@/features/submissions";
import { formatDateTime } from "@/features/datetime";

function formatTime(value: string | null): string {
  return formatDateTime(value);
}

function newIdempotencyKey(): string {
  return globalThis.crypto?.randomUUID?.().replace(/-/g, "") ?? `${Date.now()}-${Math.random()}`;
}

interface IdentityName {
  name: string;
  student_no: string | null;
}

/**
 * #28 教师提交管理台：按实验看四类待办（未提交 / 异常 / 待复核 / 全部），
 * 支持历史报告批量导入与退回、确认、重解析。批阅本身归 #29，这里只做提交侧的集中处理。
 */
export default function TeacherSubmissionsPage() {
  const { message, modal } = App.useApp();
  const queryClient = useQueryClient();
  const [courseId, setCourseId] = useState<number>();
  const [pickedExperimentId, setPickedExperimentId] = useState<number>();
  const [tab, setTab] = useState<SubmissionTab>("gaps");
  const [selectedKeys, setSelectedKeys] = useState<Key[]>([]);
  const [noteDialog, setNoteDialog] = useState<{ mode: "return" | "resolve"; ids: number[] } | null>(null);
  const [note, setNote] = useState("");
  const [detailId, setDetailId] = useState<number | null>(null);
  const [importOpen, setImportOpen] = useState(false);

  const courses = useQuery({
    queryKey: ["teaching", "courses"],
    queryFn: () => listCourses(),
  });

  const experiments = useQuery({
    queryKey: ["experiments", "list", courseId ?? "all"],
    queryFn: ({ signal }) => listAllExperiments(courseId, { signal }),
  });

  const experimentItems = experiments.data?.items ?? [];
  // 选中项随课程联动：换了课程后旧实验不在列表里就落到第一个，不用 effect 回写 state。
  const selectedExperiment =
    experimentItems.find((item) => item.experiment_id === pickedExperimentId) ?? experimentItems[0];
  const experimentId = selectedExperiment?.experiment_id;
  const noAssignedClass = selectedExperiment?.class_ids?.length === 0;

  /** 姓名回填：报告接口只给 student_id，名单从教学班拼一张映射表。 */
  const roster = useQuery({
    queryKey: ["teaching", "roster", courseId ?? "all"],
    queryFn: async ({ signal }) => {
      const classes = await listAllClasses(courseId, { signal });
      const lists = await Promise.all(
        classes.items.map((row) => listAllClassStudents(row.id, { signal })),
      );
      const map = new Map<number, IdentityName>();
      for (const list of lists) {
        for (const student of list.items) {
          map.set(student.student_id, { name: student.name, student_no: student.student_no });
        }
      }
      return map;
    },
  });

  const gaps = useQuery({
    queryKey: ["reports", "roster-gaps", experimentId],
    queryFn: ({ signal }) => listAllRosterGaps(experimentId as number, { signal }),
    enabled: experimentId != null && !noAssignedClass,
  });

  const anomalies = useQuery({
    queryKey: ["reports", "anomalies", "OPEN", experimentId],
    queryFn: ({ signal }) =>
      listAllReportAnomalies({ status: "OPEN", experiment_id: experimentId }, { signal }),
    enabled: experimentId != null,
  });

  const reports = useQuery({
    queryKey: ["reports", "list", "experiment", experimentId],
    queryFn: ({ signal }) => listAllReports({ experiment_id: experimentId }, { signal }),
    enabled: experimentId != null,
  });

  const reportRows = useMemo(() => reports.data?.items ?? [], [reports.data]);
  const reviewRows = useMemo(
    () => reportRows.filter((row) => row.status === "AWAITING_REVIEW"),
    [reportRows],
  );
  const anomalyRows = anomalies.data?.items ?? [];
  const gapRows = gaps.data?.items ?? [];
  const selectedReports = reportRows.filter((row) => selectedKeys.includes(row.id));

  const action = useMutation({
    mutationFn: async (input: { id: number; kind: "return" | "confirm" | "reparse"; note?: string }) => {
      if (input.kind === "return") return returnReport(input.id, input.note ?? null);
      if (input.kind === "confirm") return confirmReport(input.id);
      return reparseReport(input.id);
    },
  });

  const resolveAction = useMutation({
    mutationFn: (input: { id: number; note: string | null }) =>
      resolveReportAnomaly(input.id, input.note),
  });

  const names = roster.data;
  const studentLabel = (studentId: number) => {
    const row = names?.get(studentId);
    return row ? `${row.name}（${row.student_no ?? "无学号"}）` : `学生 #${studentId}`;
  };

  const runBatch = (kind: "return" | "confirm" | "reparse", ids: number[], noteText?: string) => {
    if (ids.length === 0) return;
    void (async () => {
      const results = await Promise.allSettled(
        ids.map((id) => action.mutateAsync({ id, kind, note: noteText })),
      );
      const failed = results.filter((result) => result.status === "rejected").length;
      if (failed === 0) {
        message.success(`已处理 ${ids.length} 份报告`);
      } else {
        message.warning(`${ids.length - failed} 份成功，${failed} 份失败；失败项保持原状态，可重试`);
      }
      setSelectedKeys([]);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["reports", "list"] }),
        queryClient.invalidateQueries({ queryKey: ["reports", "anomalies"] }),
        queryClient.invalidateQueries({ queryKey: ["reports", "roster-gaps"] }),
      ]);
    })();
  };

  const confirmBatch = (kind: "confirm" | "reparse", ids: number[]) => {
    modal.confirm({
      title: kind === "confirm" ? `确认 ${ids.length} 份报告的评阅结论？` : `重新解析 ${ids.length} 份报告？`,
      content:
        kind === "confirm"
          ? "确认后报告进入「已评阅 · 待发布」，发布成绩仍走发布批次。"
          : "重新解析会把报告退回解析队列，已有版本与历史不删。",
      okText: kind === "confirm" ? "确认" : "重新解析",
      cancelText: "取消",
      onOk: () => runBatch(kind, ids),
    });
  };

  const submitNote = (mode: "return" | "resolve", ids: number[], noteText: string) => {
    void (async () => {
      if (mode === "return") {
        runBatch("return", ids, noteText || undefined);
      } else {
        const results = await Promise.allSettled(
          ids.map((id) => resolveAction.mutateAsync({ id, note: noteText || null })),
        );
        const failed = results.filter((result) => result.status === "rejected").length;
        if (failed === 0) message.success(`已标记 ${ids.length} 条异常为已处理`);
        else message.warning(`${ids.length - failed} 条成功，${failed} 条失败，可重试`);
        await queryClient.invalidateQueries({ queryKey: ["reports", "anomalies"] });
      }
      setNote("");
      setNoteDialog(null);
    })();
  };

  const openReturn = (ids: number[]) => {
    setNote("");
    setNoteDialog({ mode: "return", ids });
  };
  const openResolve = (ids: number[]) => {
    setNote("");
    setNoteDialog({ mode: "resolve", ids });
  };

  const statusCell = (status: ReportOut["status"]) => (
    <StatusTag tone={REPORT_STATUS_TONE[status]}>{REPORT_STATUS_LABEL[status]}</StatusTag>
  );

  const reportActions = (row: ReportOut) => (
    <Space size={4} wrap>
      <Button size="small" type="link" onClick={() => setDetailId(row.id)}>
        详情
      </Button>
      {canReturnReport(row.status) ? (
        <Button size="small" type="link" onClick={() => openReturn([row.id])}>
          退回
        </Button>
      ) : null}
      {canConfirmReport(row.status) ? (
        <Button size="small" type="link" onClick={() => confirmBatch("confirm", [row.id])}>
          确认
        </Button>
      ) : null}
      {canReparseReport(row.status) ? (
        <Button size="small" type="link" onClick={() => confirmBatch("reparse", [row.id])}>
          重解析
        </Button>
      ) : null}
    </Space>
  );

  const gapColumns: ColumnsType<RosterGapOut> = [
    {
      title: "学生",
      key: "student",
      render: (_, row) => (
        <Space orientation="vertical" size={2}>
          <Typography.Text strong>{row.name}</Typography.Text>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            {row.student_no ?? "无学号"}
          </Typography.Text>
        </Space>
      ),
    },
    {
      title: "提交情况",
      key: "gap",
      width: 200,
      render: (_, row) => {
        const view = gapDisplay(row);
        return <StatusTag tone={view.tone}>{view.label}</StatusTag>;
      },
    },
    {
      title: "操作",
      key: "action",
      width: 140,
      render: (_, row) =>
        row.report_id != null ? (
          <Button size="small" type="link" onClick={() => setDetailId(row.report_id)}>
            查看报告
          </Button>
        ) : (
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            等待学生开报告
          </Typography.Text>
        ),
    },
  ];

  const anomalyColumns: ColumnsType<ReportAnomalyOut> = [
    {
      title: "类型",
      key: "kind",
      width: 130,
      render: (_, row) => (
        <StatusTag tone="warning">{anomalyKindLabel(row.kind)}</StatusTag>
      ),
    },
    {
      title: "报告",
      key: "report",
      render: (_, row) => {
        const target = reportRows.find((item) => item.id === row.report_id);
        return (
          <Space orientation="vertical" size={2}>
            <Typography.Text strong>{target?.title ?? `报告 #${row.report_id}`}</Typography.Text>
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              {target ? studentLabel(target.student_id) : "—"}
            </Typography.Text>
          </Space>
        );
      },
    },
    {
      title: "错误码 / 说明",
      key: "code",
      render: (_, row) => (
        <Space orientation="vertical" size={2}>
          <Typography.Text code>{row.error_code ?? "—"}</Typography.Text>
          {row.note ? (
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              {row.note}
            </Typography.Text>
          ) : null}
        </Space>
      ),
    },
    { title: "产生时间", dataIndex: "created_at", width: 180, render: (value: string) => formatTime(value) },
    {
      title: "操作",
      key: "action",
      width: 190,
      render: (_, row) => (
        <Space size={4}>
          <Button size="small" type="link" onClick={() => setDetailId(row.report_id)}>
            详情
          </Button>
          <Button size="small" type="link" onClick={() => openResolve([row.id])}>
            标记已处理
          </Button>
        </Space>
      ),
    },
  ];

  const reportColumns: ColumnsType<ReportOut> = [
    {
      title: "报告",
      key: "title",
      render: (_, row) => (
        <Space orientation="vertical" size={2}>
          <Typography.Text strong>{row.title}</Typography.Text>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            {studentLabel(row.student_id)} · #{row.id}
          </Typography.Text>
        </Space>
      ),
    },
    {
      title: "状态",
      key: "status",
      width: 170,
      render: (_, row) => statusCell(row.status),
    },
    {
      title: "来源",
      key: "source",
      width: 110,
      render: (_, row) => (
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          {row.source === "IMPORTED" ? "历史导入" : "在线提交"}
        </Typography.Text>
      ),
    },
    { title: "提交时间", key: "submitted", width: 180, render: (_, row) => formatTime(row.submitted_at) },
    { title: "操作", key: "action", width: 210, render: (_, row) => reportActions(row) },
  ];

  const activeCount =
    tab === "gaps"
      ? gaps.data?.total ?? 0
      : tab === "anomalies"
        ? anomalies.data?.total ?? 0
        : tab === "review"
          ? reviewRows.length
          : reports.data?.total ?? 0;

  const loading =
    tab === "gaps"
      ? gaps.isPending
      : tab === "anomalies"
        ? anomalies.isPending
        : reports.isPending;

  return (
    <>
      <PageHeader
        title="提交管理"
        description="按实验集中处理四类待办：未提交名单、异常、待复核与全部报告；批阅本身在工作台（#29）。"
        extra={
          <Space size={8}>
            <Select
              allowClear
              aria-label="按课程筛选"
              placeholder="全部课程"
              style={{ width: 180 }}
              value={courseId}
              loading={courses.isPending}
              options={(courses.data?.items ?? []).map((course) => ({
                value: course.id,
                label: `${course.code} · ${course.name}`,
              }))}
              onChange={(value) => setCourseId(value)}
            />
            <Select
              aria-label="选择实验"
              placeholder="选择实验"
              style={{ width: 260 }}
              value={experimentId}
              loading={experiments.isPending}
              options={(experiments.data?.items ?? []).map((experiment) => ({
                value: experiment.experiment_id,
                label: experiment.title,
              }))}
              onChange={(value) => setPickedExperimentId(value)}
            />
            <Button onClick={() => setImportOpen(true)} disabled={experimentId == null}>
              导入历史报告
            </Button>
          </Space>
        }
      />
      <Card className="eelab-panel">
        {experiments.isError ? (
          <RequestState query={experiments}>{() => null}</RequestState>
        ) : experiments.isPending ? (
          <RequestState query={experiments}>{() => null}</RequestState>
        ) : experimentId == null ? (
          <Empty description="先选择一个实验" />
        ) : (
          <Space orientation="vertical" size={16} style={{ width: "100%" }}>
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              当前视图 {activeCount} 条 · 未提交 {noAssignedClass ? "—" : gaps.data?.total ?? "…"} · 未处理异常{" "}
              {anomalies.data?.total ?? "…"} · 待复核 {reviewRows.length} · 全部报告{" "}
              {reports.data?.total ?? "…"}
            </Typography.Text>

            <Tabs
              activeKey={tab}
              items={SUBMISSION_TABS.map((item) => ({ key: item.key, label: item.label }))}
              onChange={(key) => {
                setSelectedKeys([]);
                setTab(key as SubmissionTab);
              }}
            />

            {tab === "gaps" && noAssignedClass && (
              <Empty description="该实验尚未分配班级。将实验下发到班级后，即可查看未提交名单。" />
            )}
            {tab === "gaps" && !noAssignedClass ? (
              <RequestState query={gaps}>
                {() => (
                  <Table
                    rowKey="student_id"
                    size="small"
                    columns={gapColumns}
                    dataSource={gapRows}
                    pagination={false}
                    locale={{ emptyText: "该实验的名单都已完成提交" }}
                  />
                )}
              </RequestState>
            ) : null}

            {tab === "anomalies" ? (
              <RequestState query={anomalies}>
                {() => (
                  <Table
                    rowKey="id"
                    size="small"
                    columns={anomalyColumns}
                    dataSource={anomalyRows}
                    pagination={false}
                    locale={{ emptyText: "没有未处理的异常" }}
                  />
                )}
              </RequestState>
            ) : null}

            {tab === "review" || tab === "all" ? (
              <RequestState query={reports}>
                {() => (
                  <Space orientation="vertical" size={12} style={{ width: "100%" }}>
                    <Space size={8} wrap>
                      <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                        已选 {selectedKeys.length} 份
                      </Typography.Text>
                      <Button
                        size="small"
                        disabled={!allRowsMatch(selectedReports, (row) => canReturnReport(row.status))}
                        onClick={() => openReturn(selectedReports.map((row) => row.id))}
                      >
                        批量退回
                      </Button>
                      <Button
                        size="small"
                        disabled={!allRowsMatch(selectedReports, (row) => canConfirmReport(row.status))}
                        onClick={() => confirmBatch("confirm", selectedReports.map((row) => row.id))}
                      >
                        批量确认
                      </Button>
                      <Button
                        size="small"
                        disabled={!allRowsMatch(selectedReports, (row) => canReparseReport(row.status))}
                        onClick={() => confirmBatch("reparse", selectedReports.map((row) => row.id))}
                      >
                        批量重解析
                      </Button>
                    </Space>
                    <Table
                      rowKey="id"
                      size="small"
                      loading={loading}
                      columns={reportColumns}
                      dataSource={tab === "review" ? reviewRows : reportRows}
                      rowSelection={{
                        selectedRowKeys: selectedKeys,
                        onChange: setSelectedKeys,
                      }}
                      pagination={{ pageSize: 20, showSizeChanger: false }}
                      locale={{ emptyText: tab === "review" ? "没有待复核的报告" : "该实验还没有报告" }}
                    />
                  </Space>
                )}
              </RequestState>
            ) : null}
          </Space>
        )}

        <Modal
          open={noteDialog != null}
          title={noteDialog?.mode === "resolve" ? "标记异常已处理" : "退回修改"}
          okText={noteDialog?.mode === "resolve" ? "标记已处理" : "退回"}
          cancelText="取消"
          confirmLoading={action.isPending || resolveAction.isPending}
          onCancel={() => setNoteDialog(null)}
          onOk={() => {
            if (!noteDialog) return;
            submitNote(noteDialog.mode, noteDialog.ids, note);
          }}
        >
          <Space orientation="vertical" size={8} style={{ width: "100%" }}>
            <Typography.Text>
              {noteDialog?.mode === "resolve"
                ? "异常不会删除，只标记为已处理并留档。"
                : "退回后学生可以继续编辑并重新提交，历史版本保留。"}
            </Typography.Text>
            <Input.TextArea
              rows={3}
              value={note}
              placeholder={noteDialog?.mode === "resolve" ? "处理说明（可选）" : "退回理由（建议填写）"}
              onChange={(event) => setNote(event.target.value)}
            />
          </Space>
        </Modal>

        <ReportDetailDrawer
          reportId={detailId}
          onClose={() => setDetailId(null)}
          onReturn={(id) => openReturn([id])}
          onConfirm={(id) => confirmBatch("confirm", [id])}
          onReparse={(id) => confirmBatch("reparse", [id])}
          onResolve={(id) => openResolve([id])}
          studentLabel={studentLabel}
        />

        {importOpen && experimentId != null ? (
          <ImportModal
            experimentId={experimentId}
            onClose={() => setImportOpen(false)}
            onImported={async () => {
              await Promise.all([
                queryClient.invalidateQueries({ queryKey: ["reports", "list"] }),
                queryClient.invalidateQueries({ queryKey: ["reports", "roster-gaps"] }),
                queryClient.invalidateQueries({ queryKey: ["reports", "anomalies"] }),
              ]);
            }}
          />
        ) : null}
      </Card>
    </>
  );
}

function ReportDetailDrawer({
  reportId,
  studentLabel,
  onClose,
  onReturn,
  onConfirm,
  onReparse,
  onResolve,
}: {
  reportId: number | null;
  studentLabel: (id: number) => string;
  onClose: () => void;
  onReturn: (id: number) => void;
  onConfirm: (id: number) => void;
  onReparse: (id: number) => void;
  onResolve: (id: number) => void;
}) {
  const detail = useQuery({
    queryKey: ["reports", "detail", reportId],
    queryFn: ({ signal }) => fetchReportDetail(reportId as number, signal),
    enabled: reportId != null,
  });

  return (
    <Drawer
      open={reportId != null}
      size={520}
      title="报告详情"
      onClose={onClose}
      extra={
        detail.data ? (
          <Space size={4}>
            {canReturnReport(detail.data.status) ? (
              <Button size="small" onClick={() => onReturn(detail.data.id)}>
                退回
              </Button>
            ) : null}
            {canConfirmReport(detail.data.status) ? (
              <Button size="small" type="primary" onClick={() => onConfirm(detail.data.id)}>
                确认
              </Button>
            ) : null}
            {canReparseReport(detail.data.status) ? (
              <Button size="small" onClick={() => onReparse(detail.data.id)}>
                重解析
              </Button>
            ) : null}
          </Space>
        ) : null
      }
    >
      <RequestState query={detail}>
        {(data) => (
          <Space orientation="vertical" size={16} style={{ width: "100%" }}>
            <Descriptions
              size="small"
              column={1}
              items={[
                { key: "title", label: "标题", children: data.title },
                { key: "student", label: "学生", children: studentLabel(data.student_id) },
                {
                  key: "status",
                  label: "状态",
                  children: (
                    <StatusTag tone={REPORT_STATUS_TONE[data.status]}>
                      {REPORT_STATUS_LABEL[data.status]}
                    </StatusTag>
                  ),
                },
                { key: "source", label: "来源", children: data.source === "IMPORTED" ? "历史导入" : "在线提交" },
                { key: "version", label: "最新版本", children: `v${data.latest_version}` },
                { key: "submitted", label: "提交时间", children: formatTime(data.submitted_at) },
                { key: "batch", label: "导入批次", children: data.import_batch_id ?? "—" },
              ]}
            />
            <Typography.Text strong>未处理异常</Typography.Text>
            {openAnomalies(data.anomalies).length === 0 ? (
              <Typography.Text type="secondary">没有未处理异常。</Typography.Text>
            ) : (
              <Space orientation="vertical" size={8} style={{ width: "100%" }}>
                {openAnomalies(data.anomalies).map((anomaly) => (
                  <Alert
                    key={anomaly.id}
                    type="warning"
                    showIcon
                    title={`${anomalyKindLabel(anomaly.kind)} · ${anomaly.error_code ?? "无错误码"}`}
                    description={anomaly.note ?? undefined}
                    action={
                      <Button size="small" onClick={() => onResolve(anomaly.id)}>
                        标记已处理
                      </Button>
                    }
                  />
                ))}
              </Space>
            )}
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              正文与逐条证据的审阅界面归批阅工作台（#29），这里只处理提交侧状态。
            </Typography.Text>
          </Space>
        )}
      </RequestState>
    </Drawer>
  );
}

interface ImportRow {
  key: number;
  studentNo: string;
  file: File | null;
}

function ImportModal({
  experimentId,
  onClose,
  onImported,
}: {
  experimentId: number;
  onClose: () => void;
  onImported: () => Promise<void>;
}) {
  const { message } = App.useApp();
  const [rows, setRows] = useState<ImportRow[]>([{ key: 1, studentNo: "", file: null }]);
  const [nextKey, setNextKey] = useState(2);
  const [result, setResult] = useState<{ output: Awaited<ReturnType<typeof importReports>>; items: ImportItemOut[] } | null>(null);
  const [batch, setBatch] = useState<ImportBatchOut | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const patch = (key: number, next: Partial<ImportRow>) => {
    setRows((current) => current.map((row) => (row.key === key ? { ...row, ...next } : row)));
  };

  const submit = () => {
    void (async () => {
      setError(null);
      const filled = rows.filter((row) => row.studentNo.trim() || row.file);
      if (filled.length === 0) {
        setError("至少填写一条：学号 + 报告原件。");
        return;
      }
      for (const row of filled) {
        if (!row.studentNo.trim() || !row.file) {
          setError("每条都要同时有学号和报告原件。");
          return;
        }
        const rejection = reportOriginalRejection(row.file);
        if (rejection) {
          setError(`学号 ${row.studentNo}：${rejection}`);
          return;
        }
      }

      setSubmitting(true);
      try {
        const items: { student_no: string; file_id: number }[] = [];
        for (const row of filled) {
          const file = await uploadReportOriginal(row.file as File);
          items.push({ student_no: row.studentNo.trim(), file_id: file.file_id });
        }
        const output = await importReports(experimentId, items, { idempotencyKey: newIdempotencyKey() });
        const detail = await fetchImportBatch(output.batch_id);
        setResult({ output, items: detail.items });
        setBatch(detail);
        await onImported();
        message.success(`导入完成：成功 ${output.created} 条，失败 ${output.failed} 条`);
      } catch (cause) {
        setError(cause instanceof Error ? cause.message : String(cause));
      } finally {
        setSubmitting(false);
      }
    })();
  };

  return (
    <Modal
      open
      width={780}
      title="导入历史报告"
      okText={result ? "完成" : "开始导入"}
      cancelText={result ? "关闭" : "取消"}
      confirmLoading={submitting}
      onCancel={onClose}
      onOk={() => {
        if (result) onClose();
        else submit();
      }}
    >
      {result ? (
        <Space orientation="vertical" size={12} style={{ width: "100%" }}>
          <Alert
            type={result.output.failed > 0 ? "warning" : "success"}
            showIcon
            title={`批次 #${result.output.batch_id} · 共 ${result.output.total} 条，成功 ${result.output.created} 条，失败 ${result.output.failed} 条`}
            description={result.output.replayed ? "该批次是同一幂等键的重放，没有重复导入。" : undefined}
          />
          <Table
            rowKey="id"
            size="small"
            pagination={false}
            dataSource={result.items}
            columns={[
              { title: "学号", dataIndex: "student_no", width: 130 },
              {
                title: "结果",
                key: "outcome",
                width: 100,
                render: (_, row: ImportItemOut) => (
                  <StatusTag tone={row.outcome === "CREATED" ? "success" : "warning"}>
                    {row.outcome === "CREATED" ? "已创建" : "失败"}
                  </StatusTag>
                ),
              },
              {
                title: "说明",
                key: "reason",
                render: (_, row: ImportItemOut) => row.reason ?? (row.report_id ? `报告 #${row.report_id}` : "—"),
              },
            ]}
          />
          {batch ? (
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              批次时间 {formatTime(batch.created_at)} · 导入人 #{batch.imported_by}
            </Typography.Text>
          ) : null}
        </Space>
      ) : (
        <Space orientation="vertical" size={12} style={{ width: "100%" }}>
          <Typography.Text type="secondary">
            每个文件对应一名学生的历史报告。报告原件支持 PDF / DOC / DOCX / TXT，单个不超过 80 MB。
          </Typography.Text>
          {rows.map((row) => (
            <Space key={row.key} align="start" style={{ width: "100%" }}>
              <Input
                style={{ width: 180 }}
                placeholder="学号"
                value={row.studentNo}
                onChange={(event) => patch(row.key, { studentNo: event.target.value })}
              />
              <input
                type="file"
                accept=".pdf,.doc,.docx,.txt"
                onChange={(event) => patch(row.key, { file: event.target.files?.[0] ?? null })}
              />
              {rows.length > 1 ? (
                <Button
                  size="small"
                  type="text"
                  onClick={() => setRows((current) => current.filter((item) => item.key !== row.key))}
                >
                  移除
                </Button>
              ) : null}
            </Space>
          ))}
          <Button
            size="small"
            onClick={() => {
              setRows((current) => [...current, { key: nextKey, studentNo: "", file: null }]);
              setNextKey((value) => value + 1);
            }}
          >
            添加一行
          </Button>
          {error ? <Alert type="error" showIcon title={error} /> : null}
        </Space>
      )}
    </Modal>
  );
}
