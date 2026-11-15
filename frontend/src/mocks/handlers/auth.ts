import { http } from "msw";
import { API_BASE_URL } from "@/api/config";
import type { components } from "@/api/types/openapi";
import { fail, noContent, ok } from "@/mocks/envelope";

type Identity = components["schemas"]["Identity"];

/**
 * 演示账号表：mock 层不校验口令，只按登录名决定身份与可见范围。
 * 真实口令校验归 #6，登录体验归 #20/#44，本表仅用于无后端时跑通请求层与三端切换。
 */
const ACCOUNTS: Record<string, Identity> = {
  "2024001": {
    user_id: 1001,
    name: "张三（演示学生）",
    role: "STUDENT",
    class_ids: [3],
    course_ids: [7],
  },
  lin: {
    user_id: 2001,
    name: "林老师（演示教师）",
    role: "TEACHER",
    class_ids: [3, 4],
    course_ids: [7],
  },
  admin: {
    user_id: 1,
    name: "教务管理员（演示）",
    role: "ADMIN",
    class_ids: [],
    course_ids: [],
  },
};

function tokenFor(user: Identity): string {
  return `mock.${user.role}.${user.user_id}`;
}

export function identityFromToken(authorization: string | null): Identity | null {
  const match = /^Bearer mock\.([A-Z]+)\.(\d+)$/.exec(authorization ?? "");
  if (!match) return null;
  return (
    Object.values(ACCOUNTS).find(
      (user) => user.role === match[1] && user.user_id === Number(match[2]),
    ) ?? null
  );
}

export const authHandlers = [
  http.post(`${API_BASE_URL}/auth/login`, async ({ request }) => {
    const body = (await request.json().catch(() => null)) as {
      login?: string;
      password?: string;
    } | null;
    if (!body?.password) {
      return fail(422, "COMMON_VALIDATION_ERROR", "请求参数校验失败", {
        fields: [{ field: "body.password", message: "Field required", type: "missing" }],
      });
    }
    const user = body.login ? ACCOUNTS[body.login] : undefined;
    if (!user) return fail(401, "AUTH_INVALID_CREDENTIALS", "账号或口令不正确");
    return ok({
      token: tokenFor(user),
      token_type: "Bearer" as const,
      expires_at: new Date(Date.now() + 12 * 3600_000).toISOString(),
      user,
    });
  }),

  http.get(`${API_BASE_URL}/auth/me`, ({ request }) => {
    const user = identityFromToken(request.headers.get("Authorization"));
    if (!user) return fail(401, "AUTH_UNAUTHORIZED", "缺少或无效的访问令牌");
    return ok(user);
  }),

  http.post(`${API_BASE_URL}/auth/logout`, () => noContent()),
];
