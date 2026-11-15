import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { http } from "msw";
import { setupServer } from "msw/node";
import { API_BASE_URL } from "@/api/config";
import {
  confirmReport,
  fetchImportBatch,
  importReports,
  listReportAnomalies,
  listRosterGaps,
  resolveReportAnomaly,
  returnReport,
} from "@/api/modules/reports";
import { ok } from "@/mocks/envelope";
import { useSession } from "@/stores/session";

const server = setupServer();

beforeAll(() => {
  server.listen({ onUnhandledRequest: "error" });
  useSession.getState().setSession("tok-teacher", {
    user_id: 2001,
    name: "演示教师",
    role: "TEACHER",
    class_ids: [1],
    course_ids: [7],
  });
});
afterAll(() => {
  useSession.getState().clear();
  server.close();
});

describe("提交管理台的请求口径（#28）", () => {
  it("导入走 POST /reports/import，按幂等键重放", async () => {
    let seen: { key: string | null; body: unknown } | null = null;
    server.use(
      http.post(`${API_BASE_URL}/reports/import`, async ({ request }) => {
        seen = {
          key: request.headers.get("Idempotency-Key"),
          body: await request.json(),
        };
        return ok({
          batch_id: 9,
          experiment_id: 5,
          total: 1,
          created: 1,
          failed: 0,
          failed_items: [],
          replayed: false,
        });
      }),
    );
    const result = await importReports(
      5,
      [{ student_no: "20260001", file_id: 33 }],
      { idempotencyKey: "import-1" },
    );
    expect(seen).toEqual({
      key: "import-1",
      body: { experiment_id: 5, items: [{ student_no: "20260001", file_id: 33 }] },
    });
    expect(result.created).toBe(1);
  });

  it("批次详情带逐条结果", async () => {
    server.use(
      http.get(`${API_BASE_URL}/reports/import/batches/9`, () =>
        ok({
          id: 9,
          experiment_id: 5,
          imported_by: 2001,
          total: 1,
          created: 0,
          failed: 1,
          idempotency_key: null,
          created_at: "2026-11-15T10:00:00.000Z",
          items: [
            {
              id: 1,
              student_no: "20260002",
              file_id: 34,
              student_id: null,
              report_id: null,
              outcome: "FAILED",
              error_code: "REPORT_IMPORT_STUDENT_UNKNOWN",
              reason: "学号不在名单里",
            },
          ],
        }),
      ),
    );
    const batch = await fetchImportBatch(9);
    expect(batch.items[0].reason).toBe("学号不在名单里");
  });

  it("异常查询把过滤条件放进 query，处理备注进 body", async () => {
    let query = "";
    let body: unknown = null;
    server.use(
      http.get(`${API_BASE_URL}/reports/anomalies`, ({ request }) => {
        query = new URL(request.url).search;
        return ok({ items: [], total: 0, page: 1, page_size: 20 });
      }),
      http.post(`${API_BASE_URL}/reports/anomalies/77/resolve`, async ({ request }) => {
        body = await request.json();
        return ok({ id: 77, status: "RESOLVED" });
      }),
    );
    await listReportAnomalies({ status: "OPEN", experiment_id: 5 });
    await resolveReportAnomaly(77, "已核对");
    expect(query).toContain("status=OPEN");
    expect(query).toContain("experiment_id=5");
    expect(body).toEqual({ note: "已核对" });
  });

  it("未提交名单按实验现算", async () => {
    let query = "";
    server.use(
      http.get(`${API_BASE_URL}/reports/roster-gaps`, ({ request }) => {
        query = new URL(request.url).search;
        return ok({ items: [], total: 0, page: 1, page_size: 20 });
      }),
    );
    await listRosterGaps(5);
    expect(query).toContain("experiment_id=5");
  });

  it("退回带理由，确认不带 body", async () => {
    let returned: unknown = null;
    let confirmed = false;
    server.use(
      http.post(`${API_BASE_URL}/reports/18/return`, async ({ request }) => {
        returned = await request.json();
        return ok({ id: 18, status: "RETURNED" });
      }),
      http.post(`${API_BASE_URL}/reports/18/confirm`, () => {
        confirmed = true;
        return ok({ id: 18, status: "CONFIRMED" });
      }),
    );
    await returnReport(18, "数据缺失");
    await confirmReport(18);
    expect(returned).toEqual({ note: "数据缺失" });
    expect(confirmed).toBe(true);
  });
});
