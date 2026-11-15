import type { components } from "@/api/types/openapi";

type Identity = components["schemas"]["Identity"];
export type MockOperationLog = components["schemas"]["OperationLogOut"];

/**
 * mock 的审计流水：与后端同形，管理端操作记录页直接读它。
 * 只在 mock 层共享；真实后端由各业务模块在写事务里追加，这里由对应 handler 显式记录。
 */
const logs: MockOperationLog[] = [
  {
    id: 3,
    actor_user_id: 2001,
    actor_name: "林老师（演示教师）",
    actor_role: "TEACHER",
    action: "report.return",
    target_type: "report",
    target_id: 303,
    request_id: "req-mock-0003",
    detail: { reason: "数据分析缺少误差讨论" },
    created_at: "2026-11-14T09:20:00.000Z",
  },
  {
    id: 2,
    actor_user_id: 1,
    actor_name: "教务管理员（演示）",
    actor_role: "ADMIN",
    action: "class.set_students",
    target_type: "teaching_class",
    target_id: 1,
    request_id: "req-mock-0002",
    detail: { added: 3, removed: 0 },
    created_at: "2026-11-13T03:10:00.000Z",
  },
  {
    id: 1,
    actor_user_id: 1,
    actor_name: "教务管理员（演示）",
    actor_role: "ADMIN",
    action: "user.create",
    target_type: "user",
    target_id: 1001,
    request_id: "req-mock-0001",
    detail: { role: "STUDENT", student_no: "20260001" },
    created_at: "2026-11-12T02:00:00.000Z",
  },
];

let nextId = 4;

export function recordMockOperation(input: {
  actor: Identity;
  action: string;
  targetType: string;
  targetId: number | null;
  detail?: Record<string, unknown> | null;
}): void {
  const id = nextId++;
  logs.unshift({
    id,
    actor_user_id: input.actor.user_id,
    actor_name: input.actor.name,
    actor_role: input.actor.role,
    action: input.action,
    target_type: input.targetType,
    target_id: input.targetId,
    request_id: `req-mock-${String(id).padStart(4, "0")}`,
    detail: input.detail ?? null,
    created_at: new Date().toISOString(),
  });
}

export function allMockOperationLogs(): MockOperationLog[] {
  return logs;
}
