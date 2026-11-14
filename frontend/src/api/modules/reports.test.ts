import { afterAll, afterEach, beforeAll, describe, expect, it } from "vitest";
import { http } from "msw";
import { setupServer } from "msw/node";
import { API_BASE_URL } from "@/api/config";
import {
  canEditReport,
  canSubmitReport,
  canWithdrawReport,
  fetchReportDetail,
  fetchReportVersion,
  listReportVersions,
  rollbackReport,
  saveReportDraft,
  submitReport,
  withdrawReport,
} from "@/api/modules/reports";
import type { ReportStatus } from "@/api/modules/reports";
import { ok } from "@/mocks/envelope";
import { useSession } from "@/stores/session";
import type { Identity } from "@/stores/session";

const IDENTITY: Identity = {
  user_id: 1001,
  name: "张三",
  role: "STUDENT",
  class_ids: [],
  course_ids: [],
};

const server = setupServer();

beforeAll(() => {
  server.listen({ onUnhandledRequest: "error" });
  useSession.getState().setSession("tok-1", IDENTITY);
});
afterEach(() => server.resetHandlers());
afterAll(() => {
  useSession.getState().clear();
  server.close();
});

type Captured = { method?: string; body?: unknown; idempotency?: string | null; url?: string };

function captureSlot() {
  return {} as Captured;
}

describe("reports 网络契约", () => {
  it("fetchReportDetail 走 GET /reports/{id}", async () => {
    const seen = captureSlot();
    server.use(
      http.get(`${API_BASE_URL}/reports/18`, ({ request: req }) => {
        seen.method = req.method;
        seen.url = req.url;
        return ok({ id: 18, status: "DRAFT", content: { sections: {} } });
      }),
    );
    const detail = await fetchReportDetail(18);
    expect(seen.method).toBe("GET");
    expect(seen.url).toBe(`${API_BASE_URL}/reports/18`);
    expect(detail).toMatchObject({ id: 18, status: "DRAFT" });
  });

  it("saveReportDraft 走 PATCH、带正文对象与幂等键，解出 coalesced/version", async () => {
    const seen = captureSlot();
    server.use(
      http.patch(`${API_BASE_URL}/reports/18/draft`, async ({ request: req }) => {
        seen.method = req.method;
        seen.body = await req.json();
        seen.idempotency = req.headers.get("Idempotency-Key");
        return ok({ report_id: 18, version: 7, coalesced: true, status: "DRAFT", saved_at: "t" });
      }),
    );
    const draft = await saveReportDraft(18, { sections: { a: 1 } }, { idempotencyKey: "idem-1" });
    expect(seen.method).toBe("PATCH");
    expect(seen.body).toEqual({ content: { sections: { a: 1 } } });
    expect(seen.idempotency).toBe("idem-1");
    expect(draft).toMatchObject({ version: 7, coalesced: true });
  });

  it("submitReport 走 POST /submit 且必带 Idempotency-Key", async () => {
    const seen = captureSlot();
    server.use(
      http.post(`${API_BASE_URL}/reports/18/submit`, ({ request: req }) => {
        seen.idempotency = req.headers.get("Idempotency-Key");
        return ok({ id: 18, status: "SUBMITTED", content: {}, anomalies: [] });
      }),
    );
    await submitReport(18, "sub-1");
    expect(seen.idempotency).toBe("sub-1");
  });

  it("withdraw / rollback 命中各自路径，rollback 传 to_version", async () => {
    const seen = captureSlot();
    server.use(
      http.post(`${API_BASE_URL}/reports/18/withdraw`, () => ok({ id: 18, status: "WITHDRAWN" })),
      http.post(`${API_BASE_URL}/reports/18/rollback`, async ({ request: req }) => {
        seen.body = await req.json();
        return ok({ id: 18, status: "DRAFT" });
      }),
    );
    await withdrawReport(18);
    await rollbackReport(18, 5);
    expect(seen.body).toEqual({ to_version: 5 });
  });

  it("listReportVersions 透传分页参数，取单版详情命中版本路径", async () => {
    const seen = captureSlot();
    server.use(
      http.get(`${API_BASE_URL}/reports/18/versions`, ({ request: req }) => {
        seen.url = req.url;
        return ok({ items: [], total: 0, page: 1, page_size: 20 });
      }),
      http.get(`${API_BASE_URL}/reports/18/versions/5`, () =>
        ok({ id: 5, version: 5, kind: "SUBMISSION", content: {} }),
      ),
    );
    await listReportVersions(18, { page: 2, page_size: 10 });
    expect(seen.url).toBe(`${API_BASE_URL}/reports/18/versions?page=2&page_size=10`);
    await expect(fetchReportVersion(18, 5)).resolves.toMatchObject({ version: 5 });
  });
});

describe("学生侧状态机接线（api-conventions 第 13.1 节 STUDENT 子集）", () => {
  const editable: ReportStatus[] = ["DRAFT", "RETURNED", "WITHDRAWN"];
  const locked: ReportStatus[] = [
    "SUBMITTED",
    "PARSING",
    "AWAITING_REVIEW",
    "CONFIRMED",
    "PUBLISHED",
  ];

  it("可编辑 = DRAFT/RETURNED/WITHDRAWN", () => {
    expect(editable.every(canEditReport)).toBe(true);
    expect(locked.some(canEditReport)).toBe(false);
  });

  it("可提交集合与可编辑一致", () => {
    expect(editable.every(canSubmitReport)).toBe(true);
    expect(canSubmitReport("PARSING")).toBe(false);
  });

  it("可撤回仅 DRAFT/RETURNED；SUBMITTED 已进管线、WITHDRAWN 无需再撤", () => {
    const withdrawable: ReportStatus[] = ["DRAFT", "RETURNED"];
    expect(withdrawable.every(canWithdrawReport)).toBe(true);
    expect(canWithdrawReport("SUBMITTED")).toBe(false);
    expect(canWithdrawReport("WITHDRAWN")).toBe(false);
  });
});
