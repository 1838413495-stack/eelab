import { http } from "msw";
import { API_BASE_URL } from "@/api/config";
import { ok } from "@/mocks/envelope";

// experiment_id 与 experiments mock 对齐：#25 成绩页要按实验 join，id 对不上会显示空行。
const GRADES = [
  { experiment_id: 11, title: "实验七 数字时钟组合逻辑", score: 87.5, state: "PUBLISHED" as const },
  { experiment_id: 5, title: "实验一 单级共射放大电路", score: null, state: "PENDING" as const },
];

export const gradesHandlers = [
  http.get(`${API_BASE_URL}/grades/me`, () => ok(GRADES)),
];
