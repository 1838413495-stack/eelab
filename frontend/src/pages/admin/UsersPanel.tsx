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
  Tag,
  Typography,
} from "antd";
import type { ColumnsType } from "antd/es/table";
import { apiErrorHint } from "@/api/envelope";
import {
  changeUserRole,
  createUser,
  listAllUsers,
  updateUser,
} from "@/api/modules/users";
import type { ChangeRoleRequest, CreateUserRequest, UserOut } from "@/api/modules/users";
import RequestState from "@/components/RequestState";
import StatusTag from "@/components/StatusTag";
import { roleMeta } from "@/design/tokens";
import type { RoleKey } from "@/design/tokens";
import {
  filterUsers,
  formatDateTime,
  ROLE_OPTIONS,
  roleLabel,
  statusTone,
  USER_STATUS_LABEL,
} from "@/features/admin";

type Dialog =
  | { kind: "create" }
  | { kind: "edit"; user: UserOut }
  | { kind: "role"; user: UserOut }
  | null;

export default function UsersPanel() {
  const queryClient = useQueryClient();
  const { message, modal } = App.useApp();
  const [role, setRole] = useState<string | undefined>();
  const [keyword, setKeyword] = useState("");
  const [dialog, setDialog] = useState<Dialog>(null);

  const users = useQuery({
    queryKey: ["users", "all", role ?? "ALL"],
    queryFn: ({ signal }) => listAllUsers({ role }, { signal }),
  });

  const invalidate = () => queryClient.invalidateQueries({ queryKey: ["users"] });

  const setStatus = useMutation({
    mutationFn: (input: { user: UserOut; status: "ACTIVE" | "DISABLED" }) =>
      updateUser(input.user.id, { status: input.status }),
    onSuccess: (row) => {
      void invalidate();
      message.success(row.status === "ACTIVE" ? "账号已启用" : "账号已停用");
    },
    onError: (error) => message.error(apiErrorHint(error)),
  });

  const confirmToggle = (user: UserOut) => {
    const next = user.status === "ACTIVE" ? "DISABLED" : "ACTIVE";
    modal.confirm({
      title: next === "DISABLED" ? `停用「${user.name}」？` : `启用「${user.name}」？`,
      content:
        next === "DISABLED"
          ? "停用后该账号的现有会话在下一个请求即刻失效，已提交的报告与审计记录不受影响。"
          : "启用后账号可重新登录；角色不会被重置。",
      okText: next === "DISABLED" ? "停用" : "启用",
      okButtonProps: next === "DISABLED" ? { danger: true } : undefined,
      onOk: () => setStatus.mutateAsync({ user, status: next }),
    });
  };

  const columns: ColumnsType<UserOut> = [
    {
      title: "姓名",
      key: "name",
      render: (_, user) => (
        <Space orientation="vertical" size={2}>
          <Typography.Text strong>{user.name}</Typography.Text>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            {[user.email, user.phone].filter(Boolean).join(" · ") || "未填联系方式"}
          </Typography.Text>
        </Space>
      ),
    },
    { title: "学号", dataIndex: "student_no", width: 130, render: (value) => value ?? "—" },
    {
      title: "角色",
      dataIndex: "role",
      width: 110,
      render: (value: string) => {
        const meta = roleMeta[value.toLowerCase() as RoleKey];
        if (!meta) return roleLabel(value);
        return (
          <Tag
            style={{ color: meta.fg, background: meta.bg, borderColor: meta.border, marginInlineEnd: 0 }}
          >
            {meta.label}
          </Tag>
        );
      },
    },
    {
      title: "状态",
      dataIndex: "status",
      width: 110,
      render: (value: string) => (
        <StatusTag tone={statusTone(value)}>
          {USER_STATUS_LABEL[value] ?? value}
        </StatusTag>
      ),
    },
    {
      title: "最近登录",
      dataIndex: "last_login_at",
      width: 150,
      render: (value: string | null) => formatDateTime(value),
    },
    {
      title: "操作",
      key: "actions",
      width: 260,
      render: (_, user) => (
        <Space size={4} wrap>
          <Button size="small" type="link" onClick={() => setDialog({ kind: "edit", user })}>
            编辑
          </Button>
          <Button size="small" type="link" onClick={() => setDialog({ kind: "role", user })}>
            变更角色
          </Button>
          <Button
            size="small"
            type="link"
            danger={user.status === "ACTIVE"}
            loading={setStatus.isPending && setStatus.variables?.user.id === user.id}
            onClick={() => confirmToggle(user)}
          >
            {user.status === "ACTIVE" ? "停用" : "启用"}
          </Button>
        </Space>
      ),
    },
  ];

  return (
    <Space orientation="vertical" size={12} style={{ width: "100%" }}>
      <Space wrap>
        <Select
          allowClear
          aria-label="按角色筛选"
          placeholder="全部角色"
          style={{ width: 140 }}
          value={role}
          options={ROLE_OPTIONS}
          onChange={(value) => setRole(value)}
        />
        <Input.Search
          allowClear
          placeholder="按姓名 / 学号 / 邮箱 / 电话筛选"
          style={{ width: 300 }}
          value={keyword}
          onChange={(event) => setKeyword(event.target.value)}
        />
        <Button type="primary" onClick={() => setDialog({ kind: "create" })}>
          新建账号
        </Button>
        {users.data ? (
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            {/* 搜索是纯前端过滤，只在已取回的账号里匹配：口径要写清，别让用户拿命中数对服务端总数。 */}
            {keyword
              ? `已取回的 ${users.data.items.length} 个中匹配 ${
                  filterUsers(users.data.items, keyword).length
                } 个`
              : `共 ${users.data.total} 个账号`}
            {users.data.truncated ? `（服务端共 ${users.data.total} 个，本次只取到 ${users.data.items.length} 个）` : ""}
          </Typography.Text>
        ) : null}
      </Space>

      <RequestState query={users}>
        {(page) => (
          <Table<UserOut>
            size="small"
            rowKey="id"
            pagination={false}
            dataSource={filterUsers(page.items, keyword)}
            columns={columns}
            locale={{ emptyText: keyword ? "没有匹配的账号" : "还没有账号" }}
            scroll={{ x: 900 }}
          />
        )}
      </RequestState>

      {dialog?.kind === "create" ? (
        <CreateUserModal onClose={() => setDialog(null)} onSaved={invalidate} />
      ) : null}
      {dialog?.kind === "edit" ? (
        <EditUserModal user={dialog.user} onClose={() => setDialog(null)} onSaved={invalidate} />
      ) : null}
      {dialog?.kind === "role" ? (
        <ChangeRoleModal user={dialog.user} onClose={() => setDialog(null)} onSaved={invalidate} />
      ) : null}
    </Space>
  );
}

function CreateUserModal({ onClose, onSaved }: { onClose: () => void; onSaved: () => void }) {
  const { message } = App.useApp();
  const [form] = Form.useForm<CreateUserRequest>();
  const create = useMutation({
    mutationFn: (body: CreateUserRequest) => createUser(body),
    onSuccess: (row) => {
      message.success(`已创建「${row.name}」`);
      onSaved();
      onClose();
    },
    onError: (error) => message.error(apiErrorHint(error)),
  });

  return (
    <Modal
      title="新建账号"
      open
      onCancel={onClose}
      onOk={() => form.submit()}
      confirmLoading={create.isPending}
      destroyOnHidden
    >
      <Form<CreateUserRequest>
        form={form}
        layout="vertical"
        initialValues={{ role: "STUDENT" }}
        onFinish={(values) => create.mutate(values)}
      >
        <Form.Item name="name" label="姓名" rules={[{ required: true, max: 64 }]}>
          <Input placeholder="真实姓名" />
        </Form.Item>
        <Form.Item name="role" label="角色" rules={[{ required: true }]}>
          <Select options={ROLE_OPTIONS} />
        </Form.Item>
        <Form.Item
          name="password"
          label="初始口令"
          rules={[{ required: true, min: 8, max: 256 }]}
          extra="只写入后端散列，创建后界面不再回显。请通过安全渠道转交本人。"
        >
          <Input.Password autoComplete="new-password" />
        </Form.Item>
        <Form.Item name="student_no" label="学号" extra="学生账号用学号登录；教师与管理员留空。">
          <Input maxLength={32} />
        </Form.Item>
        <Form.Item name="email" label="邮箱">
          <Input type="email" maxLength={255} />
        </Form.Item>
        <Form.Item name="phone" label="电话">
          <Input maxLength={32} />
        </Form.Item>
      </Form>
    </Modal>
  );
}

function EditUserModal({
  user,
  onClose,
  onSaved,
}: {
  user: UserOut;
  onClose: () => void;
  onSaved: () => void;
}) {
  const { message } = App.useApp();
  const [form] = Form.useForm();
  const update = useMutation({
    mutationFn: (values: { name?: string | null; email?: string | null; phone?: string | null }) =>
      updateUser(user.id, values),
    onSuccess: () => {
      message.success("账号资料已更新");
      onSaved();
      onClose();
    },
    onError: (error) => message.error(apiErrorHint(error)),
  });

  return (
    <Modal
      title={`编辑「${user.name}」`}
      open
      onCancel={onClose}
      onOk={() => form.submit()}
      confirmLoading={update.isPending}
      destroyOnHidden
    >
      <Form
        form={form}
        layout="vertical"
        initialValues={{ name: user.name, email: user.email, phone: user.phone }}
        onFinish={(values) => update.mutate(values)}
      >
        <Form.Item name="name" label="姓名" rules={[{ required: true, max: 64 }]}>
          <Input />
        </Form.Item>
        <Form.Item name="email" label="邮箱">
          <Input type="email" maxLength={255} />
        </Form.Item>
        <Form.Item name="phone" label="电话">
          <Input maxLength={32} />
        </Form.Item>
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          学号、角色与状态不在此处修改；角色走「变更角色」，启停走列表操作。
        </Typography.Text>
      </Form>
    </Modal>
  );
}

function ChangeRoleModal({
  user,
  onClose,
  onSaved,
}: {
  user: UserOut;
  onClose: () => void;
  onSaved: () => void;
}) {
  const { message } = App.useApp();
  const [form] = Form.useForm();
  const change = useMutation({
    mutationFn: (values: { role: ChangeRoleRequest["role"]; reason?: string }) =>
      changeUserRole(user.id, { role: values.role, reason: values.reason ?? null }),
    onSuccess: (result) => {
      message.success(
        `角色已从 ${roleLabel(result.from_role ?? "")} 改为 ${roleLabel(result.to_role)}，立即生效`,
      );
      onSaved();
      onClose();
    },
    onError: (error) => message.error(apiErrorHint(error)),
  });

  return (
    <Modal
      title={`变更「${user.name}」的角色`}
      open
      onCancel={onClose}
      onOk={() => form.submit()}
      confirmLoading={change.isPending}
      destroyOnHidden
    >
      <Form
        form={form}
        layout="vertical"
        initialValues={{ role: user.role }}
        onFinish={(values) => change.mutate(values)}
      >
        <Form.Item name="role" label="新角色" rules={[{ required: true }]}>
          <Select options={ROLE_OPTIONS} />
        </Form.Item>
        <Form.Item name="reason" label="变更原因" rules={[{ max: 255 }]}>
          <Input.TextArea rows={3} placeholder="写清依据，会进入操作记录" />
        </Form.Item>
        <Typography.Text type="warning" style={{ fontSize: 12 }}>
          角色改完对现有会话立即生效：对方下一次请求就按新角色判权，不需要重新登录。
        </Typography.Text>
      </Form>
    </Modal>
  );
}
