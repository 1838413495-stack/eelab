import { http } from "msw";
import { API_BASE_URL } from "@/api/config";
import type { components } from "@/api/types/openapi";
import { fail, noContent, ok } from "@/mocks/envelope";
import { identityFromToken } from "@/mocks/handlers/auth";
import { recordMockOperation } from "@/mocks/audit";
import { findMockUser } from "@/mocks/handlers/users";

type Identity = components["schemas"]["Identity"];
type CourseOut = components["schemas"]["CourseOut"];
type TeachingClassOut = components["schemas"]["TeachingClassOut"];
type ClassTeacherOut = components["schemas"]["ClassTeacherOut"];
type ClassStudentOut = components["schemas"]["ClassStudentOut"];

const STAMP = "2026-09-01T08:00:00.000Z";

const courses: CourseOut[] = [
  {
    id: 7,
    code: "EE201",
    name: "模拟电子技术",
    description: "单级放大、负反馈与差分放大实验",
    department: "电子工程系",
    academic_year: "2026-2027",
    semester: 1,
    status: "ACTIVE",
    created_at: STAMP,
    updated_at: STAMP,
  },
  {
    id: 8,
    code: "EE202",
    name: "数字电子技术",
    description: null,
    department: "电子工程系",
    academic_year: "2026-2027",
    semester: 1,
    status: "ACTIVE",
    created_at: STAMP,
    updated_at: STAMP,
  },
];

function teacherRow(
  teacherId: number,
  role: ClassTeacherOut["role"] = "CO_TEACHER",
): ClassTeacherOut {
  return {
    teacher_id: teacherId,
    name: findMockUser(teacherId)?.name ?? `教师 ${teacherId}`,
    role,
    assigned_at: STAMP,
  };
}

const classes: TeachingClassOut[] = [
  {
    id: 1,
    course_id: 7,
    name: "电子2401班",
    status: "ACTIVE",
    teachers: [teacherRow(2002, "LEAD")],
    created_at: STAMP,
    updated_at: STAMP,
  },
  {
    id: 2,
    course_id: 7,
    name: "电子2402班",
    status: "ACTIVE",
    teachers: [teacherRow(2002, "LEAD")],
    created_at: STAMP,
    updated_at: STAMP,
  },
  {
    id: 3,
    course_id: 7,
    name: "电子2403班",
    status: "ACTIVE",
    teachers: [teacherRow(2001, "LEAD")],
    created_at: STAMP,
    updated_at: STAMP,
  },
  {
    id: 4,
    course_id: 7,
    name: "电子2404班",
    status: "ACTIVE",
    teachers: [teacherRow(2001, "LEAD")],
    created_at: STAMP,
    updated_at: STAMP,
  },
  {
    id: 5,
    course_id: 8,
    name: "数逻2401班",
    status: "ACTIVE",
    teachers: [teacherRow(2002, "LEAD")],
    created_at: STAMP,
    updated_at: STAMP,
  },
];

/** class_id → 在册学生 ID；名单视图由它和 mock 账号表拼出，不复制一份姓名。 */
const classStudents: Record<number, number[]> = {
  1: [1002, 1003],
  2: [],
  3: [1001],
  4: [],
  5: [],
};

let nextCourseId = 9;
let nextClassId = 6;

function reader(request: Request): { error: Response } | { identity: Identity } {
  const identity = identityFromToken(request.headers.get("Authorization"));
  if (!identity) return { error: fail(401, "AUTH_UNAUTHORIZED", "缺少或无效的访问令牌") };
  return { identity };
}

function adminOnly(request: Request): { error: Response } | { identity: Identity } {
  const identity = identityFromToken(request.headers.get("Authorization"));
  if (!identity) return { error: fail(401, "AUTH_UNAUTHORIZED", "缺少或无效的访问令牌") };
  if (identity.role !== "ADMIN") {
    return { error: fail(403, "AUTH_FORBIDDEN", "没有该操作的权限") };
  }
  return { identity };
}

function studentRows(ids: number[]): ClassStudentOut[] {
  return ids.map((id) => {
    const user = findMockUser(id);
    return {
      student_id: id,
      name: user?.name ?? `学生 ${id}`,
      student_no: user?.student_no ?? null,
      status: "ACTIVE",
      enrolled_at: STAMP,
      removed_at: null,
    };
  });
}

function pageOf<T>(rows: T[], url: URL) {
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

export const teachingHandlers = [
  http.get(`${API_BASE_URL}/teaching/courses`, ({ request }) => {
    const auth = reader(request);
    if ("error" in auth) return auth.error;
    const url = new URL(request.url);
    const status = url.searchParams.get("status");
    const academicYear = url.searchParams.get("academic_year");
    const semester = url.searchParams.get("semester");
    // 可见范围与后端 teaching/service.py 一致：非管理员只拿自己任课/在册的课程，倒序分页。
    const scoped =
      auth.identity.role === "ADMIN"
        ? courses
        : courses.filter((row) => auth.identity.course_ids.includes(row.id));
    const rows = scoped
      .filter(
        (row) =>
          (!status || row.status === status) &&
          (!academicYear || row.academic_year === academicYear) &&
          (!semester || String(row.semester) === semester),
      )
      .sort((a, b) => b.id - a.id);
    return ok(pageOf(rows, url));
  }),

  http.post(`${API_BASE_URL}/teaching/courses`, async ({ request }) => {
    const auth = adminOnly(request);
    if ("error" in auth) return auth.error;
    const body = (await request.json().catch(() => null)) as {
      code?: string;
      name?: string;
      description?: string | null;
      department?: string | null;
      academic_year?: string;
      semester?: number;
    } | null;
    const missing = ["code", "name", "academic_year", "semester"].filter((key) => {
      const value = body?.[key as keyof typeof body];
      return value == null || value === "";
    });
    if (!body || !body.code || !body.name || !body.academic_year || body.semester == null) {
      return fail(422, "COMMON_VALIDATION_ERROR", "请求参数校验失败", {
        fields: missing.map((field) => ({
          field: `body.${field}`,
          message: "Field required",
          type: "missing",
        })),
      });
    }
    const code = body.code.trim();
    if (courses.some((row) => row.code === code)) {
      return fail(409, "TEACHING_COURSE_CODE_TAKEN", "课程编号已存在", { code });
    }
    const row: CourseOut = {
      id: nextCourseId++,
      code,
      name: body.name.trim(),
      description: body.description ?? null,
      department: body.department ?? null,
      academic_year: body.academic_year,
      semester: body.semester,
      status: "ACTIVE",
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
    };
    courses.push(row);
    recordMockOperation({
      actor: auth.identity,
      action: "course.create",
      targetType: "course",
      targetId: row.id,
      detail: { code: row.code, name: row.name },
    });
    return ok(row, 201);
  }),

  http.get(`${API_BASE_URL}/teaching/courses/:courseId`, ({ params, request }) => {
    const auth = reader(request);
    if ("error" in auth) return auth.error;
    const row = courses.find((item) => item.id === Number(params.courseId));
    if (!row) return fail(404, "TEACHING_COURSE_NOT_FOUND", "课程不存在");
    if (auth.identity.role !== "ADMIN" && !auth.identity.course_ids.includes(row.id)) {
      return fail(403, "AUTH_FORBIDDEN", "没有该操作的权限", { course_id: row.id });
    }
    return ok(row);
  }),

  http.patch(`${API_BASE_URL}/teaching/courses/:courseId`, async ({ request, params }) => {
    const auth = adminOnly(request);
    if ("error" in auth) return auth.error;
    const row = courses.find((item) => item.id === Number(params.courseId));
    if (!row) return fail(404, "TEACHING_COURSE_NOT_FOUND", "课程不存在");
    const body = (await request.json().catch(() => null)) as Partial<CourseOut> | null;
    if (!body) return fail(422, "COMMON_VALIDATION_ERROR", "请求参数校验失败");
    const keys = [
      "name",
      "description",
      "department",
      "academic_year",
      "semester",
      "status",
    ] as const;
    for (const key of keys) {
      if (key in body) (row as unknown as Record<string, unknown>)[key] = body[key];
    }
    if (body.name) row.name = body.name.trim();
    row.updated_at = new Date().toISOString();
    recordMockOperation({
      actor: auth.identity,
      action: "course.update",
      targetType: "course",
      targetId: row.id,
      detail: { updated_fields: Object.keys(body).sort() },
    });
    return ok(row);
  }),

  http.delete(`${API_BASE_URL}/teaching/courses/:courseId`, ({ request, params }) => {
    const auth = adminOnly(request);
    if ("error" in auth) return auth.error;
    const courseId = Number(params.courseId);
    const index = courses.findIndex((item) => item.id === courseId);
    if (index < 0) return fail(404, "TEACHING_COURSE_NOT_FOUND", "课程不存在");
    if (classes.some((item) => item.course_id === courseId)) {
      return fail(409, "TEACHING_COURSE_IN_USE", "课程下仍有教学班或实验任务，不能删除", {
        course_id: courseId,
      });
    }
    const [removed] = courses.splice(index, 1);
    recordMockOperation({
      actor: auth.identity,
      action: "course.delete",
      targetType: "course",
      targetId: removed.id,
      detail: { code: removed.code },
    });
    return noContent();
  }),

  http.get(`${API_BASE_URL}/teaching/classes`, ({ request }) => {
    const auth = reader(request);
    if ("error" in auth) return auth.error;
    const url = new URL(request.url);
    const courseId = url.searchParams.get("course_id");
    const status = url.searchParams.get("status");
    const isAdmin = auth.identity.role === "ADMIN";
    if (courseId && !isAdmin && !auth.identity.course_ids.includes(Number(courseId))) {
      return fail(403, "AUTH_FORBIDDEN", "没有该操作的权限", { course_id: Number(courseId) });
    }
    const scoped = isAdmin
      ? classes
      : classes.filter((row) => auth.identity.class_ids.includes(row.id));
    const rows = scoped
      .filter(
        (row) =>
          (!courseId || String(row.course_id) === courseId) && (!status || row.status === status),
      )
      .sort((a, b) => b.id - a.id);
    return ok(pageOf(rows, url));
  }),

  http.post(`${API_BASE_URL}/teaching/classes`, async ({ request }) => {
    const auth = adminOnly(request);
    if ("error" in auth) return auth.error;
    const body = (await request.json().catch(() => null)) as {
      course_id?: number;
      name?: string;
      teachers?: { teacher_id: number; role?: ClassTeacherOut["role"] }[];
    } | null;
    if (!body?.course_id || !body.name?.trim()) {
      return fail(422, "COMMON_VALIDATION_ERROR", "请求参数校验失败", {
        fields: [{ field: "body.name", message: "教学班名称必填" }],
      });
    }
    if (!courses.some((row) => row.id === body.course_id)) {
      return fail(404, "TEACHING_COURSE_NOT_FOUND", "课程不存在", { course_id: body.course_id });
    }
    if (
      classes.some(
        (row) => row.course_id === body.course_id && row.name === body.name!.trim(),
      )
    ) {
      return fail(409, "TEACHING_CLASS_NAME_TAKEN", "同一课程下已存在同名教学班");
    }
    const row: TeachingClassOut = {
      id: nextClassId++,
      course_id: body.course_id,
      name: body.name.trim(),
      status: "ACTIVE",
      teachers: (body.teachers ?? []).map((teacher) =>
        teacherRow(teacher.teacher_id, teacher.role ?? "CO_TEACHER"),
      ),
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
    };
    classes.push(row);
    classStudents[row.id] = [];
    recordMockOperation({
      actor: auth.identity,
      action: "class.create",
      targetType: "teaching_class",
      targetId: row.id,
      detail: {
        course_id: row.course_id,
        name: row.name,
        teacher_ids: row.teachers.map((teacher) => teacher.teacher_id),
      },
    });
    return ok(row, 201);
  }),

  http.get(`${API_BASE_URL}/teaching/classes/:classId`, ({ params, request }) => {
    const auth = reader(request);
    if ("error" in auth) return auth.error;
    const row = classes.find((item) => item.id === Number(params.classId));
    if (!row) return fail(404, "TEACHING_CLASS_NOT_FOUND", "教学班不存在");
    if (auth.identity.role !== "ADMIN" && !auth.identity.class_ids.includes(row.id)) {
      return fail(403, "AUTH_FORBIDDEN", "没有该操作的权限", { class_id: row.id });
    }
    return ok(row);
  }),

  http.patch(`${API_BASE_URL}/teaching/classes/:classId`, async ({ request, params }) => {
    const auth = adminOnly(request);
    if ("error" in auth) return auth.error;
    const row = classes.find((item) => item.id === Number(params.classId));
    if (!row) return fail(404, "TEACHING_CLASS_NOT_FOUND", "教学班不存在");
    const body = (await request.json().catch(() => null)) as {
      name?: string;
      status?: string;
    } | null;
    if (!body) return fail(422, "COMMON_VALIDATION_ERROR", "请求参数校验失败");
    if (
      body.name &&
      classes.some(
        (item) =>
          item.id !== row.id && item.course_id === row.course_id && item.name === body.name,
      )
    ) {
      return fail(409, "TEACHING_CLASS_NAME_TAKEN", "同一课程下已存在同名教学班");
    }
    if (body.name) row.name = body.name.trim();
    if (body.status) row.status = body.status;
    row.updated_at = new Date().toISOString();
    recordMockOperation({
      actor: auth.identity,
      action: "class.update",
      targetType: "teaching_class",
      targetId: row.id,
      detail: { updated_fields: Object.keys(body).sort() },
    });
    return ok(row);
  }),

  http.delete(`${API_BASE_URL}/teaching/classes/:classId`, ({ request, params }) => {
    const auth = adminOnly(request);
    if ("error" in auth) return auth.error;
    const classId = Number(params.classId);
    const index = classes.findIndex((item) => item.id === classId);
    if (index < 0) return fail(404, "TEACHING_CLASS_NOT_FOUND", "教学班不存在");
    if ((classStudents[classId] ?? []).length > 0) {
      return fail(
        409,
        "TEACHING_CLASS_HAS_ACTIVE_TASKS",
        "教学班仍有在册成员、关联文件或已下发实验任务，不能删除",
        { class_id: classId, reason: "class_has_active_students" },
      );
    }
    const [removed] = classes.splice(index, 1);
    delete classStudents[classId];
    recordMockOperation({
      actor: auth.identity,
      action: "class.delete",
      targetType: "teaching_class",
      targetId: removed.id,
      detail: { course_id: removed.course_id, name: removed.name },
    });
    return noContent();
  }),

  http.put(`${API_BASE_URL}/teaching/classes/:classId/teachers`, async ({ request, params }) => {
    const auth = adminOnly(request);
    if ("error" in auth) return auth.error;
    const row = classes.find((item) => item.id === Number(params.classId));
    if (!row) return fail(404, "TEACHING_CLASS_NOT_FOUND", "教学班不存在");
    const body = (await request.json().catch(() => null)) as {
      teachers?: { teacher_id: number; role?: ClassTeacherOut["role"] }[];
    } | null;
    const invalid = (body?.teachers ?? []).find(
      (item) => findMockUser(item.teacher_id)?.role !== "TEACHER",
    );
    if (invalid) {
      return fail(400, "TEACHING_MEMBER_INVALID", "只能把教师加入授课名单", {
        teacher_id: invalid.teacher_id,
      });
    }
    row.teachers = (body?.teachers ?? []).map((teacher) =>
      teacherRow(teacher.teacher_id, teacher.role ?? "CO_TEACHER"),
    );
    row.updated_at = new Date().toISOString();
    recordMockOperation({
      actor: auth.identity,
      action: "class.set_teachers",
      targetType: "teaching_class",
      targetId: row.id,
      detail: { teachers: row.teachers.map((teacher) => teacher.teacher_id) },
    });
    return ok(row.teachers);
  }),

  http.put(`${API_BASE_URL}/teaching/classes/:classId/students`, async ({ request, params }) => {
    const auth = adminOnly(request);
    if ("error" in auth) return auth.error;
    const classId = Number(params.classId);
    const row = classes.find((item) => item.id === classId);
    if (!row) return fail(404, "TEACHING_CLASS_NOT_FOUND", "教学班不存在");
    const body = (await request.json().catch(() => null)) as { student_ids?: number[] } | null;
    const wanted = [...new Set(body?.student_ids ?? [])];
    const invalid = wanted.find((id) => findMockUser(id)?.role !== "STUDENT");
    if (invalid != null) {
      return fail(400, "TEACHING_MEMBER_INVALID", "名单里只能有学生", { student_id: invalid });
    }
    const before = classStudents[classId] ?? [];
    const added = wanted.filter((id) => !before.includes(id));
    const removed = before.filter((id) => !wanted.includes(id));
    classStudents[classId] = wanted;
    recordMockOperation({
      actor: auth.identity,
      action: "class.set_students",
      targetType: "teaching_class",
      targetId: classId,
      detail: { active_count: wanted.length, added_ids: added, removed_ids: removed },
    });
    return ok({
      class_id: classId,
      active_count: wanted.length,
      added_count: added.length,
      removed_count: removed.length,
      students: studentRows(wanted),
    });
  }),

  http.get(`${API_BASE_URL}/teaching/classes/:classId/students`, ({ params, request }) => {
    const auth = reader(request);
    if ("error" in auth) return auth.error;
    const classId = Number(params.classId);
    if (!classes.some((row) => row.id === classId)) {
      return fail(404, "TEACHING_CLASS_NOT_FOUND", "教学班不存在");
    }
    // 名单只给管理员与看得该班的教师，学生端不该读到同班名单（后端 _assert_roster_operator）。
    const allowed =
      auth.identity.role === "ADMIN" ||
      (auth.identity.role === "TEACHER" && auth.identity.class_ids.includes(classId));
    if (!allowed) return fail(403, "AUTH_FORBIDDEN", "没有该操作的权限", { class_id: classId });
    const url = new URL(request.url);
    return ok(pageOf(studentRows(classStudents[classId] ?? []), url));
  }),
];
