import { useQuery } from "@tanstack/react-query";
import { Alert, Button, Card, Skeleton, Space, Table, Typography } from "antd";
import type { ColumnsType } from "antd/es/table";
import { useNavigate } from "react-router-dom";
import { listAllExperiments } from "@/api/modules/experiments";
import {
  listAllReports,
  REPORT_STATUS_LABEL,
  REPORT_STATUS_TONE,
} from "@/api/modules/reports";
import PageHeader from "@/components/PageHeader";
import RequestState from "@/components/RequestState";
import StatusTag from "@/components/StatusTag";
import { buildTasks, formatDue, taskAction, type StudentTask } from "@/features/studentTasks";

/**
 * #21 学生任务列表：实验（下发）× 我的报告（状态机）join，下一步按状态分发。
 * 两侧都逐页收集（listAllExperiments / listAllReports）——只取第 1 页会让后面的任务消失、
 * 已有报告被 join 成"尚未创建"。成绩反馈归 #25、正文编辑归 #22–#24，这里只接通提交动线。
 */
export default function StudentHome() {
  const navigate = useNavigate();
  const experiments = useQuery({
    queryKey: ["experiments", "list", "all"],
    queryFn: ({ signal }) => listAllExperiments(undefined, { signal }),
  });
  const reports = useQuery({
    queryKey: ["reports", "list", "mine"],
    queryFn: ({ signal }) => listAllReports({}, { signal }),
  });

  const isReady = !experiments.isPending && !reports.isPending && !experiments.isError && !reports.isError;
  const tasks = isReady ? buildTasks(experiments.data.items, reports.data.items) : [];
  const pendingTodo = tasks.filter(
    (task) => task.report && taskAction(task).kind === "report" && task.report.status === "DRAFT",
  ).length;
  const pendingRevise = tasks.filter(
    (task) => task.report?.status === "RETURNED",
  ).length;

  const head = (
    <PageHeader
      title="实验报告"
      description="按实验跟踪报告进度与截止时间；成绩以教师确认后的发布为准。"
      extra={
        isReady ? (
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            共 {tasks.length} 项 · {pendingTodo} 份待完成 · {pendingRevise} 份待修改
          </Typography.Text>
        ) : null
      }
    />
  );

  if (experiments.isPending || reports.isPending) {
    return (
      <>
        {head}
        <Card className="eelab-panel">
          <Skeleton active paragraph={{ rows: 4 }} />
        </Card>
      </>
    );
  }
  if (experiments.isError) {
    return (
      <>
        {head}
        <Card className="eelab-panel">
          <RequestState query={experiments}>{() => null}</RequestState>
        </Card>
      </>
    );
  }
  if (reports.isError) {
    return (
      <>
        {head}
        <Card className="eelab-panel">
          <RequestState query={reports}>{() => null}</RequestState>
        </Card>
      </>
    );
  }

  // 后端过滤后的总数可能大于取到的条数（撞上翻页轮数上限），这时"共 N 项"必须是实际取到的数。
  const incomplete = experiments.data.truncated || reports.data.truncated;

  const openRequirements = (experimentId: number) =>
    navigate(`/student/experiments/${experimentId}/requirements`);
  const openReport = (reportId: number) => navigate(`/student/reports/${reportId}`);

  const columns: ColumnsType<StudentTask> = [
    {
      title: "实验报告",
      key: "title",
      render: (_, task) => (
        <Space orientation="vertical" size={2}>
          <Typography.Text strong>{task.experiment.title}</Typography.Text>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            {task.report ? task.report.title : "报告尚未创建"}
          </Typography.Text>
        </Space>
      ),
    },
    {
      title: "提交状态",
      key: "status",
      width: 180,
      render: (_, task) => {
        if (task.experiment.status !== "PUBLISHED") {
          return <StatusTag tone="neutral">未下发</StatusTag>;
        }
        if (!task.report) return <StatusTag tone="neutral">尚未开始</StatusTag>;
        const status = task.report.status;
        return <StatusTag tone={REPORT_STATUS_TONE[status]}>{REPORT_STATUS_LABEL[status]}</StatusTag>;
      },
    },
    {
      title: "截止时间",
      key: "due",
      width: 170,
      render: (_, task) => {
        const due = formatDue(task.experiment.due_at);
        return (
          <Space orientation="vertical" size={2}>
            <Typography.Text>{due.date}</Typography.Text>
            <Typography.Text
              type={due.urgent ? "warning" : "secondary"}
              style={{ fontSize: 12, fontWeight: due.urgent ? 500 : undefined }}
            >
              {due.sub}
            </Typography.Text>
          </Space>
        );
      },
    },
    {
      title: "下一步",
      key: "action",
      width: 200,
      render: (_, task) => {
        const action = taskAction(task);
        if (action.kind === "none") {
          return (
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              等待教师下发
            </Typography.Text>
          );
        }
        const reportId = task.report?.id;
        return (
          <Space size={8}>
            <Button
              size="small"
              type={action.kind === "report" ? "primary" : "default"}
              onClick={() =>
                action.kind === "report" && reportId != null
                  ? openReport(reportId)
                  : openRequirements(task.experiment.experiment_id)
              }
            >
              {action.label}
            </Button>
            {task.report ? (
              <Button
                size="small"
                type="link"
                onClick={() => openRequirements(task.experiment.experiment_id)}
              >
                要求
              </Button>
            ) : null}
          </Space>
        );
      },
    },
  ];

  return (
    <>
      {head}
      <Card className="eelab-panel">
        {incomplete ? (
          <Alert
            type="warning"
            showIcon
            title={`任务较多，本页只取到前 ${tasks.length} 项（共 ${experiments.data.total} 项），刷新或按课程筛选后再看。`}
            style={{ marginBottom: 12 }}
          />
        ) : null}
        <Table<StudentTask>
          size="small"
          rowKey={(task) => task.experiment.experiment_id}
          pagination={false}
          dataSource={tasks}
          columns={columns}
          locale={{ emptyText: "暂无下发的实验任务" }}
        />
      </Card>
    </>
  );
}
