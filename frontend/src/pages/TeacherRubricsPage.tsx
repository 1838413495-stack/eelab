import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { App, Button, Card, Form, Input, InputNumber, Modal, Select, Space, Table, Typography } from "antd";
import type { ColumnsType } from "antd/es/table";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { listExperiments } from "@/api/modules/experiments";
import { createRubric, listRubrics } from "@/api/modules/rubrics";
import type { RubricRead, RubricStatus } from "@/api/modules/rubrics";
import { listCourses } from "@/api/modules/teaching";
import PageHeader from "@/components/PageHeader";
import RequestState from "@/components/RequestState";
import StatusTag from "@/components/StatusTag";
import { DEFAULT_RUBRIC_DIMENSIONS } from "@/features/rubric";

const RUBRIC_STATUS_LABEL: Record<RubricStatus, string> = { ACTIVE: "启用", ARCHIVED: "已归档" };
const RUBRIC_STATUS_TONE: Record<RubricStatus, "success" | "neutral"> = { ACTIVE: "success", ARCHIVED: "neutral" };

interface CreateForm {
  name: string;
  description?: string;
  experiment_id?: number;
  course_id?: number;
  total_score?: number;
}

/**
 * #27 量规列表：按状态筛选（含归档，口径同服务端——默认不过滤归档），
 * 新建落默认五维首版草案，进详情做维度编辑与确认生效。
 */
export default function TeacherRubricsPage() {
  const navigate = useNavigate();
  const { message } = App.useApp();
  const queryClient = useQueryClient();
  const [status, setStatus] = useState<RubricStatus>();
  const [page, setPage] = useState(1);
  const [createOpen, setCreateOpen] = useState(false);
  const [form] = Form.useForm<CreateForm>();

  const list = useQuery({
    queryKey: ["rubrics", "list", status ?? "all", page],
    queryFn: ({ signal }) => listRubrics({ status, page, pageSize: 20 }, signal),
  });

  const experiments = useQuery({
    queryKey: ["experiments", "for-rubric"],
    queryFn: () => listExperiments(undefined, 1, 50),
  });

  const courses = useQuery({ queryKey: ["teaching", "courses"], queryFn: () => listCourses() });

  const create = useMutation({
    mutationFn: (values: CreateForm) =>
      createRubric({
        name: values.name,
        description: values.description ?? null,
        experiment_id: values.experiment_id ?? null,
        course_id: values.course_id ?? null,
        first_version: {
          total_score: values.total_score ?? 100,
          dimensions: DEFAULT_RUBRIC_DIMENSIONS,
        },
      }),
    onSuccess: async (rubric) => {
      message.success("已创建量规草案（默认五维），进入详情裁维度后确认生效");
      setCreateOpen(false);
      form.resetFields();
      await queryClient.invalidateQueries({ queryKey: ["rubrics"] });
      navigate(`/teacher/rubrics/${rubric.id}`);
    },
    onError: (error) => message.error(`创建失败：${error.message}`),
  });

  const experimentName = (id: number | null) =>
    id == null ? null : (experiments.data?.items.find((row) => row.experiment_id === id)?.title ?? `实验 #${id}`);
  const courseName = (id: number | null) =>
    id == null ? null : (courses.data?.items.find((row) => row.id === id)?.name ?? `课程 #${id}`);

  const columns: ColumnsType<RubricRead> = [
    {
      title: "量规",
      key: "name",
      render: (_, row) => (
        <Space orientation="vertical" size={2}>
          <Typography.Text strong>{row.name}</Typography.Text>
          {row.description ? (
            <Typography.Text type="secondary" style={{ fontSize: 12 }} ellipsis>
              {row.description}
            </Typography.Text>
          ) : null}
        </Space>
      ),
    },
    {
      title: "归属",
      key: "owner",
      width: 220,
      render: (_, row) => (
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          {experimentName(row.experiment_id) ?? courseName(row.course_id) ?? "未绑定"}
        </Typography.Text>
      ),
    },
    {
      title: "状态",
      key: "status",
      width: 110,
      render: (_, row) => <StatusTag tone={RUBRIC_STATUS_TONE[row.status]}>{RUBRIC_STATUS_LABEL[row.status]}</StatusTag>,
    },
    {
      title: "操作",
      key: "action",
      width: 100,
      render: (_, row) => (
        <Button size="small" type="link" onClick={() => navigate(`/teacher/rubrics/${row.id}`)}>
          管理
        </Button>
      ),
    },
  ];

  return (
    <>
      <PageHeader
        title="评分量规"
        description="列表含已归档口径；新建按默认五维出首版草案，进详情裁维度后确认生效。"
        extra={
          <Space size={8}>
            <Select
              allowClear
              aria-label="按状态筛选"
              placeholder="全部状态"
              style={{ width: 140 }}
              value={status}
              options={[
                { value: "ACTIVE", label: RUBRIC_STATUS_LABEL.ACTIVE },
                { value: "ARCHIVED", label: RUBRIC_STATUS_LABEL.ARCHIVED },
              ]}
              onChange={(value) => {
                setStatus(value);
                setPage(1);
              }}
            />
            <Button type="primary" onClick={() => setCreateOpen(true)}>
              新建量规
            </Button>
          </Space>
        }
      />
      <Card className="eelab-panel">
        <RequestState query={list}>
          {(data) => (
            <Table
              rowKey="id"
              size="small"
              columns={columns}
              dataSource={data.items}
              onRow={(row) => ({ onDoubleClick: () => navigate(`/teacher/rubrics/${row.id}`) })}
              locale={{ emptyText: "还没有量规，点右上角新建（首版按默认五维起步）" }}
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
          title="新建量规"
          okText="创建并进入"
          cancelText="取消"
          confirmLoading={create.isPending}
          onCancel={() => setCreateOpen(false)}
          onOk={() => form.submit()}
        >
          <Form form={form} layout="vertical" onFinish={(values) => create.mutate(values)}>
            <Form.Item name="name" label="量规名称" rules={[{ required: true, message: "请填写名称" }]}>
              <Input placeholder="如：RC 电路报告量规" maxLength={128} />
            </Form.Item>
            <Form.Item name="description" label="说明" tooltip="留空则不填">
              <Input.TextArea rows={2} maxLength={500} />
            </Form.Item>
            <Form.Item
              name="experiment_id"
              label="绑定实验"
              tooltip="与课程二选一；绑定实验后 AI 预评按实验取生效版本"
            >
              <Select
                allowClear
                aria-label="绑定实验"
                placeholder="不绑定"
                loading={experiments.isPending}
                options={(experiments.data?.items ?? []).map((row) => ({
                  value: row.experiment_id,
                  label: row.title,
                }))}
              />
            </Form.Item>
            <Form.Item name="course_id" label="绑定课程" tooltip="与实验二选一">
              <Select
                allowClear
                aria-label="绑定实验"
                placeholder="不绑定"
                loading={courses.isPending}
                options={(courses.data?.items ?? []).map((row) => ({ value: row.id, label: `${row.code} · ${row.name}` }))}
              />
            </Form.Item>
            <Form.Item name="total_score" label="总分" initialValue={100} tooltip="维度满分 = 总分 × 权重占比">
              <InputNumber min={1} max={1000} style={{ width: 160 }} />
            </Form.Item>
          </Form>
        </Modal>
      </Card>
    </>
  );
}
