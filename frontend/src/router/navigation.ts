import type { Role } from "@/stores/session";

/** 登录后落点：三端各有首页，#20 会把它换成角色入口体验设计的实际首页。 */
export const ROLE_HOME: Record<Role, string> = {
  STUDENT: "/student",
  TEACHER: "/teacher",
  ADMIN: "/admin",
};

/**
 * 送回登录页的 URL：会话失效的两条出口共用它，reason 缺省时不带参数——
 * 正常登出没有失效原因，不该在登录页误显示"会话已失效"。
 */
export function loginPathFor(pathname: string, search: string, reason?: string | null): string {
  const next = encodeURIComponent(`${pathname}${search}`);
  const suffix = reason ? `&reason=${encodeURIComponent(reason)}` : "";
  return `/login?next=${next}${suffix}`;
}

export interface MenuEntry {
  key: string;
  label: string;
  /** 交付该节的 issue 编号，未交付的入口以禁用态显示，避免出现 404 菜单。 */
  ownerIssue: string;
}

/**
 * 每个角色当前只有一个可点入口（本页），其余按 B 线队列列出归属 issue：
 * 菜单项与路由子树随对应任务一起落地，不在骨架里造空页面。
 */
export const ROLE_MENU: Record<Role, MenuEntry[]> = {
  STUDENT: [
    { key: "/student", label: "实验任务与报告", ownerIssue: "#21 已交付列表与提交动线 · #22 编辑器" },
    { key: "/student/grades", label: "成绩反馈", ownerIssue: "#25 已交付成绩反馈动线" },
  ],
  TEACHER: [
    { key: "/teacher", label: "批阅工作台", ownerIssue: "#29 已交付队列与批阅详情" },
    { key: "/teacher/submissions", label: "提交管理", ownerIssue: "#28" },
    { key: "/teacher/tasks", label: "任务与模板", ownerIssue: "#26 已交付审核与下发动线" },
    { key: "/teacher/rubrics", label: "评分量规", ownerIssue: "#27 已交付版本状态机" },
    { key: "/teacher/progress", label: "异步任务进度", ownerIssue: "#32" },
    { key: "/teacher/analytics", label: "成绩与分析", ownerIssue: "#30 已交付分析动线" },
  ],
  ADMIN: [
    { key: "/admin", label: "用户与教学组织", ownerIssue: "#31" },
    { key: "/admin/progress", label: "异步任务进度", ownerIssue: "#32" },
  ],
};
