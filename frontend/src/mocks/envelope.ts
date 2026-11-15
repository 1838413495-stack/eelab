import { HttpResponse } from "msw";
import type { Envelope } from "@/api/envelope";

function requestId(): string {
  return `mock${Math.random().toString(16).slice(2, 12).padEnd(10, "0")}`;
}

/** 假数据也必须走信封：请求层测的是解析与分支，不是"mock 恰好长得像响应"。 */
export function ok<T>(data: T, status = 200) {
  const body: Envelope<T> = { code: "OK", message: "success", data, request_id: requestId() };
  return HttpResponse.json(body, { status });
}

export function fail(
  status: number,
  code: string,
  message: string,
  details?: Record<string, unknown>,
  init?: { headers?: Record<string, string> },
) {
  const body: Envelope<null> = {
    code,
    message,
    data: null,
    details,
    request_id: requestId(),
  };
  return HttpResponse.json(body, { status, headers: init?.headers });
}

export function noContent() {
  return new HttpResponse(null, { status: 204 });
}
