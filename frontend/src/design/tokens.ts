import tokensJson from "./tokens.json";

/**
 * 设计 token 的唯一来源。色值、字号、间距、圆角与布局尺寸均在此维护，
 * `tokens.css` 与 Ant Design 主题都从该文件派生。
 */
export const tokens = tokensJson;

export type DesignTokens = typeof tokens;

export const roleMeta = {
  student: {
    label: "学生",
    description: "任务查看、报告编写与提交、成绩反馈",
    ...tokens.color.role.student,
  },
  teacher: {
    label: "教师",
    description: "任务与量规配置、批阅、复核与成绩发布",
    ...tokens.color.role.teacher,
  },
  admin: {
    label: "管理员",
    description: "账号、角色与教学组织管理",
    ...tokens.color.role.admin,
  },
} as const;

export type RoleKey = keyof typeof roleMeta;

export const statusMeta = {
  neutral: { label: "草稿", ...tokens.color.status.neutral },
  processing: { label: "进行中", ...tokens.color.status.processing },
  success: { label: "已完成", ...tokens.color.status.success },
  warning: { label: "需关注", ...tokens.color.status.warning },
  error: { label: "失败", ...tokens.color.status.error },
} as const;

export type StatusKey = keyof typeof statusMeta;
