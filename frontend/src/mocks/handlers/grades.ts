import { http } from "msw";
import { API_BASE_URL } from "@/api/config";
import { ok } from "@/mocks/envelope";

// experiment_id 与 experiments mock 对齐：#25 成绩页要按实验 join，id 对不上会显示空行。
const GRADES = [
  { experiment_id: 11, title: "实验七 数字时钟组合逻辑", score: 87.5, state: "PUBLISHED" as const },
  { experiment_id: 5, title: "实验一 单级共射放大电路", score: null, state: "PENDING" as const },
];

// #30 导出任务模拟
const EXPORT_JOBS = new Map<number, { id: number; status: string; download_url?: string }>();
let nextExportId = 1;

export const gradesHandlers = [
  http.get(`${API_BASE_URL}/grades/me`, () => ok(GRADES)),

  // 创建导出任务
  http.post(`${API_BASE_URL}/grades/exports`, async () => {
    const id = nextExportId++;
    EXPORT_JOBS.set(id, { id, status: "processing" });
    // 2秒后标记完成
    setTimeout(() => {
      const job = EXPORT_JOBS.get(id);
      if (job) {
        job.status = "completed";
        job.download_url = `${API_BASE_URL}/grades/exports/${id}/download`;
      }
    }, 2000);
    return ok(EXPORT_JOBS.get(id));
  }),

  // 查询导出任务状态
  http.get(`${API_BASE_URL}/grades/exports/:exportId`, ({ params }) => {
    const id = Number(params.exportId);
    const job = EXPORT_JOBS.get(id);
    if (!job) {
      return ok({ id, status: "failed" });
    }
    return ok(job);
  }),
];
