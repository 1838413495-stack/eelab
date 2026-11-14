import { http } from "msw";
import { API_BASE_URL } from "@/api/config";
import { ok } from "@/mocks/envelope";

const QUEUE = [
  { report_id: 18, student_name: "张三", status: "AWAITING_REVIEW", ai_progress: 100 },
  { report_id: 19, student_name: "李四", status: "AWAITING_REVIEW", ai_progress: 66 },
];

export const reviewsHandlers = [
  http.get(`${API_BASE_URL}/reviews/queue`, () =>
    ok({ items: QUEUE, total: QUEUE.length, page: 1, page_size: 20 }),
  ),
];
