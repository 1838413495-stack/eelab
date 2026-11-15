import { http } from "msw";
import { API_BASE_URL } from "@/api/config";
import type { components } from "@/api/types/openapi";
import { fail, ok } from "@/mocks/envelope";
import { identityFromToken } from "@/mocks/handlers/auth";
import { recordMockOperation } from "@/mocks/audit";

type UserOut = components["schemas"]["UserOut"];
type Identity = components["schemas"]["Identity"];

const STAMP = "2026-09-01T08:00:00.000Z";

/** mock 账号表：只覆盖管理端演示所需角色，口令不落库（登录校验归 mock auth）。 */
const users: UserOut[] = [
  {
    id: 1,
    name: "教务管理员（演示）",
    student_no: null,
    email: "admin@eelab.test",
    phone: null,
    role: "ADMIN",
    status: "ACTIVE",
    last_login_at: "2026-11-15T01:00:00.000Z",
    created_at: STAMP,
  },
  {
    id: 2001,
    name: "林老师（演示教师）",
    student_no: null,
    email: "lin@eelab.test",
    phone: null,
    role: "TEACHER",
    status: "ACTIVE",
    last_login_at: "2026-11-14T09:00:00.000Z",
    created_at: STAMP,
  },
  {
    id: 2002,
    name: "演示教师二",
    student_no: null,
    email: "teacher2@eelab.test",
    phone: null,
    role: "TEACHER",
    status: "ACTIVE",
    last_login_at: null,
    created_at: STAMP,
  },
  {
    id: 1001,
    name: "演示学生",
    student_no: "20260001",
    email: "student1@eelab.test",
    phone: null,
    role: "STUDENT",
    status: "ACTIVE",
    last_login_at: "2026-11-15T00:30:00.000Z",
    created_at: STAMP,
  },
  {
    id: 1002,
    name: "演示学生二",
    student_no: "20260002",
    email: "student2@eelab.test",
    phone: null,
    role: "STUDENT",
    status: "ACTIVE",
    last_login_at: null,
    created_at: STAMP,
  },
  {
    id: 1003,
    name: "演示学生三",
    student_no: "20260003",
    email: "student3@eelab.test",
    phone: null,
    role: "STUDENT",
    status: "ACTIVE",
    last_login_at: null,
    created_at: STAMP,
  },
];

let nextUserId = 3000;

export function findMockUser(userId: number): UserOut | undefined {
  return users.find((row) => row.id === userId);
}

export function allMockUsers(): UserOut[] {
  return users;
}

function adminOnly(request: Request): { error: Response } | { identity: Identity } {
  const identity = identityFromToken(request.headers.get("Authorization"));
  if (!identity) return { error: fail(401, "AUTH_UNAUTHORIZED", "缺少或无效的访问令牌") };
  if (identity.role !== "ADMIN") {
    return { error: fail(403, "AUTH_FORBIDDEN", "没有该操作的权限") };
  }
  return { identity };
}

function pageOfRows(rows: UserOut[], url: URL) {
  const page = Math.max(Number(url.searchParams.get("page") ?? 1) || 1, 1);
  const pageSize = Math.min(
    Math.max(Number(url.searchParams.get("page_size") ?? 20) || 20, 1),
    100,
  );
  return {
    items: rows.slice((page - 1) * pageSize, page * pageSize),
    total: rows.length,
    page,
    page_size: pageSize,
  };
}

function identifierTaken(field: string) {
  return fail(409, "USER_IDENTIFIER_TAKEN", `${field} 已被其他账号占用`, { field });
}

export const usersHandlers = [
  http.get(`${API_BASE_URL}/users`, ({ request }) => {
    const auth = adminOnly(request);
    if ("error" in auth) return auth.error;
    const url = new URL(request.url);
    const role = url.searchParams.get("role");
    const rows = users.filter((row) => !role || row.role === role);
    return ok(pageOfRows(rows, url));
  }),

  http.post(`${API_BASE_URL}/users`, async ({ request }) => {
    const auth = adminOnly(request);
    if ("error" in auth) return auth.error;
    const body = (await request.json().catch(() => null)) as {
      name?: string;
      role?: UserOut["role"];
      password?: string;
      student_no?: string | null;
      email?: string | null;
      phone?: string | null;
    } | null;
    const missing = ["name", "role", "password"].filter((key) => !body?.[key as keyof typeof body]);
    if (!body || !body.name || !body.role || !body.password) {
      return fail(422, "COMMON_VALIDATION_ERROR", "请求参数校验失败", {
        fields: missing.map((field) => ({
          field: `body.${field}`,
          message: "Field required",
          type: "missing",
        })),
      });
    }
    if (body.password.length < 8) {
      return fail(422, "COMMON_VALIDATION_ERROR", "请求参数校验失败", {
        fields: [{ field: "body.password", message: "至少 8 位", type: "value_error" }],
      });
    }
    const studentNo = body.student_no?.trim() || null;
    const email = body.email?.trim().toLowerCase() || null;
    if (studentNo && users.some((row) => row.student_no === studentNo)) {
      return identifierTaken("student_no");
    }
    if (email && users.some((row) => row.email === email)) return identifierTaken("email");

    const row: UserOut = {
      id: nextUserId++,
      name: body.name.trim(),
      student_no: studentNo,
      email,
      phone: body.phone?.trim() || null,
      role: body.role,
      status: "ACTIVE",
      last_login_at: null,
      created_at: new Date().toISOString(),
    };
    users.push(row);
    recordMockOperation({
      actor: auth.identity,
      action: "user.create",
      targetType: "user",
      targetId: row.id,
      detail: { role: row.role, student_no: row.student_no },
    });
    return ok(row, 201);
  }),

  http.get(`${API_BASE_URL}/users/:userId`, ({ request, params }) => {
    const identity = identityFromToken(request.headers.get("Authorization"));
    if (!identity) return fail(401, "AUTH_UNAUTHORIZED", "缺少或无效的访问令牌");
    const userId = Number(params.userId);
    if (identity.role !== "ADMIN" && identity.user_id !== userId) {
      return fail(403, "AUTH_FORBIDDEN", "没有该操作的权限");
    }
    const row = findMockUser(userId);
    return row ? ok(row) : fail(404, "COMMON_NOT_FOUND", "用户不存在");
  }),

  http.patch(`${API_BASE_URL}/users/:userId`, async ({ request, params }) => {
    const auth = adminOnly(request);
    if ("error" in auth) return auth.error;
    const row = findMockUser(Number(params.userId));
    if (!row) return fail(404, "COMMON_NOT_FOUND", "用户不存在");
    const body = (await request.json().catch(() => null)) as {
      name?: string | null;
      email?: string | null;
      phone?: string | null;
      status?: "ACTIVE" | "DISABLED";
    } | null;
    if (!body) return fail(422, "COMMON_VALIDATION_ERROR", "请求参数校验失败");

    const changed: Record<string, unknown> = {};
    if ("name" in body) {
      if (!body.name) return fail(422, "COMMON_VALIDATION_ERROR", "姓名不能为空");
      row.name = body.name.trim();
      changed.name = row.name;
    }
    if ("email" in body) {
      const email = body.email?.trim().toLowerCase() || null;
      if (email && users.some((item) => item.id !== row.id && item.email === email)) {
        return identifierTaken("email");
      }
      row.email = email;
      changed.email = email;
    }
    if ("phone" in body) {
      row.phone = body.phone?.trim() || null;
      changed.phone = row.phone;
    }
    if (body.status) {
      if (body.status === "DISABLED" && row.id === auth.identity.user_id) {
        return fail(400, "USER_CANNOT_DISABLE_SELF", "不能停用自己的账号");
      }
      row.status = body.status;
      changed.status = body.status;
    }
    if (Object.keys(changed).length) {
      recordMockOperation({
        actor: auth.identity,
        action: "user.update",
        targetType: "user",
        targetId: row.id,
        detail: changed,
      });
    }
    return ok(row);
  }),

  http.patch(`${API_BASE_URL}/users/:userId/role`, async ({ request, params }) => {
    const auth = adminOnly(request);
    if ("error" in auth) return auth.error;
    const row = findMockUser(Number(params.userId));
    if (!row) return fail(404, "COMMON_NOT_FOUND", "用户不存在");
    if (row.status === "DISABLED") {
      return fail(403, "USER_DISABLED", "停用的账号不能变更角色，请先恢复账号");
    }
    const body = (await request.json().catch(() => null)) as {
      role?: UserOut["role"];
      reason?: string | null;
    } | null;
    if (!body?.role || !["STUDENT", "TEACHER", "ADMIN"].includes(body.role)) {
      return fail(422, "COMMON_VALIDATION_ERROR", "请求参数校验失败", {
        fields: [{ field: "body.role", message: "角色不合法" }],
      });
    }
    const fromRole = row.role;
    row.role = body.role;
    const change = {
      id: Date.now(),
      user_id: row.id,
      from_role: fromRole,
      to_role: body.role,
      operator_id: auth.identity.user_id,
      reason: body.reason ?? null,
      created_at: new Date().toISOString(),
    };
    recordMockOperation({
      actor: auth.identity,
      action: "user.role_change",
      targetType: "user",
      targetId: row.id,
      detail: { from_role: fromRole, to_role: body.role, reason: body.reason ?? null },
    });
    return ok(change);
  }),
];
