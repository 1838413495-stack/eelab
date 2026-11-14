/**
 * 传输信封与错误对象。
 *
 * 形状由 docs/api-conventions.md 第 3 节冻结；业务模型一律用
 * src/api/types/openapi.d.ts 里生成的 components["schemas"]，此处不重复定义。
 */
export interface Envelope<T> {
  code: string;
  message: string;
  data: T;
  request_id: string;
  details?: unknown;
}

export const OK_CODE = "OK";

/** 后端未产出 message 之外的稳定文案契约，展示用文本一律取自这里。 */
const CODE_HINTS: Record<string, string> = {
  COMMON_VALIDATION_ERROR: "请求参数有误，请检查填写内容",
  COMMON_NOT_FOUND: "请求的内容不存在",
  COMMON_RATE_LIMITED: "操作太频繁，请稍后再试",
  COMMON_INTERNAL_ERROR: "服务暂时不可用，请稍后重试",
  COMMON_SERVICE_UNAVAILABLE: "服务正在启动或依赖不可用",
  AUTH_FORBIDDEN: "没有该操作的权限",
  USER_DISABLED: "账号已停用，请联系管理员",
};

export type ApiErrorKind = "http" | "network" | "envelope" | "unauthorized";

export class ApiError extends Error {
  readonly kind: ApiErrorKind;
  readonly code: string;
  readonly httpStatus: number;
  readonly details?: unknown;
  readonly requestId?: string;
  readonly retryAfter?: number;

  constructor(input: {
    kind: ApiErrorKind;
    code: string;
    httpStatus: number;
    message: string;
    details?: unknown;
    requestId?: string;
    retryAfter?: number;
  }) {
    super(input.message);
    this.name = "ApiError";
    this.kind = input.kind;
    this.code = input.code;
    this.httpStatus = input.httpStatus;
    this.details = input.details;
    this.requestId = input.requestId;
    this.retryAfter = input.retryAfter;
  }
}

/** 分支只允许看 code 与 httpStatus，文案用于展示。 */
export function apiErrorHint(error: unknown): string {
  if (!(error instanceof ApiError)) return "发生未知错误";
  if (error.kind === "network") return "无法连接服务器，请确认后端已启动";
  const known = CODE_HINTS[error.code];
  if (known) return known;
  return error.message || `请求失败（${error.code}）`;
}

export function isRetryable(error: unknown): boolean {
  if (!(error instanceof ApiError)) return false;
  return error.kind === "network" || error.httpStatus >= 500;
}
