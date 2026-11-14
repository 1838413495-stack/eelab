import { http, HttpResponse } from "msw";
import { API_BASE_URL } from "@/api/config";
import { ok } from "@/mocks/envelope";

/**
 * 离线演示用的评阅任务 mock（仅在 VITE_MOCK_MODULES 含 ai-reviews 时启用）。
 * 真实目标仍是 #10 的端点——这里只为在没有 FastAPI+Celery 的环境下验证
 * "进度实时可见 / 断线重连 / 失败重试"这条前端链，判据见 T0003。
 *
 * 刻意复现契约行为：首个连接推进到一半后不收终局帧直接收线，逼出客户端重连；
 * 重连后首帧即当前进度，继续推到 done。
 */
interface JobRecord {
  id: number;
  status: string;
  stage: string;
  progress: number;
  total: number;
  succeeded: number;
  failed: number;
  error_code: string | null;
  started_at: string | null;
  finished_at: string | null;
  updated_at: string;
  connections: number;
}

const jobs = new Map<number, JobRecord>();
let nextId = 9001;

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

function snapshot(job: JobRecord) {
  const { connections: _connections, ...rest } = job;
  return rest;
}

function stamp(): string {
  return new Date().toISOString();
}

function createJob(total: number): JobRecord {
  const job: JobRecord = {
    id: nextId++,
    status: "QUEUED",
    stage: "QUEUED",
    progress: 0,
    total,
    succeeded: 0,
    failed: 0,
    error_code: null,
    started_at: null,
    finished_at: null,
    updated_at: stamp(),
    connections: 0,
  };
  jobs.set(job.id, job);
  return job;
}

function eventFrame(event: string, data: unknown): string {
  return `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`;
}

function streamJob(job: JobRecord): ReadableStream<Uint8Array> {
  const encoder = new TextEncoder();
  // 第一个连接推进到 50% 就"掉线"（不收终局帧），第二个连接从当前进度续到 done。
  const dropMidway = job.connections <= 1;
  let progress = job.progress;

  return new ReadableStream<Uint8Array>({
    async start(controller) {
      job.connections += 1;
      // 首帧即当前状态：晚连/重连都不会错过已经结束的批次。
      controller.enqueue(encoder.encode(eventFrame("progress", snapshot(job))));
      await sleep(300);

      while (progress < 100) {
        progress = Math.min(progress + 20, 100);
        job.progress = progress;
        job.status = "RUNNING";
        job.stage = "MODEL_CALL";
        job.succeeded = Math.round((progress / 100) * job.total);
        job.started_at ??= stamp();
        job.updated_at = stamp();
        controller.enqueue(encoder.encode(eventFrame("progress", snapshot(job))));
        if (progress % 60 === 0) controller.enqueue(encoder.encode(": heartbeat\n\n"));
        await sleep(500);

        if (dropMidway && progress >= 50) {
          controller.close(); // 模拟 Worker 挂掉/网关收线：非终局断流
          return;
        }
      }

      job.status = "COMPLETED";
      job.stage = "COMPLETED";
      job.progress = 100;
      job.succeeded = job.total;
      job.finished_at = stamp();
      job.updated_at = stamp();
      controller.enqueue(encoder.encode(eventFrame("done", snapshot(job))));
      controller.close();
    },
  });
}

export const aiReviewsHandlers = [
  http.post(`${API_BASE_URL}/ai-reviews/jobs`, async ({ request }) => {
    const body = (await request.json().catch(() => null)) as { report_ids?: number[] } | null;
    const ids = body?.report_ids ?? [];
    if (ids.length === 0) {
      return HttpResponse.json(
        { code: "COMMON_VALIDATION_ERROR", message: "report_ids 不能为空", data: null, request_id: "mock" },
        { status: 422 },
      );
    }
    return HttpResponse.json(
      { code: "OK", message: "success", data: snapshot(createJob(ids.length)), request_id: "mock" },
      { status: 202 },
    );
  }),

  http.get(`${API_BASE_URL}/ai-reviews/jobs/:jobId`, ({ params }) => {
    const job = jobs.get(Number(params.jobId));
    if (!job) return ok(null, 404);
    return ok(snapshot(job));
  }),

  http.get(`${API_BASE_URL}/ai-reviews/jobs/:jobId/events`, ({ params }) => {
    const job = jobs.get(Number(params.jobId));
    if (!job) return HttpResponse.json({}, { status: 404 });
    return new HttpResponse(streamJob(job), {
      headers: {
        "Content-Type": "text/event-stream",
        "Cache-Control": "no-cache",
        "X-Accel-Buffering": "no",
      },
    });
  }),

  http.post(`${API_BASE_URL}/ai-reviews/jobs/:jobId/resume`, ({ params }) => {
    const job = jobs.get(Number(params.jobId));
    if (!job) return ok(null, 404);
    return ok({
      job_id: job.id,
      replayed: job.status === "COMPLETED" ? 0 : Math.max(job.total - job.succeeded, 0),
      skipped_succeeded: job.succeeded,
      skipped_in_flight: 0,
      skipped_exhausted: 0,
      status: job.status === "COMPLETED" ? job.status : "RUNNING",
    });
  }),
];
