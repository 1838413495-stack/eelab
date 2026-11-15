import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError } from "@/api/envelope";
import { saveReportDraft } from "@/api/modules/reports";
import type { DraftOut, ReportContent } from "@/api/modules/reports";
import { contentSizeProblem } from "@/features/reportContent";

/**
 * #22 切片④：草稿自动保存（docs/student-editor-ia.md 第 4 节、api-conventions 第 13.3 节）。
 *
 * 三道时间闸都按后端参数走：输入防抖 2 s 对齐 `REPORT_DRAFT_MIN_INTERVAL_S`（窗口内保存会 429，
 * 这里按 Retry-After 退避而不是把错误甩给学生）；1 MiB 容量闸先在前端拦，免得白跑一次网络。
 * 页面卸载时用 keepalive 补最后一笔，同时 sessionStorage 留一份缓冲：刷新回来先恢复它，
 * 再重新走一次自动保存——宁可多存一次，也不让学生在断网或崩溃里丢掉刚写的字。
 */

export const DRAFT_DEBOUNCE_MS = 2_000;
/** 429 的 Retry-After 再长也不无限等：超过上限就转成手动重试，指示条不会一直转。 */
const MAX_RETRY_S = 30;

export type AutosaveState =
  | { kind: "idle"; at: string | null }
  | { kind: "pending"; note: string | null }
  | { kind: "saving" }
  | { kind: "saved"; at: string; coalesced: boolean; version: number }
  | { kind: "error"; message: string };

function clockOf(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "--:--";
  return date.toLocaleTimeString("zh-CN", { hour12: false, hour: "2-digit", minute: "2-digit" });
}

/** 指示条文案：文字主、颜色辅（交接 §3.2），状态不靠颜色单独表达。 */
export function autosaveText(state: AutosaveState): string {
  switch (state.kind) {
    case "idle":
      return state.at ? `最近保存 ${clockOf(state.at)}` : "尚未保存";
    case "pending":
      return state.note ?? "有改动待保存…";
    case "saving":
      return "保存中…";
    case "saved":
      return `已自动保存 ${clockOf(state.at)}`;
    case "error":
      return `自动保存失败：${state.message}`;
  }
}

export interface DraftBuffer {
  content: ReportContent;
  saved_at: number;
}

export function draftBufferKey(reportId: number): string {
  return `eelab:draft-buffer:${reportId}`;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/** 刷新前没来得及上云的正文：只认外层对象，结构细拦交给后端自动保存路径。 */
export function readDraftBuffer(reportId: number): DraftBuffer | null {
  try {
    const raw = sessionStorage.getItem(draftBufferKey(reportId));
    if (!raw) return null;
    const parsed = JSON.parse(raw) as unknown;
    if (!isRecord(parsed) || !isRecord(parsed.content)) return null;
    return { content: parsed.content as ReportContent, saved_at: Number(parsed.saved_at) || 0 };
  } catch {
    return null;
  }
}

function writeDraftBuffer(reportId: number, content: ReportContent): void {
  try {
    sessionStorage.setItem(draftBufferKey(reportId), JSON.stringify({ saved_at: Date.now(), content }));
  } catch {
    // 隐私模式或配额用尽：本地兜底存不下，也不能因此停掉自动保存。
  }
}

export function clearDraftBuffer(reportId: number): void {
  try {
    sessionStorage.removeItem(draftBufferKey(reportId));
  } catch {
    // 同上：清不掉缓冲不影响主流程，下次保存成功会再清一次。
  }
}

function idempotencyKeyFor(reportId: number): string {
  const suffix = globalThis.crypto?.randomUUID?.() ?? `${Date.now()}-${Math.random().toString(16).slice(2)}`;
  return `draft-${reportId}-${suffix}`.slice(0, 64);
}

function failureText(error: unknown): string {
  if (!(error instanceof ApiError)) return "网络异常，改动已留在本地，恢复后会自动重试。";
  const details = isRecord(error.details) ? error.details : null;
  if (error.code === "COMMON_VALIDATION_ERROR" && details?.type === "content_too_large") {
    return "正文超过 1 MiB 上限，服务端拒绝保存，请精简或拆成附件。";
  }
  if (error.code === "REPORT_STATE_INVALID") return "报告状态已变化（可能已被提交），当前改动不再保存。";
  if (error.httpStatus === 401) return "登录已过期，请重新登录后再写。";
  return `${error.message}，请稍后重试。`;
}

export interface UseDraftAutosaveOptions {
  reportId: number;
  enabled: boolean;
  /** 详情里的 updated_at：没有新改动时指示条显示"最近保存 <时间>"。 */
  initialSavedAt: string | null;
  /** 从 sessionStorage 恢复出的未上云正文；有值时挂载后自动再存一次。 */
  restoredContent?: ReportContent | null;
  onSaved?: (draft: DraftOut, content: ReportContent) => void;
}

export interface DraftAutosave {
  state: AutosaveState;
  /** 每次正文事务调用一次：写入本地缓冲、重置 2 s 防抖。 */
  schedule: (content: ReportContent) => void;
  /** 立即保存（页面卸载、去提交页前）；返回是否已无待存内容。 */
  flush: () => Promise<boolean>;
  hasPendingChanges: () => boolean;
}

export function useDraftAutosave({
  reportId,
  enabled,
  initialSavedAt,
  restoredContent = null,
  onSaved,
}: UseDraftAutosaveOptions): DraftAutosave {
  const [state, setState] = useState<AutosaveState>(() =>
    restoredContent ? { kind: "pending", note: null } : { kind: "idle", at: initialSavedAt },
  );

  const latest = useRef<ReportContent | null>(restoredContent);
  const dirty = useRef(restoredContent != null);
  const inFlight = useRef(false);
  const mounted = useRef(true);
  const timer = useRef<number | null>(null);
  /** 保存串行化：429 重试、卸载补存与防抖保存不会并发打同一个接口。 */
  const chain = useRef<Promise<boolean>>(Promise.resolve(true));

  const onSavedRef = useRef<UseDraftAutosaveOptions["onSaved"]>(undefined);
  const persistRef = useRef<(keepalive: boolean) => Promise<boolean>>(() => Promise.resolve(true));

  const clearTimer = useCallback(() => {
    if (timer.current !== null) {
      window.clearTimeout(timer.current);
      timer.current = null;
    }
  }, []);

  useEffect(() => {
    onSavedRef.current = onSaved;
  }, [onSaved]);

  const enqueue = useCallback((keepalive = false): Promise<boolean> => {
    const run = chain.current.then(() => persistRef.current(keepalive));
    chain.current = run.catch(() => false);
    return run;
  }, []);

  const persist = useCallback(
    async (keepalive: boolean): Promise<boolean> => {
      if (!enabled) return false;
      const content = latest.current;
      if (!content) {
        dirty.current = false;
        return true;
      }
      const tooLarge = contentSizeProblem(content);
      if (tooLarge) {
        if (mounted.current && !keepalive) setState({ kind: "error", message: tooLarge });
        return false;
      }
      inFlight.current = true;
      if (mounted.current && !keepalive) setState({ kind: "saving" });
      try {
        const draft = await saveReportDraft(reportId, content, {
          idempotencyKey: idempotencyKeyFor(reportId),
          keepalive,
        });
        // 保存期间又敲了字就不能标记为已存：新内容还要再走一轮。
        if (latest.current === content) {
          latest.current = null;
          dirty.current = false;
          clearDraftBuffer(reportId);
        }
        if (mounted.current && !keepalive) {
          setState({ kind: "saved", at: draft.saved_at, coalesced: draft.coalesced, version: draft.version });
        }
        onSavedRef.current?.(draft, content);
        return true;
      } catch (error) {
        if (error instanceof ApiError && error.code === "COMMON_RATE_LIMITED") {
          const wait = Math.min(Math.max(Math.ceil(error.retryAfter ?? 2), 1), MAX_RETRY_S);
          if (mounted.current && !keepalive) {
            setState({ kind: "pending", note: `保存太频繁，${wait} 秒后自动重试` });
          }
          clearTimer();
          timer.current = window.setTimeout(() => {
            void enqueue(false);
          }, wait * 1_000);
          return false;
        }
        if (mounted.current && !keepalive) setState({ kind: "error", message: failureText(error) });
        return false;
      } finally {
        inFlight.current = false;
      }
    },
    [clearTimer, enabled, enqueue, reportId],
  );

  useEffect(() => {
    persistRef.current = persist;
  }, [persist]);

  const schedule = useCallback(
    (content: ReportContent) => {
      if (!enabled) return;
      latest.current = content;
      dirty.current = true;
      writeDraftBuffer(reportId, content);
      const tooLarge = contentSizeProblem(content);
      clearTimer();
      if (tooLarge) {
        setState({ kind: "error", message: tooLarge });
        return;
      }
      setState({ kind: "pending", note: null });
      timer.current = window.setTimeout(() => {
        void enqueue(false);
      }, DRAFT_DEBOUNCE_MS);
    },
    [clearTimer, enabled, enqueue, reportId],
  );

  const flush = useCallback(async (): Promise<boolean> => {
    clearTimer();
    if (!enabled) return false;
    if (latest.current == null) return !dirty.current;
    return enqueue(false);
  }, [clearTimer, enabled, enqueue]);

  const hasPendingChanges = useCallback(() => dirty.current || inFlight.current, []);

  // 恢复出的正文没有事务触发：挂载后按同一段防抖补存一次。
  useEffect(() => {
    if (!restoredContent || !enabled) return undefined;
    timer.current = window.setTimeout(() => {
      void enqueue(false);
    }, DRAFT_DEBOUNCE_MS);
    return clearTimer;
  }, [restoredContent, enabled, enqueue, clearTimer]);

  useEffect(() => {
    const onBeforeUnload = (event: BeforeUnloadEvent) => {
      if (!dirty.current) return;
      event.preventDefault();
      event.returnValue = "";
    };
    const onPageHide = () => {
      if (!dirty.current || latest.current == null) return;
      void enqueue(true);
    };
    window.addEventListener("beforeunload", onBeforeUnload);
    window.addEventListener("pagehide", onPageHide);
    return () => {
      window.removeEventListener("beforeunload", onBeforeUnload);
      window.removeEventListener("pagehide", onPageHide);
    };
  }, [enqueue]);

  // SPA 路由切换不会触发 pagehide：卸载时用普通请求补最后一笔。
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      clearTimer();
      if (dirty.current) void enqueue(false);
    };
  }, [clearTimer, enqueue]);

  return { state, schedule, flush, hasPendingChanges };
}
