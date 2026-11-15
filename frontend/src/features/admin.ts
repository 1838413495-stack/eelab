import type { components } from "@/api/types/openapi";
import type { StatusTone } from "@/components/StatusTag";

export type UserOut = components["schemas"]["UserOut"];
export type OperationLogOut = components["schemas"]["OperationLogOut"];

export const ROLE_LABEL: Record<string, string> = {
  STUDENT: "学生",
  TEACHER: "教师",
  ADMIN: "管理员",
};

export const ROLE_OPTIONS = [
  { value: "STUDENT", label: "学生" },
  { value: "TEACHER", label: "教师" },
  { value: "ADMIN", label: "管理员" },
];

export const USER_STATUS_LABEL: Record<string, string> = {
  ACTIVE: "在用",
  DISABLED: "已停用",
};

export const COURSE_STATUS_LABEL: Record<string, string> = {
  ACTIVE: "进行中",
  ARCHIVED: "已归档",
};

export const CLASS_STATUS_LABEL = COURSE_STATUS_LABEL;

export function roleLabel(role: string): string {
  return ROLE_LABEL[role] ?? role;
}

export function statusTone(status: string): StatusTone {
  return status === "ACTIVE" ? "success" : "neutral";
}

/** 空值统一显示为“—”，避免表格里出现 null/undefined 字面量。 */
export function formatDateTime(value: string | null | undefined): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  const pad = (part: number) => String(part).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(
    date.getHours(),
  )}:${pad(date.getMinutes())}`;
}

/** 管理端名单筛选在前端做：账号表已逐页取全，输入即筛，不再为每个关键字打一次请求。 */
export function matchesKeyword(user: UserOut, keyword: string): boolean {
  const needle = keyword.trim().toLowerCase();
  if (!needle) return true;
  return [user.name, user.student_no ?? "", user.email ?? "", user.phone ?? ""].some((field) =>
    field.toLowerCase().includes(needle),
  );
}

export function filterUsers(users: UserOut[], keyword: string): UserOut[] {
  return users.filter((user) => matchesKeyword(user, keyword));
}

export const ACTION_OPTIONS = [
  "user.create",
  "user.update",
  "user.role_change",
  "course.create",
  "course.update",
  "course.delete",
  "class.create",
  "class.update",
  "class.delete",
  "class.set_teachers",
  "class.set_students",
  "report.submit",
  "report.return",
  "report.confirm",
  "report.reparse",
].map((value) => ({ value }));

export const TARGET_TYPE_OPTIONS = ["user", "course", "teaching_class", "report", "file"].map(
  (value) => ({ value }),
);

const ACTION_LABEL: Record<string, string> = {
  "user.create": "新建账号",
  "user.update": "修改账号",
  "user.role_change": "变更角色",
  "course.create": "新建课程",
  "course.update": "修改课程",
  "course.delete": "删除课程",
  "class.create": "新建教学班",
  "class.update": "修改教学班",
  "class.delete": "删除教学班",
  "class.set_teachers": "调整授课教师",
  "class.set_students": "调整班级名单",
  "report.submit": "提交报告",
  "report.return": "退回报告",
  "report.confirm": "确认报告",
  "report.reparse": "重新解析",
};

export function actionLabel(action: string): string {
  return ACTION_LABEL[action] ?? action;
}

const TARGET_LABEL: Record<string, string> = {
  user: "账号",
  course: "课程",
  teaching_class: "教学班",
  report: "报告",
  file: "文件",
};

/** 审计行只说对象类型与 ID；这里把它们拼成一句人能读的定位，不臆造对象名称。 */
export function describeTarget(row: Pick<OperationLogOut, "target_type" | "target_id">): string {
  const label = TARGET_LABEL[row.target_type] ?? row.target_type;
  return row.target_id == null ? label : `${label} #${row.target_id}`;
}
