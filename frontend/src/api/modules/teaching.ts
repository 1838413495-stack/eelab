import { request } from "@/api/client";
import { collectAllPages } from "@/api/paginate";
import type { Collected } from "@/api/paginate";
import type { components } from "@/api/types/openapi";

export type CourseOut = components["schemas"]["CourseOut"];
export type CoursePage = components["schemas"]["PageData_CourseOut_"];
export type CreateCourseRequest = components["schemas"]["CreateCourseRequest"];
export type UpdateCourseRequest = components["schemas"]["UpdateCourseRequest"];
export type TeachingClassOut = components["schemas"]["TeachingClassOut"];
export type CreateClassRequest = components["schemas"]["CreateClassRequest"];
export type UpdateClassRequest = components["schemas"]["UpdateClassRequest"];
export type ClassTeacherInput = components["schemas"]["ClassTeacherInput"];
export type ClassStudentsSyncOut = components["schemas"]["ClassStudentsSyncOut"];
export type ClassStudentOut = components["schemas"]["ClassStudentOut"];
export type ClassStudentPage = components["schemas"]["PageData_ClassStudentOut_"];
export type ClassPage = components["schemas"]["PageData_TeachingClassOut_"];

/** 课程主键是 ``id``（后端 CourseOut）；旧草案里的 ``course_id/credit`` 字段已按快照退役。 */
export function listCourses(
  page = 1,
  pageSize = 20,
  signal?: AbortSignal,
): Promise<CoursePage> {
  return request<CoursePage>({
    path: "/teaching/courses",
    query: { page, page_size: pageSize },
    signal,
  });
}

export function listAllCourses(
  options: { signal?: AbortSignal; pageSize?: number } = {},
): Promise<Collected<CourseOut>> {
  return collectAllPages(
    async (page, pageSize, signal) => {
      const result = await listCourses(page, pageSize, signal);
      return { items: result.items, total: result.total };
    },
    options,
  );
}

export function createCourse(
  body: CreateCourseRequest,
  signal?: AbortSignal,
): Promise<CourseOut> {
  return request<CourseOut>({ method: "POST", path: "/teaching/courses", body, signal });
}

export function updateCourse(
  courseId: number,
  body: UpdateCourseRequest,
  signal?: AbortSignal,
): Promise<CourseOut> {
  return request<CourseOut>({
    method: "PATCH",
    path: `/teaching/courses/${courseId}`,
    body,
    signal,
  });
}

export function deleteCourse(courseId: number, signal?: AbortSignal): Promise<void> {
  return request<void>({ method: "DELETE", path: `/teaching/courses/${courseId}`, signal });
}

/** 课程下的教学班；教师端筛选与姓名回填都从这里取，报告接口本身不带班级维度。 */
export function listClasses(
  courseId?: number,
  page = 1,
  pageSize = 20,
  signal?: AbortSignal,
): Promise<ClassPage> {
  return request<ClassPage>({
    path: "/teaching/classes",
    query: { course_id: courseId, page, page_size: pageSize },
    signal,
  });
}

/** 班级在册名单（分页）：提交台把它拼成 student_id → 姓名，避免报告表只显示内部 ID。 */
export function listClassStudents(
  classId: number,
  page = 1,
  pageSize = 100,
  signal?: AbortSignal,
): Promise<ClassStudentPage> {
  return request<ClassStudentPage>({
    path: `/teaching/classes/${classId}/students`,
    query: { page, page_size: pageSize },
    signal,
  });
}

export function listAllClasses(
  courseId: number | undefined,
  options: { signal?: AbortSignal; pageSize?: number } = {},
): Promise<Collected<TeachingClassOut>> {
  return collectAllPages(
    async (page, pageSize, signal) => {
      const result = await listClasses(courseId, page, pageSize, signal);
      return { items: result.items, total: result.total };
    },
    options,
  );
}

export function listAllClassStudents(
  classId: number,
  options: { signal?: AbortSignal; pageSize?: number } = {},
): Promise<Collected<ClassStudentOut>> {
  return collectAllPages(
    async (page, pageSize, signal) => {
      const result = await listClassStudents(classId, page, pageSize, signal);
      return { items: result.items, total: result.total };
    },
    options,
  );
}

export function createClass(
  body: CreateClassRequest,
  signal?: AbortSignal,
): Promise<TeachingClassOut> {
  return request<TeachingClassOut>({ method: "POST", path: "/teaching/classes", body, signal });
}

export function updateClass(
  classId: number,
  body: UpdateClassRequest,
  signal?: AbortSignal,
): Promise<TeachingClassOut> {
  return request<TeachingClassOut>({
    method: "PATCH",
    path: `/teaching/classes/${classId}`,
    body,
    signal,
  });
}

export function deleteClass(classId: number, signal?: AbortSignal): Promise<void> {
  return request<void>({ method: "DELETE", path: `/teaching/classes/${classId}`, signal });
}

/** 全量替换授课教师：后端按差集记增删，不在前端逐人调用。 */
export function setClassTeachers(
  classId: number,
  teachers: ClassTeacherInput[],
  signal?: AbortSignal,
): Promise<ClassTeacherInput[]> {
  return request<ClassTeacherInput[]>({
    method: "PUT",
    path: `/teaching/classes/${classId}/teachers`,
    body: { teachers },
    signal,
  });
}

/** 全量替换在册学生；返回 added/removed 计数供界面如实反馈。 */
export function setClassStudents(
  classId: number,
  studentIds: number[],
  signal?: AbortSignal,
): Promise<ClassStudentsSyncOut> {
  return request<ClassStudentsSyncOut>({
    method: "PUT",
    path: `/teaching/classes/${classId}/students`,
    body: { student_ids: studentIds },
    signal,
  });
}
