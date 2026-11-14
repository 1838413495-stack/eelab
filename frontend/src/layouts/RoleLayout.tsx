import { useLocation, useNavigate } from "react-router-dom";
import { App, Button, Layout, Menu, Tag, Typography } from "antd";
import { useMutation } from "@tanstack/react-query";
import { logout } from "@/api/modules/auth";
import ServiceStrip from "@/components/ServiceStrip";
import { ROLE_HOME, ROLE_MENU } from "@/router/navigation";
import { useSession } from "@/stores/session";
import type { Role } from "@/stores/session";

const ROLE_LABEL: Record<Role, string> = { STUDENT: "学生端", TEACHER: "教师端", ADMIN: "管理员端" };

/** #19 落地每端首页，#32 落地管理员端进度页；其余入口按 issue 归属禁用，避免点开空白页。 */
const IMPLEMENTED_PATHS = new Set<string>([
  ROLE_HOME.STUDENT,
  ROLE_HOME.TEACHER,
  ROLE_HOME.ADMIN,
  "/admin/progress",
]);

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

  return (
    <Layout style={{ minHeight: "100vh" }}>
      <Layout.Header style={{ display: "flex", alignItems: "center", gap: 12 }}>
        <Typography.Text strong style={{ color: "#fff", fontSize: 16 }}>
          eelab · {ROLE_LABEL[role]}
        </Typography.Text>
        <div style={{ flex: 1 }} />
        {identity ? (
          <Typography.Text style={{ color: "rgba(255,255,255,0.85)" }}>
            {identity.name}
            <Tag style={{ marginInlineStart: 8 }} variant="filled">
              {identity.role}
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
            selectedKeys={[pathname]}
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
