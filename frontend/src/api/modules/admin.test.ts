import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { http } from "msw";
import { setupServer } from "msw/node";
import { API_BASE_URL } from "@/api/config";
import { changeUserRole, createUser, listAllUsers, updateUser } from "@/api/modules/users";
import { listOperationLogs } from "@/api/modules/operationLogs";
import { ok } from "@/mocks/envelope";
import { useSession } from "@/stores/session";

const server = setupServer();

beforeAll(() => {
  server.listen({ onUnhandledRequest: "error" });
  useSession.getState().setSession("tok-admin", {
    user_id: 1,
    name: "演示管理员",
    role: "ADMIN",
    class_ids: [],
    course_ids: [],
  });
});
afterAll(() => {
  useSession.getState().clear();
  server.close();
});

function userRow(id: number, patch: Record<string, unknown> = {}) {
  return {
    id,
    name: `账号 ${id}`,
    student_no: null,
    email: null,
    phone: null,
    role: "STUDENT",
    status: "ACTIVE",
    last_login_at: null,
    created_at: "2026-09-01T08:00:00.000Z",
    ...patch,
  };
}

describe("管理端接口口径（#31）", () => {
  it("账号列表逐页取全，角色过滤进 query", async () => {
    const queries: string[] = [];
    server.use(
      http.get(`${API_BASE_URL}/users`, ({ request }) => {
        const url = new URL(request.url);
        queries.push(url.search);
        const page = Number(url.searchParams.get("page"));
        return ok({
          items: page === 1 ? [userRow(1001)] : [userRow(1002)],
          total: 2,
          page,
          page_size: 1,
        });
      }),
    );
    const result = await listAllUsers({ role: "STUDENT" }, { pageSize: 1 });
    expect(result.items.map((row) => row.id)).toEqual([1001, 1002]);
    expect(result.total).toBe(2);
    expect(queries[0]).toContain("role=STUDENT");
    expect(queries[1]).toContain("page=2");
  });

  it("新建账号 POST /users，口令只出现在请求体", async () => {
    let body: unknown = null;
    server.use(
      http.post(`${API_BASE_URL}/users`, async ({ request }) => {
        body = await request.json();
        return ok(userRow(1009, { name: "新学生" }), 201);
      }),
    );
    const row = await createUser({
      name: "新学生",
      role: "STUDENT",
      password: "demo-pass-123",
      student_no: "20260009",
    });
    expect(row.id).toBe(1009);
    expect(body).toMatchObject({ name: "新学生", password: "demo-pass-123" });
  });

  it("资料修改走 PATCH，角色变更单独走 /role", async () => {
    const seen: { patch: unknown; role: unknown } = { patch: null, role: null };
    server.use(
      http.patch(`${API_BASE_URL}/users/1001`, async ({ request }) => {
        seen.patch = await request.json();
        return ok(userRow(1001, { phone: "13900000000" }));
      }),
      http.patch(`${API_BASE_URL}/users/1001/role`, async ({ request }) => {
        seen.role = await request.json();
        return ok({ user_id: 1001, from_role: "STUDENT", to_role: "TEACHER" });
      }),
    );
    await updateUser(1001, { phone: "13900000000" });
    const result = await changeUserRole(1001, { role: "TEACHER", reason: "转任助教" });
    expect(seen.patch).toEqual({ phone: "13900000000" });
    expect(seen.role).toEqual({ role: "TEACHER", reason: "转任助教" });
    expect(result.to_role).toBe("TEACHER");
  });

  it("操作记录把筛选与分页一起放 query", async () => {
    let query = "";
    server.use(
      http.get(`${API_BASE_URL}/operation-logs`, ({ request }) => {
        query = new URL(request.url).search;
        return ok({ items: [], total: 0, page: 2, page_size: 10 });
      }),
    );
    const page = await listOperationLogs(
      { actor_user_id: 1, action: "user.create", target_type: "user", target_id: 1001 },
      2,
      10,
    );
    expect(query).toContain("actor_user_id=1");
    expect(query).toContain("action=user.create");
    expect(query).toContain("target_type=user");
    expect(query).toContain("target_id=1001");
    expect(query).toContain("page=2");
    expect(query).toContain("page_size=10");
    expect(page.page).toBe(2);
  });
});
