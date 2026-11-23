import { http } from "msw";
import { API_BASE_URL } from "@/api/config";
import { ok } from "@/mocks/envelope";

// 与真端点契约对齐：/grades/me 返回 PageData[StudentGradeRead]，只含生效发布批次。
// experiment_id 与 experiments mock 对齐：#25 成绩页要按实验 join，id 对不上会显示空行。
const GRADES_PAGE = {
  items: [
    {
      publication_id: 1,
      experiment_id: 11,
      experiment_title: "实验七 数字时钟组合逻辑",
      course_id: 3,
      report_id: 118,
      report_title: "实验七 报告",
      total_score: "87.50",
      rubric_total_score: "100.00",
      published_at: "2026-11-20T10:00:00Z",
      dimensions: [
        { key: "theory", name: "理论分析", score: "18.00", max_score: "20.00", weight_percent: "20.00" },
        { key: "data", name: "数据记录", score: "26.00", max_score: "30.00", weight_percent: "30.00" },
        { key: "report", name: "报告规范", score: "43.50", max_score: "50.00", weight_percent: "50.00" },
      ],
      comments: [{ section_key: "summary", content: "数据完整，误差分析再深入一些会更好。" }],
    },
  ],
  total: 1,
  page: 1,
  page_size: 100,
};

// #30 导出任务模拟；状态串与后端 ExportStatus 枚举一致（QUEUED/RUNNING/SUCCEEDED/FAILED）。
const EXPORT_JOBS = new Map<number, { id: number; status: string; download_url?: string; error_code?: string | null }>();
let nextExportId = 1;

export const gradesHandlers = [
  http.get(`${API_BASE_URL}/grades/me`, () => ok(GRADES_PAGE)),

  http.post(`${API_BASE_URL}/grades/exports`, async () => {
    const id = nextExportId++;
    EXPORT_JOBS.set(id, { id, status: "RUNNING" });
    setTimeout(() => {
      const job = EXPORT_JOBS.get(id);
      if (job) {
        job.status = "SUCCEEDED";
        job.download_url = `${API_BASE_URL}/grades/exports/${id}/download`;
      }
    }, 2000);
    return ok(EXPORT_JOBS.get(id));
  }),

  http.get(`${API_BASE_URL}/grades/exports/:exportId`, ({ params }) => {
    const id = Number(params.exportId);
    const job = EXPORT_JOBS.get(id);
    if (!job) {
      return ok({ id, status: "FAILED", error_code: "EXPORT_NOT_FOUND" });
    }
    return ok(job);
  }),
];
