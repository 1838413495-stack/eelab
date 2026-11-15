import { describe, expect, it } from "vitest";
import { ApiError } from "@/api/envelope";
import type { ReportDetailOut } from "@/api/modules/reports";
import { PARSE_POLL_MS, parsePollDelay } from "@/hooks/useReportParseProgress";

const detail = (status: ReportDetailOut["status"]) => ({ status }) as ReportDetailOut;

const apiError = (httpStatus: number) =>
  new ApiError({ kind: "http", code: "X", httpStatus, message: "x" });

describe("parsePollDelay（#32 解析轮询节奏）", () => {
  it("SUBMITTED/PARSING 期间持续轮询", () => {
    expect(parsePollDelay(detail("SUBMITTED"), null)).toBe(PARSE_POLL_MS);
    expect(parsePollDelay(detail("PARSING"), null)).toBe(PARSE_POLL_MS);
  });

  it("终局即停，不空转", () => {
    expect(parsePollDelay(detail("AWAITING_REVIEW"), null)).toBe(false);
    expect(parsePollDelay(detail("RETURNED"), null)).toBe(false);
    expect(parsePollDelay(detail("PUBLISHED"), null)).toBe(false);
  });

  it("首帧落地前保持轮询", () => {
    expect(parsePollDelay(undefined, null)).toBe(PARSE_POLL_MS);
  });

  it("网络错误不停：下一 tick 即断线恢复", () => {
    const network = new ApiError({ kind: "network", code: "NETWORK_ERROR", httpStatus: 0, message: "x" });
    expect(parsePollDelay(undefined, network)).toBe(PARSE_POLL_MS);
    expect(parsePollDelay(detail("PARSING"), network)).toBe(PARSE_POLL_MS);
  });

  it("403/404 停止：权限与不存在重试无意义", () => {
    expect(parsePollDelay(undefined, apiError(403))).toBe(false);
    expect(parsePollDelay(undefined, apiError(404))).toBe(false);
  });
});
