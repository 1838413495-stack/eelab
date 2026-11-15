import { useCallback, useEffect, useState } from "react";
import { ApiError } from "@/api/envelope";
import {
  fetchReviewJob,
  openReviewJobEvents,
  resumeReviewJob,
  type ResumeReviewJobOut,
  type ReviewJobOut,
} from "@/api/modules/aiReviews";

export type ProgressConnection = "idle" | "live" | "reconnecting" | "polling" | "closed";

const TERMINAL_STATUS = new Set(["COMPLETED", "PARTIAL_FAILED", "FAILED", "CANCELLED"]);
const SSE_BASE_BACKOFF_MS = 1_000;
const SSE_MAX_BACKOFF_MS = 15_000;
const SSE_MAX_ATTEMPTS = 5; // 连续这么多帧都没连上（无成功 progress 落地），转轮询兜底
const POLL_INTERVAL_MS = 3_000;

function isTerminal(status: string): boolean {
  return TERMINAL_STATUS.has(status);
}

/**
 * 订阅一个评阅任务的实时进度。策略对齐 api-conventions 第 9 节：
 * - 以事件名判终局（done/failed 即停），不比对 data 字段；
 * - 非终局断流按指数退避重连——首帧必为当前状态，重连不会漏掉已结束的批次；
 * - 收到健康 progress 帧就把退避计数归零，正常 max-runtime 收线不会被误判成故障；
 * - SSE 连续连不上时回落到轮询 GET /jobs/{id}，保证"进度实时可见"不依赖单条通道。
 */
export function useReviewJobProgress(jobId: number | null) {
  const [job, setJob] = useState<ReviewJobOut | null>(null);
  const [connection, setConnection] = useState<ProgressConnection>("idle");
  const [error, setError] = useState<string | null>(null);
  const [resumeResult, setResumeResult] = useState<ResumeReviewJobOut | null>(null);
  // message 只存在于事件帧（契约第 9 节），是进度条旁直接显示的中文，前端不自己拼阶段名。
  const [message, setMessage] = useState<string | null>(null);
  // 递增它即重启订阅：resume 成功后用它把断掉的流接回来。
  const [nonce, setNonce] = useState(0);

  // 任务 ID 一变就清空旧画面：新任务快照或 SSE 首帧落地前，不能把上一个任务的
  // 进度、文案、错误显示在新任务页面上。用渲染期同步（React「随 prop 调整 state」），
  // 早于 effect 一帧生效；只看 jobId，resume 递增 nonce 时不清、保留当前画面。
  const [prevJobId, setPrevJobId] = useState(jobId);
  if (jobId !== prevJobId) {
    setPrevJobId(jobId);
    setJob(null);
    setMessage(null);
    setError(null);
    setResumeResult(null);
  }

  useEffect(() => {
    if (jobId == null) {
      resetIdle();
      return;
    }
    const id = jobId; // 收窄为 number：闭包里再用 jobId 会退回 number | null

    let cancelled = false;
    let terminal = false;
    let attempt = 0;
    const controller = new AbortController();
    let reconnectTimer: ReturnType<typeof setTimeout> | undefined;
    let pollTimer: ReturnType<typeof setTimeout> | undefined;

    const stop = () => {
      clearTimeout(reconnectTimer);
      clearTimeout(pollTimer);
    };

    const applySnapshot = (snapshot: ReviewJobOut) => {
      setJob(snapshot);
      if (isTerminal(snapshot.status)) {
        terminal = true;
        setConnection("closed");
        stop();
      }
    };

    const startPolling = () => {
      if (cancelled || terminal) return;
      setConnection("polling");
      const tick = async () => {
        if (cancelled || terminal) return;
        try {
          applySnapshot(await fetchReviewJob(id));
          setError(null);
        } catch (err) {
          setError(err instanceof ApiError ? err.message : "轮询进度失败");
        }
        if (!terminal) pollTimer = setTimeout(tick, POLL_INTERVAL_MS);
      };
      void tick();
    };

    const scheduleReconnect = () => {
      if (cancelled || terminal) return;
      attempt += 1;
      if (attempt > SSE_MAX_ATTEMPTS) {
        startPolling();
        return;
      }
      setConnection("reconnecting");
      const delay = Math.min(SSE_BASE_BACKOFF_MS * 2 ** (attempt - 1), SSE_MAX_BACKOFF_MS);
      reconnectTimer = setTimeout(connect, delay);
    };

    function connect() {
      if (cancelled || terminal) return;
      setConnection("live");
      void openReviewJobEvents(
        id,
        {
          onEvent: ({ event, data }) => {
            if (cancelled) return;
            let snapshot: ReviewJobOut & { message?: string };
            try {
              snapshot = JSON.parse(data) as ReviewJobOut & { message?: string };
            } catch {
              return; // 非 JSON 帧（如纯注释）忽略
            }
            if (typeof snapshot.message === "string") setMessage(snapshot.message);
            if (event === "done" || event === "failed") {
              applySnapshot(snapshot); // 终局帧后服务端收线，据事件名即停
              return;
            }
            if (event === "progress") {
              attempt = 0; // 通道健康，退避归零
              applySnapshot(snapshot);
            }
          },
          onClose: scheduleReconnect, // 非终局收线：max-runtime 或掉线，重连补齐
          onError: scheduleReconnect,
        },
        controller.signal,
      );
    }

    // 先取一次快照让界面立刻有数，再开流；快照若已终局就不用连了。
    void fetchReviewJob(id)
      .then((snapshot) => {
        if (!cancelled) applySnapshot(snapshot);
      })
      .catch(() => {
        /* 快照失败不阻断：随后 SSE 首帧会补上当前状态 */
      });
    connect();

    return () => {
      cancelled = true;
      controller.abort();
      stop();
    };

    function resetIdle() {
      setJob(null);
      setConnection("idle");
      setError(null);
      setResumeResult(null);
      setMessage(null);
    }
  }, [jobId, nonce]);

  /** 中断恢复入口：重放无人认领的行；无可重放行时后端 409，如实提示且不重启订阅。 */
  const resume = useCallback(async () => {
    if (jobId == null) return;
    setResumeResult(null);
    try {
      const result = await resumeReviewJob(jobId);
      setResumeResult(result);
      setError(null);
      setNonce((value) => value + 1); // 接回流，继续看进度
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "恢复任务失败");
    }
  }, [jobId]);

  return { job, connection, error, resumeResult, resume, message };
}
