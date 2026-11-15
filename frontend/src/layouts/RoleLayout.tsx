import { useLocation, useNavigate } from "react-router-dom";
import { App, Button, Layout, Menu, Tag, Typography } from "antd";
import { useMutation } from "@tanstack/react-query";
import { logout } from "@/api/modules/auth";
import ServiceStrip from "@/components/ServiceStrip";
import { roleMeta, tokens } from "@/design/tokens";
import { ROLE_HOME, ROLE_MENU } from "@/router/navigation";
import { useSession } from "@/stores/session";
import type { Role } from "@/stores/session";

const ROLE_LABEL: Record<Role, string> = { STUDENT: "学生端", TEACHER: "教师端", ADMIN: "管理员端" };
const ROLE_KEY: Record<Role, keyof typeof roleMeta> = {
  STUDENT: "student",
  TEACHER: "teacher",
  ADMIN: "admin",
};

/** #19 落地每端首页，#32 落地教师/管理员进度页；其余入口按 issue 归属禁用，避免点开空白页。 */
const IMPLEMENTED_PATHS = new Set<string>([
  ROLE_HOME.STUDENT,
  ROLE_HOME.TEACHER,
  ROLE_HOME.ADMIN,
  "/admin/progress",
  "/teacher/progress",
  "/teacher/submissions",
  "/teacher/tasks",
  "/teacher/rubrics",
]);

/** 子路由（如 /student/reports/12）要仍高亮所属入口，否则进详情页后侧栏全不亮。 */
function activeMenuKey(role: Role, pathname: string): string {
  const matched = ROLE_MENU[role]
    .map((entry) => entry.key)
    .filter((key) => pathname === key || pathname.startsWith(`${key}/`))
    .sort((a, b) => b.length - a.length);
  return matched[0] ?? pathname;
}

export default function RoleLayout({ role, children }: { role: Role; children: React.ReactNode }) {
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const identity = useSession((state) => state.identity);
  const clear = useSession((state) => state.clear);
  const { message } = App.useApp();

  const signOut = useMutation({
    mutationFn: logout,
    // 服务端注销失败不拦人：令牌本来就可能已经过期，本地会话必须清干净。
    // 跳转交给 RequireRole——会话一变它自然把人送出受保护路由，跳转只有一处。
    onSettled: () => clear(),
    onError: (error) => message.warning(`注销请求未成功，已在本机退出：${error.message}`),
  });

  const roleColor = roleMeta[ROLE_KEY[role]];

  return (
    <Layout style={{ minHeight: "100vh" }}>
      <Layout.Header
        style={{
          display: "flex",
          alignItems: "center",
          gap: 12,
          borderBottom: `1px solid ${tokens.color.neutral.borderSubtle}`,
        }}
      >
        <Typography.Text strong style={{ color: tokens.color.neutral.textPrimary, fontSize: 16 }}>
          eelab · {ROLE_LABEL[role]}
        </Typography.Text>
        <div style={{ flex: 1 }} />
        {identity ? (
          <Typography.Text style={{ color: tokens.color.neutral.textSecondary }}>
            {identity.name}
            <Tag
              style={{
                marginInlineStart: 8,
                color: roleColor.fg,
                background: roleColor.bg,
                borderColor: roleColor.border,
              }}
            >
              {roleColor.label}
            </Tag>
          </Typography.Text>
        ) : null}
        <Button size="small" onClick={() => signOut.mutate()} loading={signOut.isPending}>
          退出
        </Button>
      </Layout.Header>
      <Layout hasSider>
        <Layout.Sider width={232} theme="light">
          <Menu
            mode="inline"
            selectedKeys={[activeMenuKey(role, pathname)]}
            style={{ height: "100%", borderInlineEnd: "none" }}
            items={ROLE_MENU[role].map((entry) => ({
              key: entry.key,
              label: (
                <span>
                  {entry.label}
                  {IMPLEMENTED_PATHS.has(entry.key) ? null : (
                    <Typography.Text type="secondary" style={{ marginInlineStart: 8, fontSize: 12 }}>
                      {entry.ownerIssue}
                    </Typography.Text>
                  )}
                </span>
              ),
              disabled: !IMPLEMENTED_PATHS.has(entry.key),
            }))}
            onClick={({ key }) => navigate(key)}
          />
        </Layout.Sider>
        <Layout.Content style={{ padding: 24 }}>
          {children}
          <ServiceStrip />
        </Layout.Content>
      </Layout>
    </Layout>
  );
}
