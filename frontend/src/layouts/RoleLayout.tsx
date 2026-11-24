import { useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { App, Button, Drawer, Layout, Menu, Tag, Typography } from "antd";
import { MenuOutlined } from "@ant-design/icons";
import { useMutation } from "@tanstack/react-query";
import { logout } from "@/api/modules/auth";
import ServiceStrip from "@/components/ServiceStrip";
import { roleMeta } from "@/design/tokens";
import { ROLE_HOME, ROLE_MENU } from "@/router/navigation";
import { useSession } from "@/stores/session";
import type { Role } from "@/stores/session";
import "./rolelayout.css";

const ROLE_LABEL: Record<Role, string> = { STUDENT: "学生端", TEACHER: "教师端", ADMIN: "管理员端" };
const ROLE_KEY: Record<Role, keyof typeof roleMeta> = {
  STUDENT: "student",
  TEACHER: "teacher",
  ADMIN: "admin",
};

/**
 * 已交付入口可点；其余按 issue 归属禁用，避免点开空白页。
 * 「异步任务进度」是调试台（要求手输任务 ID），只在 DEV 放开入口（#32 正式监控页交付前不进生产菜单）。
 */
const IMPLEMENTED_PATHS = new Set<string>(
  import.meta.env.DEV
    ? [
        ROLE_HOME.STUDENT,
        ROLE_HOME.TEACHER,
        ROLE_HOME.ADMIN,
        "/student/grades",
        "/admin/progress",
        "/teacher/progress",
        "/teacher/submissions",
        "/teacher/tasks",
        "/teacher/rubrics",
        "/teacher/analytics",
      ]
    : [
        ROLE_HOME.STUDENT,
        ROLE_HOME.TEACHER,
        ROLE_HOME.ADMIN,
        "/student/grades",
        "/teacher/submissions",
        "/teacher/tasks",
        "/teacher/rubrics",
        "/teacher/analytics",
      ],
);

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
  const [navOpen, setNavOpen] = useState(false);
  const [navPath, setNavPath] = useState(pathname);

  // 抽屉里点完导航就该收起：目标变了就在渲染期对齐状态，不绕 effect。
  if (navPath !== pathname) {
    setNavPath(pathname);
    setNavOpen(false);
  }

  const signOut = useMutation({
    mutationFn: logout,
    // 服务端注销失败不拦人：令牌本来就可能已经过期，本地会话必须清干净。
    // 跳转交给 RequireRole——会话一变它自然把人送出受保护路由，跳转只有一处。
    onSettled: () => clear(),
    onError: (error) => message.warning(`注销请求未成功，已在本机退出：${error.message}`),
  });

  const roleColor = roleMeta[ROLE_KEY[role]];

  const menuItems = ROLE_MENU[role].map((entry) => ({
    key: entry.key,
    label: (
      <span>
        {entry.label}
        {IMPLEMENTED_PATHS.has(entry.key) ? null : (
          <Typography.Text className="eelab-shell-menu-note">{entry.ownerIssue}</Typography.Text>
        )}
      </span>
    ),
    disabled: !IMPLEMENTED_PATHS.has(entry.key),
  }));

  return (
    <Layout style={{ minHeight: "100vh" }}>
      <a className="eelab-skip-link" href="#eelab-main">
        跳到主内容
      </a>
      <Layout.Header className="eelab-shell-header">
        <Button
          className="eelab-shell-menu-btn"
          type="text"
          aria-label="打开导航菜单"
          icon={<MenuOutlined />}
          onClick={() => setNavOpen(true)}
        />
        <div className="eelab-shell-brand">
          <img src="/brand/logo-mark-96.png" alt="" width={28} height={28} />
          <span className="eelab-shell-wordmark">EELab</span>
          <Typography.Text className="eelab-shell-scope">{ROLE_LABEL[role]}</Typography.Text>
        </div>
        <div style={{ flex: 1 }} />
        {identity ? (
          <div className="eelab-shell-user">
            <span className="eelab-shell-user-name">{identity.name}</span>
            <Tag
              className="eelab-shell-role-tag"
              style={{ color: roleColor.fg, background: roleColor.bg, borderColor: roleColor.border }}
            >
              {roleColor.label}
            </Tag>
          </div>
        ) : null}
        <Button type="text" size="small" onClick={() => signOut.mutate()} loading={signOut.isPending}>
          退出
        </Button>
      </Layout.Header>
      <Layout hasSider>
        <Layout.Sider className="eelab-shell-sider" width={232} theme="light" aria-label="主导航">
          <Menu
            mode="inline"
            selectedKeys={[activeMenuKey(role, pathname)]}
            items={menuItems}
            onClick={({ key }) => navigate(key)}
          />
        </Layout.Sider>
        {/* 内容区是浅底，页面卡片用白底浮在上面；宽度仍由 eelab-container 统一收口。 */}
        <Layout.Content className="eelab-shell-content" id="eelab-main">
          <div className="eelab-container">
            {/* 外壳给整个角色工作台一个 h1（design §9 每页一个 h1）；页面自己的可见标题由 PageHeader 承担（h2）。 */}
            <h1 className="eelab-sr-only">{ROLE_LABEL[role]}</h1>
            {children}
            <ServiceStrip />
          </div>
        </Layout.Content>
      </Layout>
      <Drawer
        rootClassName="eelab-shell-drawer"
        title={ROLE_LABEL[role]}
        placement="left"
        size={232}
        open={navOpen}
        destroyOnHidden
        onClose={() => setNavOpen(false)}
      >
        <Menu
          className="eelab-shell-drawer-menu"
          mode="inline"
          selectedKeys={[activeMenuKey(role, pathname)]}
          items={menuItems}
          onClick={({ key }) => navigate(key)}
        />
      </Drawer>
    </Layout>
  );
}
