import { http } from "msw";
import { API_BASE_URL } from "@/api/config";
import { ok } from "@/mocks/envelope";

const EXPERIMENTS = [
  {
    experiment_id: 31,
    course_id: 7,
    title: "实验一 单级共射放大电路",
    status: "PUBLISHED" as const,
    due_at: "2026-11-20T23:59:59.000Z",
  },
  {
    experiment_id: 32,
    course_id: 7,
    title: "实验二 集成运算放大器比例运算",
    status: "DRAFT" as const,
    due_at: null,
  },
];

export const experimentsHandlers = [
  http.get(`${API_BASE_URL}/experiments`, () =>
    ok({ items: EXPERIMENTS, total: EXPERIMENTS.length, page: 1, page_size: 20 }),
  ),
];
