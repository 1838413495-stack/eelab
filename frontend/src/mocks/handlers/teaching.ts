import { http } from "msw";
import { API_BASE_URL } from "@/api/config";
import { ok } from "@/mocks/envelope";

const COURSES = [
  { course_id: 7, code: "EE201", name: "模拟电子技术", credit: 3.0 },
  { course_id: 8, code: "EE202", name: "数字电子技术", credit: 3.0 },
];

export const teachingHandlers = [
  http.get(`${API_BASE_URL}/teaching/courses`, () =>
    ok({ items: COURSES, total: COURSES.length, page: 1, page_size: 20 }),
  ),
];
