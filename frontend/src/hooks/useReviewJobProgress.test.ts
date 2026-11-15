// @vitest-environment jsdom
import { act, renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "@/api/envelope";
import type { SseCallbacks } from "@/api/sse";

vi.mock("@/api/modules/aiReviews", () => ({
  fetchReviewJob: vi.fn(),
  openReviewJobEvents: vi.fn(),
  resumeReviewJob: vi.fn(),
}));

import {
  fetchReviewJob,
  openReviewJobEvents,
  resumeReviewJob,
} from "@/api/modules/aiReviews";
import type { ReviewJobOut } from "@/api/modules/aiReviews";
import { useReviewJobProgress } from "@/hooks/useReviewJobProgress";

interface Deferred {
  promise: Promise<ReviewJobOut>;
  resolve: (value: ReviewJobOut) => void;
  reject: (error: unknown) => void;
}

let fetches: Map<number, Deferred>;
let streams: Map<number, SseCallbacks>;

function jobSnapshot(id: number, over: Partial<ReviewJobOut> = {}): ReviewJobOut {
  return {
    id,
    status: "RUNNING",
    stage: "MODEL_CALL",
    progress: 40,
    total: 3,
    succeeded: 1,
    failed: 0,
    error_code: null,
    started_at: "2026-11-15T00:00:00Z",
    finished_at: null,
    updated_at: "2026-11-15T00:00:00Z",
    ...over,
  };
}

function settle(jobId: number, value: ReviewJobOut) {
  const pending = fetches.get(jobId);
  if (!pending) throw new Error(`任务 ${jobId} 尚无快照请求`);
  return act(async () => {
    pending.resolve(value);
    await pending.promise;
  });
}

function pushFrame(jobId: number, event: string, job: ReviewJobOut, message?: string) {
  act(() => {
    streams.get(jobId)?.onEvent?.({
      event,
      data: JSON.stringify(message == null ? job : { ...job, message }),
    });
  });
}

function renderProgress(id: number | null) {
  return renderHook(({ jobId }: { jobId: number | null }) => useReviewJobProgress(jobId), {
    initialProps: { jobId: id },
  });
}

beforeEach(() => {
  vi.clearAllMocks();
  fetches = new Map();
  streams = new Map();
  vi.mocked(fetchReviewJob).mockImplementation((jobId: number) => {
    let settleFn!: Deferred["resolve"];
    let rejectFn!: Deferred["reject"];
    const promise = new Promise<ReviewJobOut>((res, rej) => {
      settleFn = res;
      rejectFn = rej;
    });
    fetches.set(jobId, { promise, resolve: settleFn, reject: rejectFn });
    return promise;
  });
  vi.mocked(openReviewJobEvents).mockImplementation((jobId: number, callbacks: SseCallbacks) => {
    streams.set(jobId, callbacks);
    return new Promise<void>(() => {}); // 流由测试显式喂帧，不自行结束
  });
});

describe("useReviewJobProgress 切换任务（进度不串台）", () => {
  it("任务 ID 变化立即清掉旧任务的进度与文案，快照落地后才显示新任务", async () => {
    const { result, rerender } = renderProgress(1);
    const first = jobSnapshot(1, { progress: 40 });
    await settle(1, first);
    expect(result.current.job?.id).toBe(1);

    pushFrame(1, "progress", first, "正在评阅：已完成 1/3 份");
    expect(result.current.message).toBe("正在评阅：已完成 1/3 份");

    rerender({ jobId: 2 });
    // 此刻任务 2 的快照与首帧都还没来，绝不能继续挂任务 1 的画面。
    expect(result.current.job).toBeNull();
    expect(result.current.message).toBeNull();

    const second = jobSnapshot(2, { progress: 10, succeeded: 0 });
    await settle(2, second);
    await waitFor(() => expect(result.current.job?.id).toBe(2));
    expect(result.current.job?.progress).toBe(10);
  });

  it("旧任务遗留的错误与恢复结果，在切换任务时一并清空", async () => {
    const { result, rerender } = renderProgress(1);
    await settle(1, jobSnapshot(1));

    vi.mocked(resumeReviewJob).mockRejectedValueOnce(
      new ApiError({
        kind: "http",
        code: "AI_JOB_NOT_RESUMABLE",
        httpStatus: 409,
        message: "当前没有可恢复的行",
      }),
    );
    await act(async () => {
      await result.current.resume();
    });
    expect(result.current.error).toBe("当前没有可恢复的行");

    rerender({ jobId: 2 });
    expect(result.current.job).toBeNull();
    expect(result.current.error).toBeNull();
  });

  it("resume 成功后的重订阅（nonce 递增）不清空当前画面", async () => {
    const { result, rerender } = renderProgress(1);
    const first = jobSnapshot(1, { progress: 40 });
    await settle(1, first);
    pushFrame(1, "progress", first, "正在评阅：已完成 1/3 份");

    vi.mocked(resumeReviewJob).mockResolvedValueOnce({
      job_id: 1,
      replayed: 1,
      skipped_succeeded: 2,
      skipped_in_flight: 0,
      skipped_exhausted: 0,
      status: "RUNNING",
    });
    await act(async () => {
      await result.current.resume();
    });

    // 重订阅会再次拉快照（上面 mock 里未落地的新 deferred），
    // 但当前任务的画面必须原地保留，不能闪成空白。
    expect(result.current.job?.id).toBe(1);
    expect(result.current.job?.progress).toBe(40);
    expect(result.current.message).toBe("正在评阅：已完成 1/3 份");

    // 若误把清理绑到 nonce，切换任务仍要能清：把同一 hook 换到新任务。
    rerender({ jobId: 3 });
    expect(result.current.job).toBeNull();
    expect(result.current.message).toBeNull();
  });
});
