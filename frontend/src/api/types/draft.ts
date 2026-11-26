/**
 * 草案契约类型：这些模块在 main 的 openapi 快照里还没有端点
 * （teaching / experiments / reviews / grades，判据见 qoder-trail/TRAIL.md T0003），
 * 因此类型由 B 线按 docs/api-contract-draft.md 先行声明，并在 src/mocks 里给对应假数据。
 * 定稿任务（#7 / #16 / #17）落地后，这些类型改由 openapi.d.ts 生成，本文件对应条目删除。
 */

export interface CourseSummary {
  course_id: number;
  code: string;
  name: string;
  credit: number | null;
}

export interface ExperimentSummary {
  class_ids?: number[];
  experiment_id: number;
  course_id: number;
  title: string;
  status: "DRAFT" | "PUBLISHED";
  due_at: string | null;
}

export interface ReviewQueueItem {
  report_id: number;
  student_name: string;
  status: string;
  ai_progress: number;
}

export interface GradeSummary {
  experiment_id: number;
  title: string;
  score: number | null;
  state: "PENDING" | "PUBLISHED";
}

/** 与 api-conventions 第 7 节同形的分页壳；快照里的 PageData 是泛型具名类型，草案模块自行声明。 */
export interface PageData<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}
