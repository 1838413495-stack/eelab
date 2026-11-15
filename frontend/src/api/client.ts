import { API_BASE_URL } from "@/api/config";
import { ApiError, OK_CODE } from "@/api/envelope";
import type { Envelope } from "@/api/envelope";
import { getToken, useSession } from "@/stores/session";

export type Query = Record<string, string | number | boolean | null | undefined>;

export interface RequestOptions {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  /** 相对 API_BASE_URL 的路径，如 "/reports/18"；也可传以 "/" 开头的完整路径。 */
  path: string;
  query?: Query;
  body?: unknown;
  headers?: Record<string, string>;
  /** 提交、批量导入、导出等重复执行有副作用的接口使用（api-conventions 第 2/9/13 节）。 */
  idempotencyKey?: string;
  signal?: AbortSignal;
  /** 页面卸载前最后一笔保存：fetch 带 keepalive，请求在文档销毁后仍会发完。 */
  keepalive?: boolean;
}

type UnauthenticatedHandler = (error: ApiError) => void;

let unauthenticatedHandler: UnauthenticatedHandler | null = null;

/** 由应用根注册，避免请求层依赖路由器。 */
export function setUnauthenticatedHandler(handler: UnauthenticatedHandler | null) {
  unauthenticatedHandler = handler;
}

export function buildUrl(path: string, query?: Query): string {
  const base = path.startsWith("/") ? `${API_BASE_URL}${path}` : `${API_BASE_URL}/${path}`;
  if (!query) return base;
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value === undefined || value === null || value === "") continue;
    search.set(key, String(value));
  }
  const qs = search.toString();
  return qs ? `${base}?${qs}` : base;
}

/**
 * SSE 用的请求头：与 request() 同样带 Bearer 与 X-Request-ID，但 Accept 是事件流。
 * 之所以单独走 fetch 而不是 EventSource——后者的鉴权只能靠 Cookie 或查询串，
 * 而本系统固定 `Authorization: Bearer`（api-conventions 第 2/8 节），EventSource 发不出这个头。
 */
export function sseRequestHeaders(): Record<string, string> {
  const token = getToken();
  const headers: Record<string, string> = {
    Accept: "text/event-stream",
    "X-Request-ID": clientRequestId(),
  };
  if (token) headers.Authorization = `Bearer ${token}`;
  return headers;
}

function clientRequestId(): string {
  return globalThis.crypto?.randomUUID?.().replace(/-/g, "") ?? fallbackRequestId();
}

function fallbackRequestId(): string {
  return Math.random().toString(16).slice(2, 10).repeat(4).slice(0, 32);
}

/**
 * 唯一的数据出入口：解信封、按 code 分支、注入 Bearer 与 X-Request-ID。
 * 返回值是信封里的 `data`；`details` 只在抛出的 ApiError 上可见。
 */
export async function request<T>(options: RequestOptions): Promise<T> {
  const { method = "GET", path, query, body, headers, idempotencyKey, signal, keepalive } = options;
  const token = getToken();
  const requestHeaders: Record<string, string> = {
    Accept: "application/json",
    "X-Request-ID": clientRequestId(),
    ...headers,
  };
  if (token) requestHeaders.Authorization = `Bearer ${token}`;
  if (body !== undefined) requestHeaders["Content-Type"] = "application/json";
  if (idempotencyKey) requestHeaders["Idempotency-Key"] = idempotencyKey;

  let response: Response;
  try {
    response = await fetch(buildUrl(path, query), {
      method,
      headers: requestHeaders,
      body: body === undefined ? undefined : JSON.stringify(body),
      signal,
      keepalive,
    });
  } catch (cause) {
    if (cause instanceof DOMException && cause.name === "AbortError") throw cause;
    throw new ApiError({
      kind: "network",
      code: "NETWORK_ERROR",
      httpStatus: 0,
      message: "网络请求失败",
      requestId: requestHeaders["X-Request-ID"],
    });
  }

  return parse<T>(response, requestHeaders["X-Request-ID"]);
}

async function parse<T>(response: Response, requestId: string): Promise<T> {
  if (response.status === 204) return undefined as T;

  const requestIdFromHeader = response.headers.get("X-Request-ID") ?? undefined;
  let envelope: Envelope<T> | null = null;
  const text = await response.text();
  if (text) {
    try {
      envelope = JSON.parse(text) as Envelope<T>;
    } catch {
      envelope = null;
    }
  }

  if (!response.ok || (envelope && envelope.code !== OK_CODE)) {
    const error = toApiError(response, envelope, requestIdFromHeader ?? requestId);
    // 401 的三类原因（缺令牌 / 口令错 / 会话过期）都由后端用同一状态码表达，
    // 令牌又没有刷新接口：一律清本地会话，把跳转决定交给应用根。
    if (response.status === 401) {
      useSession.getState().clear();
      unauthenticatedHandler?.(error);
    }
    throw error;
  }
  if (!envelope) {
    throw new ApiError({
      kind: "envelope",
      code: "COMMON_INTERNAL_ERROR",
      httpStatus: response.status,
      message: "响应不是约定的信封结构",
      requestId: requestIdFromHeader ?? requestId,
    });
  }

  return envelope.data;
}

function toApiError(
  response: Response,
  envelope: Envelope<unknown> | null,
  requestId: string,
): ApiError {
  const code = envelope?.code ?? httpFallbackCode(response.status);
  const details = readDetails(envelope?.details);
  return new ApiError({
    kind: response.status === 401 ? "unauthorized" : envelope ? "envelope" : "http",
    code,
    httpStatus: response.status,
    message: envelope?.message ?? response.statusText ?? "请求失败",
    details: envelope?.details,
    requestId: envelope?.request_id ?? requestId,
    retryAfter: retryAfterSeconds(response, details),
  });
}

function httpFallbackCode(status: number): string {
  if (status === 401) return "AUTH_UNAUTHORIZED";
  if (status === 403) return "AUTH_FORBIDDEN";
  if (status === 404) return "COMMON_NOT_FOUND";
  if (status === 429) return "COMMON_RATE_LIMITED";
  if (status >= 500) return "COMMON_INTERNAL_ERROR";
  return `HTTP_${status}`;
}

function readDetails(details: unknown): Record<string, unknown> | null {
  return details && typeof details === "object" ? (details as Record<string, unknown>) : null;
}

/** 第 4 节要求 429 的头与 details 给同一个数，任一处可读即接受。 */
function retryAfterSeconds(response: Response, details: Record<string, unknown> | null) {
  const header = Number(response.headers.get("Retry-After"));
  if (Number.isFinite(header) && header > 0) return header;
  const fromBody = Number(details?.retry_after);
  return Number.isFinite(fromBody) && fromBody > 0 ? fromBody : undefined;
}
