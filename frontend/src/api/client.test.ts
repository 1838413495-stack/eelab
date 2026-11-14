import { afterAll, afterEach, beforeAll, describe, expect, it } from "vitest";
import { http } from "msw";
import { setupServer } from "msw/node";
import { API_BASE_URL } from "@/api/config";
import { buildUrl, request, setUnauthenticatedHandler } from "@/api/client";
import { ApiError } from "@/api/envelope";
import { fail, noContent, ok } from "@/mocks/envelope";
import { useSession } from "@/stores/session";
import type { Identity } from "@/stores/session";

const IDENTITY: Identity = {
  user_id: 1,
  name: "测试账号",
  role: "ADMIN",
  class_ids: [],
  course_ids: [],
};

const server = setupServer();

async function rejection(promise: Promise<unknown>): Promise<ApiError> {
  return promise.then(
    () => {
      throw new Error("期望请求失败，但它成功了");
    },
    (error) => error as ApiError,
  );
}

beforeAll(() => server.listen({ onUnhandledRequest: "error" }));
afterEach(() => {
  server.resetHandlers();
  useSession.getState().clear();
  setUnauthenticatedHandler(null);
});
afterAll(() => server.close());

describe("request", () => {
  it("注入 Bearer 与 X-Request-ID，只把信封里的 data 交出去", async () => {
    let authHeader: string | null = null;
    let requestId: string | null = null;
    server.use(
      http.get(`${API_BASE_URL}/meta`, ({ request: req }) => {
        authHeader = req.headers.get("Authorization");
        requestId = req.headers.get("X-Request-ID");
        return ok({ app: "eelab" });
      }),
    );
    useSession.getState().setSession("tok-1", IDENTITY);

    await expect(request<{ app: string }>({ path: "/meta" })).resolves.toEqual({ app: "eelab" });
    expect(authHeader).toBe("Bearer tok-1");
    expect(requestId).toMatch(/^[0-9a-f]{32}$/);
  });

  it("业务冲突按 code 抛出，details 与文案原样保留", async () => {
    server.use(
      http.post(`${API_BASE_URL}/reports/18/submit`, () =>
        fail(409, "REPORT_ALREADY_SUBMITTED", "该报告已提交，如需修改请先撤回", {
          report_id: 18,
          status: "SUBMITTED",
        }),
      ),
    );

    const error = await rejection(request({ method: "POST", path: "/reports/18/submit" }));
    expect(error).toBeInstanceOf(ApiError);
    expect(error.code).toBe("REPORT_ALREADY_SUBMITTED");
    expect(error.httpStatus).toBe(409);
    expect(error.details).toEqual({ report_id: 18, status: "SUBMITTED" });
    expect(error.message).toBe("该报告已提交，如需修改请先撤回");
  });

  it("401 先清本地会话，再交给应用根决定跳转", async () => {
    const seen: ApiError[] = [];
    setUnauthenticatedHandler((error) => seen.push(error));
    useSession.getState().setSession("tok-expired", IDENTITY);
    server.use(
      http.get(`${API_BASE_URL}/auth/me`, () => fail(401, "AUTH_SESSION_EXPIRED", "会话已过期")),
    );

    await expect(request({ path: "/auth/me" })).rejects.toBeInstanceOf(ApiError);
    expect(useSession.getState().token).toBeNull();
    expect(seen).toHaveLength(1);
    expect(seen[0].kind).toBe("unauthorized");
  });

  it("429 的等待秒数从头或 details 任一处都能读到", async () => {
    server.use(
      http.patch(`${API_BASE_URL}/reports/18/draft`, () => {
        const body = { code: "COMMON_RATE_LIMITED", message: "保存太快", data: null, details: { retry_after: 2 }, request_id: "r-2" };
        return Response.json(body, { status: 429, headers: { "Retry-After": "2" } });
      }),
    );

    const error = await rejection(
      request({ method: "PATCH", path: "/reports/18/draft", body: {} }),
    );
    expect(error.retryAfter).toBe(2);
  });

  it("没有信封的响应体报契约错误，而不是把 HTML 当数据", async () => {
    server.use(
      http.get(`${API_BASE_URL}/meta`, () => new Response("<html>502</html>", { status: 502 })),
    );

    const error = await rejection(request({ path: "/meta" }));
    expect(error.code).toBe("COMMON_INTERNAL_ERROR");
    expect(error.httpStatus).toBe(502);
  });

  it("204 返回 undefined，不假装解析过信封", async () => {
    server.use(http.post(`${API_BASE_URL}/auth/logout`, () => noContent()));
    await expect(request({ method: "POST", path: "/auth/logout" })).resolves.toBeUndefined();
  });
});

describe("buildUrl", () => {
  it("丢掉空值参数，保留 0 与 false", () => {
    const url = buildUrl("/reports", {
      status: "SUBMITTED",
      page: 2,
      has_anomaly: false,
      experiment_id: undefined,
      keyword: "",
    });
    expect(url).toBe(`${API_BASE_URL}/reports?status=SUBMITTED&page=2&has_anomaly=false`);
  });
});
