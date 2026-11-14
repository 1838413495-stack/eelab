import { http } from "msw";
import { API_BASE_URL } from "@/api/config";
import { ok } from "@/mocks/envelope";

const GRADES = [
  { experiment_id: 31, title: "实验一 单级共射放大电路", score: 87.5, state: "PUBLISHED" as const },
  { experiment_id: 32, title: "实验二 集成运算放大器比例运算", score: null, state: "PENDING" as const },
];

export const gradesHandlers = [
  http.get(`${API_BASE_URL}/grades/me`, () => ok(GRADES)),
];
