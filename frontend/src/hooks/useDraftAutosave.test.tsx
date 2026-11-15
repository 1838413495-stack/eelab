// @vitest-environment jsdom
import { act, cleanup, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "@/api/envelope";
import { saveReportDraft } from "@/api/modules/reports";
import type { DraftOut, ReportContent } from "@/api/modules/reports";
import {
  DRAFT_DEBOUNCE_MS,
  clearDraftBuffer,
  draftBufferKey,
  readDraftBuffer,
  useDraftAutosave,
} from "@/hooks/useDraftAutosave";

/**
 * #22 切片④的保存闸测试：真 hook + 假定时器，只替掉网络函数。
 *
 * 要验的不是"setTimeout 会不会响"，而是三道闸的先后：防抖窗口内不发请求、
 * 429 按 Retry-After 自己退避、超容量一次都不发、卸载/刷新时内容不丢。
 */

vi.mock("@/api/modules/reports", async (importOriginal) => {
  const actual = (await importOriginal()) as Record<string, unknown>;
  return { ...actual, saveReportDraft: vi.fn() };
});

const CONTENT: ReportContent = {
  sections: { purpose: { blocks: [{ block_id: "b1", kind: "TEXT", text: "验证增益。" }] } },
};

function draft(overrides: Partial<DraftOut> = {}): DraftOut {
  return {
    report_id: 7,
    version: 3,
    saved_at: "2026-11-15T10:32:00.000Z",
    coalesced: true,
    status: "DRAFT",
    ...overrides,
  };
}

function hook(extra: { enabled?: boolean; restoredContent?: ReportContent | null } = {}) {
  return renderHook(() =>
    useDraftAutosave({
      reportId: 7,
      enabled: extra.enabled ?? true,
      initialSavedAt: "2026-11-15T10:00:00.000Z",
      restoredContent: extra.restoredContent ?? null,
    }),
  );
}

beforeEach(() => {
  vi.useFakeTimers();
  vi.mocked(saveReportDraft).mockReset();
  sessionStorage.clear();
});

afterEach(() => {
  // 本仓库 vitest 未开 globals，RTL 不会自动清理：不卸载的话 beforeunload 监听会串到下一例。
  cleanup();
  vi.useRealTimers();
  sessionStorage.clear();
});

describe("防抖与保存结果", () => {
  it("停手 2 秒才发请求，成功后指示条给时间并清掉本地缓冲", async () => {
    vi.mocked(saveReportDraft).mockResolvedValue(draft());
    const { result } = hook();
    expect(result.current.state).toEqual({ kind: "idle", at: "2026-11-15T10:00:00.000Z" });

    act(() => result.current.schedule(CONTENT));
    expect(result.current.state.kind).toBe("pending");
    expect(readDraftBuffer(7)?.content).toEqual(CONTENT);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(DRAFT_DEBOUNCE_MS - 1);
    });
    expect(saveReportDraft).not.toHaveBeenCalled();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1);
    });
    expect(saveReportDraft).toHaveBeenCalledTimes(1);
    expect(saveReportDraft).toHaveBeenCalledWith(7, CONTENT, expect.objectContaining({ keepalive: false }));
    expect(result.current.state).toMatchObject({ kind: "saved", version: 3, coalesced: true });
    expect(sessionStorage.getItem(draftBufferKey(7))).toBeNull();
  });

  it("窗口内继续输入会重置防抖，最终只发一次且带最新正文", async () => {
    vi.mocked(saveReportDraft).mockResolvedValue(draft());
    const { result } = hook();
    const next: ReportContent = { sections: { purpose: { blocks: [{ block_id: "b1", kind: "TEXT", text: "改过的。" }] } } };

    act(() => result.current.schedule(CONTENT));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1_500);
    });
    act(() => result.current.schedule(next));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1_900);
    });
    expect(saveReportDraft).not.toHaveBeenCalled();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(100);
    });
    expect(saveReportDraft).toHaveBeenCalledTimes(1);
    expect(saveReportDraft).toHaveBeenCalledWith(7, next, expect.anything());
  });

  it("429 按 Retry-After 自己退避，不把错误甩给学生", async () => {
    vi.mocked(saveReportDraft)
      .mockRejectedValueOnce(
        new ApiError({
          kind: "envelope",
          code: "COMMON_RATE_LIMITED",
          httpStatus: 429,
          message: "保存太频繁",
          retryAfter: 5,
        }),
      )
      .mockResolvedValue(draft());
    const { result } = hook();

    act(() => result.current.schedule(CONTENT));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(DRAFT_DEBOUNCE_MS);
    });
    expect(saveReportDraft).toHaveBeenCalledTimes(1);
    expect(result.current.state).toMatchObject({ kind: "pending", note: expect.stringContaining("5 秒") });

    await act(async () => {
      await vi.advanceTimersByTimeAsync(4_999);
    });
    expect(saveReportDraft).toHaveBeenCalledTimes(1);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1);
    });
    expect(saveReportDraft).toHaveBeenCalledTimes(2);
    expect(result.current.state.kind).toBe("saved");
  });

  it("网络失败留错误态与本地缓冲，重试成功后恢复已保存", async () => {
    vi.mocked(saveReportDraft)
      .mockRejectedValueOnce(new ApiError({ kind: "network", code: "NETWORK_ERROR", httpStatus: 0, message: "网络请求失败" }))
      .mockResolvedValue(draft());
    const { result } = hook();

    act(() => result.current.schedule(CONTENT));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(DRAFT_DEBOUNCE_MS);
    });
    expect(result.current.state.kind).toBe("error");
    expect(result.current.hasPendingChanges()).toBe(true);
    expect(readDraftBuffer(7)?.content).toEqual(CONTENT);

    let saved = false;
    await act(async () => {
      saved = await result.current.flush();
    });
    expect(saved).toBe(true);
    expect(result.current.state.kind).toBe("saved");
    expect(result.current.hasPendingChanges()).toBe(false);
  });
});

describe("容量与卸载", () => {
  it("超过 1 MiB 一次请求都不发，指示条说清上限", () => {
    const huge: ReportContent = {
      sections: { purpose: { blocks: [{ block_id: "b1", kind: "TEXT", text: "x".repeat(1_100_000) }] } },
    };
    const { result } = hook();
    act(() => result.current.schedule(huge));

    expect(saveReportDraft).not.toHaveBeenCalled();
    expect(result.current.state).toMatchObject({ kind: "error", message: expect.stringContaining("字节上限") });
    // 超限的正文也要留在本地：改到上限以下还能接着存。
    expect(readDraftBuffer(7)?.content).toEqual(huge);
  });

  it("有未保存改动时离开页面会被拦下；存完不再拦", async () => {
    vi.mocked(saveReportDraft).mockResolvedValue(draft());
    const { result } = hook();
    act(() => result.current.schedule(CONTENT));

    const dirtyEvent = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(dirtyEvent);
    expect(dirtyEvent.defaultPrevented).toBe(true);

    let saved = false;
    await act(async () => {
      saved = await result.current.flush();
    });
    expect(saved).toBe(true);
    expect(result.current.state.kind).toBe("saved");
    expect(result.current.hasPendingChanges()).toBe(false);
    const cleanEvent = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(cleanEvent);
    expect(cleanEvent.defaultPrevented).toBe(false);
  });

  it("卸载时补存最后一笔（keepalive 由页面卸载路径负责）", async () => {
    vi.mocked(saveReportDraft).mockResolvedValue(draft());
    const { result, unmount } = hook();
    act(() => result.current.schedule(CONTENT));
    unmount();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });
    expect(saveReportDraft).toHaveBeenCalledTimes(1);
    clearDraftBuffer(7);
  });
});

describe("刷新恢复", () => {
  it("挂载时带着恢复正文就按同一段防抖补存，并显示待保存而不是已保存", async () => {
    vi.mocked(saveReportDraft).mockResolvedValue(draft());
    const { result } = hook({ restoredContent: CONTENT });

    expect(result.current.state).toEqual({ kind: "pending", note: null });
    expect(result.current.hasPendingChanges()).toBe(true);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(DRAFT_DEBOUNCE_MS);
    });
    expect(saveReportDraft).toHaveBeenCalledTimes(1);
    expect(result.current.state.kind).toBe("saved");
  });

  it("只读态不排保存，也不写本地缓冲", async () => {
    const { result } = hook({ enabled: false });
    act(() => result.current.schedule(CONTENT));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(DRAFT_DEBOUNCE_MS * 2);
    });
    expect(saveReportDraft).not.toHaveBeenCalled();
    expect(sessionStorage.getItem(draftBufferKey(7))).toBeNull();
  });
});
