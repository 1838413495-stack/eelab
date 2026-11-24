import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { setupServer } from "msw/node";
import { ApiError } from "@/api/envelope";
import { API_BASE_URL } from "@/api/config";
import { listClasses, listClassStudents, listCourses } from "@/api/modules/teaching";
import { teachingHandlers } from "@/mocks/handlers/teaching";
import { useSession } from "@/stores/session";
import type { Identity } from "@/stores/session";

/**
 * 教学组织读侧的可见范围契约，打在 mock 端点上——断言的是 `teaching/service.py` 的收口本身：
 * 非管理员只拿自己任课/在册的课程与教学班，越界 course_id 与班级详情/名单一律 403。
 * mock 若放宽这条，dev 与单测就会看到比生产更宽的数据，接真实后端时同一批断言应原样成立。
 */

const STUDENT: Identity = {
  user_id: 1001,
  name: "张三（演示学生）",
  role: "STUDENT",
  class_ids: [3],
  course_ids: [7],
};

const TEACHER: Identity = {
  user_id: 2001,
  name: "林老师（演示教师）",
  role: "TEACHER",
  class_ids: [3, 4],
  course_ids: [7],
};

const ADMIN: Identity = {
  user_id: 1,
  name: "教务管理员（演示）",
  role: "ADMIN",
  class_ids: [],
  course_ids: [],
};

const server = setupServer(...teachingHandlers);

beforeAll(() => server.listen({ onUnhandledRequest: "error" }));
afterAll(() => {
  useSession.getState().clear();
  server.close();
});

function as(identity: Identity): void {
  useSession.getState().setSession(`mock.${identity.role}.${identity.user_id}`, identity);
}

async function rejection(promise: Promise<unknown>): Promise<ApiError> {
  try {
    await promise;
  } catch (error) {
    if (!(error instanceof ApiError)) throw error;
    return error;
  }
  throw new Error("期望请求失败，实际成功");
}

async function raw(path: string, token?: string): Promise<Response> {
  return fetch(`${API_BASE_URL}${path}`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
}

describe("课程与教学班的可见范围", () => {
  it("学生只看见自己在册的课程与教学班", async () => {
    as(STUDENT);
    expect((await listCourses()).items.map((row) => row.id)).toEqual([7]);
    expect((await listClasses()).items.map((row) => row.id)).toEqual([3]);
  });

  it("教师只看见任课的课程与教学班，且按 id 倒序", async () => {
    as(TEACHER);
    expect((await listCourses()).items.map((row) => row.id)).toEqual([7]);
    expect((await listClasses()).items.map((row) => row.id)).toEqual([4, 3]);
  });

  it("管理员看见全量", async () => {
    as(ADMIN);
    expect((await listCourses()).items.map((row) => row.id)).toEqual([8, 7]);
    expect((await listClasses()).items.map((row) => row.id)).toEqual([5, 4, 3, 2, 1]);
  });

  it("教师用不属于自己的 course_id 筛班级直接 403", async () => {
    as(TEACHER);
    const error = await rejection(listClasses(8));
    expect(error.httpStatus).toBe(403);
    expect(error.code).toBe("AUTH_FORBIDDEN");
  });

  it("学生读越界课程详情、班级详情与名单都是 403", async () => {
    as(STUDENT);
    for (const path of ["/teaching/courses/8", "/teaching/classes/1", "/teaching/classes/1/students"]) {
      const res = await raw(path, "mock.STUDENT.1001");
      expect(res.status, path).toBe(403);
      expect(((await res.json()) as { code: string }).code).toBe("AUTH_FORBIDDEN");
    }
  });

  it("名单只给管理员与看得该班的教师", async () => {
    as(TEACHER);
    expect((await listClassStudents(3)).items.map((row) => row.student_id)).toEqual([1001]);
    as(STUDENT);
    const error = await rejection(listClassStudents(3));
    expect(error.httpStatus).toBe(403);
  });

  it("没有令牌的读请求一律 401", async () => {
    useSession.getState().clear();
    const res = await raw("/teaching/courses");
    expect(res.status).toBe(401);
  });
});