import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { Alert, App, Button, Card, Form, Input, InputNumber, Modal, Select, Space, Table, Typography } from "antd";
import type { ColumnsType } from "antd/es/table";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiErrorHint } from "@/api/envelope";
import {
  createExperiment,
  EXPERIMENT_STATUS_LABEL,
  EXPERIMENT_STATUS_TONE,
  listExperiments,
} from "@/api/modules/experiments";
import type { ExperimentStatus } from "@/api/modules/experiments";
import type { ExperimentSummary } from "@/api/types/draft";
import { listCourses } from "@/api/modules/teaching";
import PageHeader from "@/components/PageHeader";
import RequestState from "@/components/RequestState";
import StatusTag from "@/components/StatusTag";
import { formatDate } from "@/features/datetime";

function formatDue(value: string | null): string {
  return value ? formatDate(value) : "未设置";
}

/**
 * #26 任务与模板列表：课程 + 状态筛选，服务端分页（复用请求层的信封与错误口径）。
 * 点行进详情走「材料 → 草案审核 → 模板 → 确认 → 下发」动线。
 */
export default function TeacherTasksPage() {
  const navigate = useNavigate();
  const { message } = App.useApp();
  const queryClient = useQueryClient();
  const [courseId, setCourseId] = useState<number>();
  const [status, setStatus] = useState<ExperimentStatus>();
  const [page, setPage] = useState(1);
  const [createOpen, setCreateOpen] = useState(false);
  const [form] = Form.useForm<{ course_id: number; title: string; summary?: string; max_score?: number }>();

  const courses = useQuery({ queryKey: ["teaching", "courses"], queryFn: () => listCourses() });

  const list = useQuery({
    queryKey: ["experiments", "manage", courseId ?? "all", status ?? "all", page],
    queryFn: ({ signal }) => listExperiments(courseId, page, 20, signal, status),
  });

  const create = useMutation({
    mutationFn: (values: { course_id: number; title: string; summary?: string; max_score?: number }) =>
      createExperiment({ ...values, max_score: values.max_score ?? 100 }),
    onSuccess: async (experiment) => {
      message.success("已创建实验，进入详情上传材料并生成草案");
      setCreateOpen(false);
      form.resetFields();
      await queryClient.invalidateQueries({ queryKey: ["experiments", "manage"] });
      navigate(`/teacher/tasks/${experiment.id}`);
    },
  });

  const columns: ColumnsType<ExperimentSummary> = [
    {
      title: "实验",
      key: "title",
      render: (_, row) => (
        <Space orientation="vertical" size={2}>
          <Typography.Text strong>{row.title}</Typography.Text>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            #{row.experiment_id}
          </Typography.Text>
        </Space>
      ),
    },
    {
      title: "状态",
      key: "status",
      width: 150,
      render: (_, row) => (
        <StatusTag tone={EXPERIMENT_STATUS_TONE[row.status]}>{EXPERIMENT_STATUS_LABEL[row.status]}</StatusTag>
      ),
    },
    { title: "截止", key: "due", width: 140, render: (_, row) => formatDue(row.due_at) },
    {
      title: "操作",
      key: "action",
      width: 120,
      render: (_, row) => (
        <Button size="small" type="link" onClick={() => navigate(`/teacher/tasks/${row.experiment_id}`)}>
          管理
        </Button>
      ),
    },
  ];

  return (
    <>
      <PageHeader
        title="任务与模板"
        description="按课程与状态筛选实验；进详情走「材料 → 草案审核 → 模板 → 确认 → 下发」。"
        extra={
          <Space size={8}>
            <Select
              allowClear
              aria-label="按课程筛选"
              placeholder="全部课程"
              style={{ width: 180 }}
              value={courseId}
              loading={courses.isPending}
              options={(courses.data?.items ?? []).map((course) => ({ value: course.id, label: `${course.code} · ${course.name}` }))}
              onChange={(value) => {
                setCourseId(value);
                setPage(1);
              }}
            />
            <Select
              allowClear
              aria-label="按状态筛选"
              placeholder="全部状态"
              style={{ width: 140 }}
              value={status}
              options={[
                { value: "DRAFT", label: EXPERIMENT_STATUS_LABEL.DRAFT },
                { value: "PUBLISHED", label: EXPERIMENT_STATUS_LABEL.PUBLISHED },
              ]}
              onChange={(value) => {
                setStatus(value);
                setPage(1);
              }}
            />
            <Button type="primary" onClick={() => setCreateOpen(true)}>
              新建实验
            </Button>
          </Space>
        }
      />
      <Card className="eelab-panel">
        <RequestState query={list}>
          {(data) => (
            <Table
              rowKey="experiment_id"
              size="small"
              columns={columns}
              dataSource={data.items}
              onRow={(row) => ({ onDoubleClick: () => navigate(`/teacher/tasks/${row.experiment_id}`) })}
              locale={{ emptyText: "还没有实验，点右上角新建" }}
              pagination={{
                current: data.page,
                pageSize: data.page_size,
                total: data.total,
                showSizeChanger: false,
                onChange: (next) => setPage(next),
              }}
            />
          )}
        </RequestState>

        <Modal
          open={createOpen}
          title="新建实验"
          okText="创建并进入"
          cancelText="取消"
          confirmLoading={create.isPending}
          onCancel={() => setCreateOpen(false)}
          onOk={() => form.submit()}
        >
          <Form form={form} layout="vertical" onFinish={(values) => create.mutate(values)}>
            {/* 4xx（如课程权限不足）要在弹窗内看得见，否则用户只看到按钮停转，误以为没点上。 */}
            {create.isError ? (
              <Alert
                type="error"
                showIcon
                style={{ marginBottom: 12 }}
                title={apiErrorHint(create.error)}
              />
            ) : null}
            <Form.Item name="course_id" label="所属课程" rules={[{ required: true, message: "请选择课程" }]}>
              <Select
                placeholder="选择课程"
                options={(courses.data?.items ?? []).map((course) => ({ value: course.id, label: `${course.code} · ${course.name}` }))}
              />
            </Form.Item>
            <Form.Item name="title" label="实验标题" rules={[{ required: true, message: "请填写标题" }]}>
              <Input placeholder="如：实验八 电源稳压设计" maxLength={128} />
            </Form.Item>
            <Form.Item name="summary" label="一句话说明" tooltip="留空则不填">
              <Input.TextArea rows={2} maxLength={500} />
            </Form.Item>
            <Form.Item name="max_score" label="满分" initialValue={100}>
              <InputNumber min={1} max={1000} style={{ width: 160 }} />
            </Form.Item>
          </Form>
        </Modal>
      </Card>
    </>
  );
}
