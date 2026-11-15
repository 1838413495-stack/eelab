import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { App, Button, Form, Input, InputNumber, Modal, Select, Space, Table, Typography } from "antd";
import type { ColumnsType } from "antd/es/table";
import { apiErrorHint } from "@/api/envelope";
import {
  createCourse,
  deleteCourse,
  listAllCourses,
  updateCourse,
} from "@/api/modules/teaching";
import type { CourseOut, CreateCourseRequest, UpdateCourseRequest } from "@/api/modules/teaching";
import RequestState from "@/components/RequestState";
import StatusTag from "@/components/StatusTag";
import { COURSE_STATUS_LABEL, formatDateTime, statusTone } from "@/features/admin";

type Dialog = { kind: "create" } | { kind: "edit"; course: CourseOut } | null;

export default function CoursesPanel() {
  const queryClient = useQueryClient();
  const { message, modal } = App.useApp();
  const [dialog, setDialog] = useState<Dialog>(null);
  const courses = useQuery({
    queryKey: ["teaching", "courses", "all"],
    queryFn: ({ signal }) => listAllCourses({ signal }),
  });
  const invalidate = () => queryClient.invalidateQueries({ queryKey: ["teaching", "courses"] });

  const remove = useMutation({
    mutationFn: (course: CourseOut) => deleteCourse(course.id),
    onSuccess: () => {
      void invalidate();
      message.success("课程已删除");
    },
    onError: (error) => message.error(apiErrorHint(error)),
  });

  const confirmDelete = (course: CourseOut) => {
    modal.confirm({
      title: `删除「${course.code} ${course.name}」？`,
      content: "课程下仍有教学班或实验任务时后端会拒绝删除；删除后不可恢复。",
      okText: "删除",
      okButtonProps: { danger: true },
      onOk: () => remove.mutateAsync(course),
    });
  };

  const columns: ColumnsType<CourseOut> = [
    {
      title: "课程",
      key: "course",
      render: (_, course) => (
        <Space orientation="vertical" size={2}>
          <Typography.Text strong>
            {course.code} · {course.name}
          </Typography.Text>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            {course.description || "未填课程说明"}
          </Typography.Text>
        </Space>
      ),
    },
    {
      title: "院系",
      dataIndex: "department",
      width: 140,
      render: (value: string | null) => value ?? "—",
    },
    {
      title: "学期",
      key: "term",
      width: 150,
      render: (_, course) => `${course.academic_year} · 第 ${course.semester} 学期`,
    },
    {
      title: "状态",
      dataIndex: "status",
      width: 110,
      render: (value: string) => (
        <StatusTag tone={statusTone(value)}>{COURSE_STATUS_LABEL[value] ?? value}</StatusTag>
      ),
    },
    {
      title: "更新时间",
      dataIndex: "updated_at",
      width: 150,
      render: (value: string) => formatDateTime(value),
    },
    {
      title: "操作",
      key: "actions",
      width: 160,
      render: (_, course) => (
        <Space size={4}>
          <Button size="small" type="link" onClick={() => setDialog({ kind: "edit", course })}>
            编辑
          </Button>
          <Button size="small" type="link" danger onClick={() => confirmDelete(course)}>
            删除
          </Button>
        </Space>
      ),
    },
  ];

  return (
    <Space orientation="vertical" size={12} style={{ width: "100%" }}>
      <Space>
        <Button type="primary" onClick={() => setDialog({ kind: "create" })}>
          新建课程
        </Button>
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          课程编号创建后不可改；学期与学年决定任务归属。
        </Typography.Text>
      </Space>
      <RequestState query={courses}>
        {(page) => (
          <Table<CourseOut>
            size="small"
            rowKey="id"
            pagination={false}
            dataSource={page.items}
            columns={columns}
            locale={{ emptyText: "还没有课程" }}
            scroll={{ x: 860 }}
          />
        )}
      </RequestState>
      {dialog?.kind === "create" ? (
        <CourseModal onClose={() => setDialog(null)} onSaved={invalidate} />
      ) : null}
      {dialog?.kind === "edit" ? (
        <CourseModal course={dialog.course} onClose={() => setDialog(null)} onSaved={invalidate} />
      ) : null}
    </Space>
  );
}

function CourseModal({
  course,
  onClose,
  onSaved,
}: {
  course?: CourseOut;
  onClose: () => void;
  onSaved: () => void;
}) {
  const { message } = App.useApp();
  const [form] = Form.useForm();
  const create = useMutation({
    mutationFn: (body: CreateCourseRequest) => createCourse(body),
    onSuccess: () => {
      message.success("课程已创建");
      onSaved();
      onClose();
    },
    onError: (error) => message.error(apiErrorHint(error)),
  });
  const update = useMutation({
    mutationFn: (body: UpdateCourseRequest) => updateCourse(course!.id, body),
    onSuccess: () => {
      message.success("课程已更新");
      onSaved();
      onClose();
    },
    onError: (error) => message.error(apiErrorHint(error)),
  });
  const editing = course != null;

  const submit = (values: Record<string, unknown>) => {
    if (editing) {
      update.mutate({
        name: String(values.name ?? ""),
        description: (values.description as string | undefined) || null,
        department: (values.department as string | undefined) || null,
        academic_year: values.academic_year as string,
        semester: values.semester as number,
        status: values.status as UpdateCourseRequest["status"],
      });
      return;
    }
    create.mutate({
      code: String(values.code ?? "").trim(),
      name: String(values.name ?? "").trim(),
      description: (values.description as string | undefined) || null,
      department: (values.department as string | undefined) || null,
      academic_year: values.academic_year as string,
      semester: values.semester as number,
    });
  };

  return (
    <Modal
      title={editing ? `编辑「${course.code}」` : "新建课程"}
      open
      onCancel={onClose}
      onOk={() => form.submit()}
      confirmLoading={create.isPending || update.isPending}
      destroyOnHidden
    >
      <Form
        form={form}
        layout="vertical"
        initialValues={
          course ?? { semester: 1, academic_year: "2026-2027", status: "ACTIVE" }
        }
        onFinish={submit}
      >
        <Form.Item
          name="code"
          label="课程编号"
          rules={[{ required: true, max: 32 }]}
          extra={editing ? "编号创建后不可修改。" : undefined}
        >
          <Input disabled={editing} />
        </Form.Item>
        <Form.Item name="name" label="课程名称" rules={[{ required: true, max: 128 }]}>
          <Input />
        </Form.Item>
        <Form.Item name="department" label="院系">
          <Input maxLength={128} />
        </Form.Item>
        <Form.Item name="description" label="课程说明">
          <Input.TextArea rows={3} maxLength={1000} />
        </Form.Item>
        <Space size={12}>
          <Form.Item
            name="academic_year"
            label="学年"
            rules={[
              { required: true },
              { pattern: /^\d{4}(-\d{4})?$/, message: "如 2026-2027" },
            ]}
          >
            <Input placeholder="2026-2027" />
          </Form.Item>
          <Form.Item name="semester" label="学期" rules={[{ required: true }]}>
            <InputNumber min={1} max={3} />
          </Form.Item>
          {editing ? (
            <Form.Item name="status" label="状态">
              <Select
                style={{ width: 120 }}
                options={[
                  { value: "ACTIVE", label: "进行中" },
                  { value: "ARCHIVED", label: "已归档" },
                ]}
              />
            </Form.Item>
          ) : null}
        </Space>
      </Form>
    </Modal>
  );
}
