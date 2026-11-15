import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  App,
  Button,
  Form,
  Input,
  Modal,
  Select,
  Space,
  Table,
  Typography,
} from "antd";
import type { ColumnsType } from "antd/es/table";
import { apiErrorHint } from "@/api/envelope";
import {
  createClass,
  deleteClass,
  listAllClasses,
  listAllClassStudents,
  listAllCourses,
  setClassStudents,
  setClassTeachers,
  updateClass,
} from "@/api/modules/teaching";
import type {
  ClassStudentOut,
  ClassTeacherInput,
  CreateClassRequest,
  TeachingClassOut,
  UpdateClassRequest,
} from "@/api/modules/teaching";
import { listAllUsers } from "@/api/modules/users";
import type { UserOut } from "@/api/modules/users";
import RequestState from "@/components/RequestState";
import StatusTag from "@/components/StatusTag";
import { CLASS_STATUS_LABEL, formatDateTime, statusTone } from "@/features/admin";

type Dialog =
  | { kind: "create" }
  | { kind: "edit"; klass: TeachingClassOut }
  | { kind: "teachers"; klass: TeachingClassOut }
  | { kind: "students"; klass: TeachingClassOut }
  | null;

function teacherInputs(leadId?: number | null, coIds: number[] = []): ClassTeacherInput[] {
  const inputs: ClassTeacherInput[] = [];
  if (leadId) inputs.push({ teacher_id: leadId, role: "LEAD" });
  for (const id of coIds) {
    if (id !== leadId) inputs.push({ teacher_id: id, role: "CO_TEACHER" });
  }
  return inputs;
}

export default function ClassesPanel() {
  const queryClient = useQueryClient();
  const { message, modal } = App.useApp();
  const [courseId, setCourseId] = useState<number | undefined>();
  const [dialog, setDialog] = useState<Dialog>(null);

  const courses = useQuery({
    queryKey: ["teaching", "courses", "all"],
    queryFn: ({ signal }) => listAllCourses({ signal }),
  });
  const classes = useQuery({
    queryKey: ["teaching", "classes", "all", courseId ?? "ALL"],
    queryFn: ({ signal }) => listAllClasses(courseId, { signal }),
  });
  const teachers = useQuery({
    queryKey: ["users", "all", "TEACHER"],
    queryFn: ({ signal }) => listAllUsers({ role: "TEACHER" }, { signal }),
  });
  const students = useQuery({
    queryKey: ["users", "all", "STUDENT"],
    queryFn: ({ signal }) => listAllUsers({ role: "STUDENT" }, { signal }),
  });

  const invalidate = () => {
    void queryClient.invalidateQueries({ queryKey: ["teaching", "classes"] });
    void queryClient.invalidateQueries({ queryKey: ["users"] });
  };

  const remove = useMutation({
    mutationFn: (klass: TeachingClassOut) => deleteClass(klass.id),
    onSuccess: () => {
      void invalidate();
      message.success("教学班已删除");
    },
    onError: (error) => message.error(apiErrorHint(error)),
  });

  const confirmDelete = (klass: TeachingClassOut) => {
    modal.confirm({
      title: `删除「${klass.name}」？`,
      content: "仍有在册学生、关联文件或已下发实验任务时后端会拒绝删除；删除后不可恢复。",
      okText: "删除",
      okButtonProps: { danger: true },
      onOk: () => remove.mutateAsync(klass),
    });
  };

  const courseLabel = (id: number) => {
    const course = courses.data?.items.find((item) => item.id === id);
    return course ? `${course.code} · ${course.name}` : `课程 #${id}`;
  };

  const columns: ColumnsType<TeachingClassOut> = [
    { title: "教学班", dataIndex: "name", render: (value: string) => <Typography.Text strong>{value}</Typography.Text> },
    {
      title: "课程",
      dataIndex: "course_id",
      width: 220,
      render: (value: number) => courseLabel(value),
    },
    {
      title: "授课教师",
      key: "teachers",
      render: (_, klass) =>
        klass.teachers.length
          ? klass.teachers.map((item) => `${item.name}（${item.role === "LEAD" ? "主讲" : "协同"}）`).join("、")
          : "未指派",
    },
    {
      title: "状态",
      dataIndex: "status",
      width: 110,
      render: (value: string) => (
        <StatusTag tone={statusTone(value)}>{CLASS_STATUS_LABEL[value] ?? value}</StatusTag>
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
      width: 260,
      render: (_, klass) => (
        <Space size={4} wrap>
          <Button size="small" type="link" onClick={() => setDialog({ kind: "edit", klass })}>
            编辑
          </Button>
          <Button size="small" type="link" onClick={() => setDialog({ kind: "teachers", klass })}>
            教师
          </Button>
          <Button size="small" type="link" onClick={() => setDialog({ kind: "students", klass })}>
            名单
          </Button>
          <Button size="small" type="link" danger onClick={() => confirmDelete(klass)}>
            删除
          </Button>
        </Space>
      ),
    },
  ];

  const teacherRows = teachers.data?.items ?? [];
  const studentRows = students.data?.items ?? [];
  const courseRows = courses.data?.items ?? [];

  return (
    <Space orientation="vertical" size={12} style={{ width: "100%" }}>
      <Space wrap>
        <Select
          allowClear
          placeholder="全部课程"
          style={{ width: 220 }}
          value={courseId}
          options={courseRows.map((course) => ({
            value: course.id,
            label: `${course.code} · ${course.name}`,
          }))}
          onChange={(value) => setCourseId(value)}
        />
        <Button type="primary" onClick={() => setDialog({ kind: "create" })} disabled={!courseRows.length}>
          新建教学班
        </Button>
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          先在「课程」页建课；教学班必须挂在课程下。
        </Typography.Text>
      </Space>
      <RequestState query={classes}>
        {(page) => (
          <Table<TeachingClassOut>
            size="small"
            rowKey="id"
            pagination={false}
            dataSource={page.items}
            columns={columns}
            locale={{ emptyText: "该课程下还没有教学班" }}
            scroll={{ x: 980 }}
          />
        )}
      </RequestState>

      {dialog?.kind === "create" ? (
        <ClassModal
          courses={courseRows}
          teachers={teacherRows}
          onClose={() => setDialog(null)}
          onSaved={invalidate}
        />
      ) : null}
      {dialog?.kind === "edit" ? (
        <ClassModal klass={dialog.klass} onClose={() => setDialog(null)} onSaved={invalidate} />
      ) : null}
      {dialog?.kind === "teachers" ? (
        <TeachersModal
          klass={dialog.klass}
          teachers={teacherRows}
          onClose={() => setDialog(null)}
          onSaved={invalidate}
        />
      ) : null}
      {dialog?.kind === "students" ? (
        <StudentsModal
          klass={dialog.klass}
          students={studentRows}
          onClose={() => setDialog(null)}
          onSaved={invalidate}
        />
      ) : null}
    </Space>
  );
}

function ClassModal({
  klass,
  courses = [],
  teachers = [],
  onClose,
  onSaved,
}: {
  klass?: TeachingClassOut;
  courses?: { id: number; code: string; name: string }[];
  teachers?: UserOut[];
  onClose: () => void;
  onSaved: () => void;
}) {
  const { message } = App.useApp();
  const [form] = Form.useForm();
  const create = useMutation({
    mutationFn: (body: CreateClassRequest) => createClass(body),
    onSuccess: () => {
      message.success("教学班已创建");
      onSaved();
      onClose();
    },
    onError: (error) => message.error(apiErrorHint(error)),
  });
  const update = useMutation({
    mutationFn: (body: UpdateClassRequest) => updateClass(klass!.id, body),
    onSuccess: () => {
      message.success("教学班已更新");
      onSaved();
      onClose();
    },
    onError: (error) => message.error(apiErrorHint(error)),
  });
  const editing = klass != null;

  const submit = (values: Record<string, unknown>) => {
    if (editing) {
      update.mutate({
        name: String(values.name ?? ""),
        status: values.status as UpdateClassRequest["status"],
      });
      return;
    }
    create.mutate({
      course_id: values.course_id as number,
      name: String(values.name ?? "").trim(),
      teachers: teacherInputs(
        values.lead_teacher_id as number | undefined,
        (values.co_teacher_ids as number[] | undefined) ?? [],
      ),
    });
  };

  return (
    <Modal
      title={editing ? `编辑「${klass.name}」` : "新建教学班"}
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
          klass ?? { status: "ACTIVE" }
        }
        onFinish={submit}
      >
        {editing ? null : (
          <Form.Item name="course_id" label="所属课程" rules={[{ required: true }]}>
            <Select
              options={courses.map((course) => ({
                value: course.id,
                label: `${course.code} · ${course.name}`,
              }))}
            />
          </Form.Item>
        )}
        <Form.Item name="name" label="教学班名称" rules={[{ required: true, max: 128 }]}>
          <Input />
        </Form.Item>
        {editing ? (
          <Form.Item name="status" label="状态">
            <Select
              style={{ width: 140 }}
              options={[
                { value: "ACTIVE", label: "进行中" },
                { value: "ARCHIVED", label: "已归档" },
              ]}
            />
          </Form.Item>
        ) : (
          <>
            <Form.Item name="lead_teacher_id" label="主讲教师">
              <Select
                allowClear
                placeholder="暂不指派"
                options={teachers.map((teacher) => ({ value: teacher.id, label: teacher.name }))}
              />
            </Form.Item>
            <Form.Item name="co_teacher_ids" label="协同教师">
              <Select
                mode="multiple"
                allowClear
                options={teachers.map((teacher) => ({ value: teacher.id, label: teacher.name }))}
              />
            </Form.Item>
          </>
        )}
      </Form>
      {editing && klass ? (
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          当前主讲：{klass.teachers.find((item) => item.role === "LEAD")?.name ?? "未指派"}。教师调整走「教师」操作。
        </Typography.Text>
      ) : null}
    </Modal>
  );
}

function TeachersModal({
  klass,
  teachers,
  onClose,
  onSaved,
}: {
  klass: TeachingClassOut;
  teachers: UserOut[];
  onClose: () => void;
  onSaved: () => void;
}) {
  const { message } = App.useApp();
  const [form] = Form.useForm();
  const save = useMutation({
    mutationFn: (inputs: ClassTeacherInput[]) => setClassTeachers(klass.id, inputs),
    onSuccess: () => {
      message.success("授课教师已更新");
      onSaved();
      onClose();
    },
    onError: (error) => message.error(apiErrorHint(error)),
  });
  const lead = klass.teachers.find((item) => item.role === "LEAD")?.teacher_id ?? null;
  const coIds = klass.teachers
    .filter((item) => item.role !== "LEAD")
    .map((item) => item.teacher_id);
  const options = teachers.map((teacher) => ({ value: teacher.id, label: teacher.name }));

  return (
    <Modal
      title={`「${klass.name}」授课教师`}
      open
      onCancel={onClose}
      onOk={() => form.submit()}
      confirmLoading={save.isPending}
      destroyOnHidden
    >
      <Form
        form={form}
        layout="vertical"
        initialValues={{ lead_teacher_id: lead, co_teacher_ids: coIds }}
        onFinish={(values) =>
          save.mutate(
            teacherInputs(
              values.lead_teacher_id as number | undefined,
              (values.co_teacher_ids as number[] | undefined) ?? [],
            ),
          )
        }
      >
        <Form.Item name="lead_teacher_id" label="主讲教师">
          <Select allowClear placeholder="暂不指派" options={options} />
        </Form.Item>
        <Form.Item name="co_teacher_ids" label="协同教师" extra="全量替换：未选中的教师会被移出该班。">
          <Select mode="multiple" allowClear options={options} />
        </Form.Item>
      </Form>
    </Modal>
  );
}

function StudentsModal({
  klass,
  students,
  onClose,
  onSaved,
}: {
  klass: TeachingClassOut;
  students: UserOut[];
  onClose: () => void;
  onSaved: () => void;
}) {
  const roster = useQuery({
    queryKey: ["teaching", "classes", klass.id, "students"],
    queryFn: ({ signal }) => listAllClassStudents(klass.id, { signal }),
  });

  return (
    <Modal
      title={`「${klass.name}」在册名单`}
      open
      footer={null}
      onCancel={onClose}
      destroyOnHidden
    >
      <RequestState query={roster}>
        {(data) => (
          <StudentsForm
            klass={klass}
            students={students}
            initialIds={data.items.map((item: ClassStudentOut) => item.student_id)}
            onClose={onClose}
            onSaved={onSaved}
          />
        )}
      </RequestState>
    </Modal>
  );
}

function StudentsForm({
  klass,
  students,
  initialIds,
  onClose,
  onSaved,
}: {
  klass: TeachingClassOut;
  students: UserOut[];
  initialIds: number[];
  onClose: () => void;
  onSaved: () => void;
}) {
  const { message } = App.useApp();
  const [form] = Form.useForm();
  const save = useMutation({
    mutationFn: (ids: number[]) => setClassStudents(klass.id, ids),
    onSuccess: (result) => {
      message.success(
        `名单已保存：在册 ${result.active_count} 人，新增 ${result.added_count}、移出 ${result.removed_count}`,
      );
      onSaved();
      onClose();
    },
    onError: (error) => message.error(apiErrorHint(error)),
  });

  return (
    <Form
      form={form}
      layout="vertical"
      initialValues={{ student_ids: initialIds }}
      onFinish={(values) => save.mutate((values.student_ids as number[]) ?? [])}
    >
      <Form.Item
        name="student_ids"
        label="在册学生"
        extra="全量替换：取消勾选的学生会被标记为移出，历史报告不受影响。"
      >
        <Select
          mode="multiple"
          allowClear
          filterOption
          optionFilterProp="label"
          options={students.map((student) => ({
            value: student.id,
            label: `${student.name}${student.student_no ? ` · ${student.student_no}` : ""}`,
          }))}
        />
      </Form.Item>
      <Space style={{ justifyContent: "flex-end", width: "100%" }}>
        <Button onClick={onClose}>取消</Button>
        <Button type="primary" onClick={() => form.submit()} loading={save.isPending}>
          保存名单
        </Button>
      </Space>
    </Form>
  );
}
