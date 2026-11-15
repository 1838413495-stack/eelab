import { API_BASE_URL } from "@/api/config";
import { ApiError, OK_CODE } from "@/api/envelope";
import type { Envelope } from "@/api/envelope";
import { request } from "@/api/client";
import { getToken } from "@/stores/session";
import type { components } from "@/api/types/openapi";

/**
 * 文件服务（#8）的客户端：三步上传 + 签名地址。
 *
 * 关键口径（docs/api-conventions.md 第 7 节）：
 * - `POST /files/uploads` 返回的是**怎么做**（DIRECT 预签名 / PROXY 走本服务），
 *   `headers` 必须逐字发出——预签名把 Content-Type 算进签名，少一个字符就是签名不匹配。
 * - PROXY 的 `url` 是本服务的相对路径，要打带鉴权头的同一套接口；DIRECT 的地址不含鉴权语义，
 *   多带一个 Authorization 反而可能被存储拒绝，所以按地址形态决定要不要加 Bearer。
 * - 没有 `GET /files/{id}` 元数据端点：元数据只在上传响应与签名地址响应里出现。
 */

export type FileCategory = components["schemas"]["FileCategory"];
export type FileOut = components["schemas"]["FileOut"];
export type UploadPlanOut = components["schemas"]["UploadPlanOut"];
export type SignedUrlOut = components["schemas"]["SignedUrlOut"];

/** 报告内容块的两种上传口径：图片走 IMAGE，附件走 MATERIAL（#35 第 2 节的产品规则）。 */
export type ReportUploadKind = "image" | "attachment";

/** 报告侧单文件上限：类别白名单更宽时也以这里为准（10 MiB）。 */
export const REPORT_UPLOAD_MAX_BYTES = 10 * 1024 * 1024;

/**
 * 与后端 `CATEGORY_POLICY` 同集合的类型白名单。
 *
 * 前端照抄后端而不是照抄产品文档：承诺一个后端必拒的类型，学生只会得到"上传失败"而不知道原因。
 * 差异（#35 写了 svg 与 csv，后端 IMAGE 不收 svg、MATERIAL 不收 csv）记在交付说明里交后端裁定。
 */
interface ReportUploadPolicy {
  category: FileCategory;
  contentTypes: readonly string[];
  extensions: readonly string[];
  label: string;
}

export const REPORT_UPLOAD_POLICY: Record<ReportUploadKind, ReportUploadPolicy> = {
  image: {
    category: "IMAGE",
    contentTypes: ["image/png", "image/jpeg", "image/webp", "image/gif"],
    extensions: ["png", "jpg", "jpeg", "webp", "gif"],
    label: "图片",
  },
  attachment: {
    category: "MATERIAL",
    contentTypes: [
      "application/pdf",
      "application/zip",
      "application/msword",
      "application/vnd.ms-excel",
      "application/vnd.ms-powerpoint",
      "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
      "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
      "application/vnd.openxmlformats-officedocument.presentationml.presentation",
      "text/plain",
    ],
    extensions: ["pdf", "zip", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "txt"],
    label: "附件",
  },
};

/**
 * 教师导入用的报告原件（#28）：后端 REPORT 类别，与正文附件不是同一白名单，
 * 上限 80 MiB；PDF/DOC/DOCX/TXT 之外的类型后端必拒，前端先拦。
 */
const REPORT_ORIGINAL_POLICY = {
  category: "REPORT" as const,
  contentTypes: [
    "application/pdf",
    "application/msword",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "text/plain",
  ],
  extensions: ["pdf", "doc", "docx", "txt"],
  label: "报告原件",
};

export const REPORT_ORIGINAL_MAX_BYTES = 80 * 1024 * 1024;

/** 扩展名 → 标准 MIME：浏览器给不出类型时按它补齐，避免把 octet-stream 发到后端被拒。 */
const MIME_BY_EXTENSION: Record<string, string> = {
  png: "image/png",
  jpg: "image/jpeg",
  jpeg: "image/jpeg",
  webp: "image/webp",
  gif: "image/gif",
  pdf: "application/pdf",
  zip: "application/zip",
  doc: "application/msword",
  docx: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  xls: "application/vnd.ms-excel",
  xlsx: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
  ppt: "application/vnd.ms-powerpoint",
  pptx: "application/vnd.openxmlformats-officedocument.presentationml.presentation",
  txt: "text/plain",
};

function extensionOf(name: string): string {
  const dot = name.lastIndexOf(".");
  return dot < 0 ? "" : name.slice(dot + 1).toLowerCase();
}

/**
 * 上传前的本地预检：格式与容量失败都不该发出去（后端也会拒，但那时学生看到的是网络往返）。
 * 返回错误文案或 null；文案沿用 #35 第 2 节模板，类型清单取本服务的真实白名单。
 */
export function uploadRejection(kind: ReportUploadKind, file: File): string | null {
  return rejectionFor(REPORT_UPLOAD_POLICY[kind], REPORT_UPLOAD_MAX_BYTES, file);
}

/** 报告原件的本地预检；上限与类别白名单同后端 REPORT 类别。 */
export function reportOriginalRejection(file: File): string | null {
  return rejectionFor(REPORT_ORIGINAL_POLICY, REPORT_ORIGINAL_MAX_BYTES, file);
}

function rejectionFor(policy: ReportUploadPolicy, maxBytes: number, file: File): string | null {
  const extension = extensionOf(file.name);
  const recognized = policy.contentTypes.includes(file.type) || policy.extensions.includes(extension);
  if (!recognized) {
    const shown = extension ? `.${extension}` : "（无扩展名）";
    return `不支持的格式 ${shown}（${policy.label}仅接受 ${policy.extensions.join(" / ")}）。`;
  }
  if (file.size > maxBytes) {
    return `文件 ${formatMegabytes(file.size)}，超过 ${formatMegabytes(maxBytes)} 上限。`;
  }
  if (file.size === 0) return `${policy.label}是空文件，重新选一个再上传。`;
  return null;
}

function contentTypeFor(policy: ReportUploadPolicy, file: File): string {
  if (policy.contentTypes.includes(file.type)) return file.type;
  const inferred = MIME_BY_EXTENSION[extensionOf(file.name)];
  return inferred && policy.contentTypes.includes(inferred) ? inferred : "application/octet-stream";
}

function formatMegabytes(bytes: number): string {
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function createUpload(payload: {
  name: string;
  content_type: string;
  size_bytes: number;
  category: FileCategory;
  visibility?: "PRIVATE" | "CLASS" | "PUBLIC";
  class_id?: number | null;
}): Promise<UploadPlanOut> {
  return request<UploadPlanOut>({ method: "POST", path: "/files/uploads", body: payload });
}

/** DIRECT 模式上传完字节后要显式收尾；PROXY 由服务端在收到字节时就定稿，不调这一步。 */
export function completeUpload(uploadId: number): Promise<FileOut> {
  return request<FileOut>({ method: "POST", path: `/files/uploads/${uploadId}/complete` });
}

export function fetchDownloadUrl(fileId: number): Promise<SignedUrlOut> {
  return request<SignedUrlOut>({ path: `/files/${fileId}/download-url` });
}

/** 内联预览只对浏览器能安全渲染的类型开放（SVG 不在其中，需要 SVG 只能下载）。 */
export function fetchPreviewUrl(fileId: number): Promise<SignedUrlOut> {
  return request<SignedUrlOut>({ path: `/files/${fileId}/preview-url` });
}

/**
 * 一次完整上传：登记 → 发字节 →（DIRECT 才需要）收尾。
 * 返回的元数据直接进正文块引用，不再回读——契约里没有按 ID 取元数据的端点。
 */
export async function uploadReportFile(
  kind: ReportUploadKind,
  file: File,
  options: { signal?: AbortSignal } = {},
): Promise<FileOut> {
  return uploadWithPolicy(REPORT_UPLOAD_POLICY[kind], file, options.signal);
}

/** 上传历史报告原件（#28 导入）：走 REPORT 类别，返回的 files.id 进 /reports/import 的 items。 */
export async function uploadReportOriginal(
  file: File,
  options: { signal?: AbortSignal } = {},
): Promise<FileOut> {
  return uploadWithPolicy(REPORT_ORIGINAL_POLICY, file, options.signal);
}

async function uploadWithPolicy(
  policy: ReportUploadPolicy,
  file: File,
  signal?: AbortSignal,
): Promise<FileOut> {
  const plan = await createUpload({
    name: file.name,
    content_type: contentTypeFor(policy, file),
    size_bytes: file.size,
    category: policy.category,
  });
  if (plan.mode === "PROXY") {
    // PROXY 打的是本服务：一次 PUT 既落字节又拿回信封里的元数据，不需要 complete。
    return putThroughService(plan, file, signal);
  }
  await putToStorage(plan, file, signal);
  return completeUpload(plan.file.file_id);
}

/** 预签名地址：headers 逐字发出，且不带 Authorization——多一个头就是签名不匹配。 */
async function putToStorage(plan: UploadPlanOut, file: File, signal?: AbortSignal): Promise<void> {
  const response = await sendBytes(plan.url, file, { ...plan.headers }, signal);
  if (!response.ok) throw await toUploadError(response);
}

async function putThroughService(plan: UploadPlanOut, file: File, signal?: AbortSignal): Promise<FileOut> {
  const token = getToken();
  const headers: Record<string, string> = { Accept: "application/json", ...plan.headers };
  if (token) headers.Authorization = `Bearer ${token}`;
  const response = await sendBytes(plan.url, file, headers, signal);
  if (!response.ok) throw await toUploadError(response);
  const body = (await response.json()) as Envelope<FileOut>;
  if (body.code !== OK_CODE) {
    throw new ApiError({
      kind: "envelope",
      code: body.code,
      httpStatus: response.status,
      message: body.message,
      details: body.details,
      requestId: body.request_id,
    });
  }
  return body.data;
}

async function sendBytes(
  url: string,
  file: File,
  headers: Record<string, string>,
  signal?: AbortSignal,
): Promise<Response> {
  try {
    return await fetch(absoluteUploadUrl(url), {
      method: "PUT",
      headers,
      body: file,
      signal,
    });
  } catch (cause) {
    if (cause instanceof DOMException && cause.name === "AbortError") throw cause;
    throw new ApiError({
      kind: "network",
      code: "NETWORK_ERROR",
      httpStatus: 0,
      message: "文件上传失败，请重试",
    });
  }
}

async function toUploadError(response: Response): Promise<ApiError> {
  let body: Envelope<unknown> | null = null;
  try {
    body = (await response.json()) as Envelope<unknown>;
  } catch {
    body = null;
  }
  return new ApiError({
    kind: "http",
    code: body?.code ?? `HTTP_${response.status}`,
    httpStatus: response.status,
    message: body?.message ?? "文件上传失败，请重试",
    details: body?.details,
    requestId: body?.request_id,
  });
}

function absoluteUploadUrl(url: string): string {
  if (url.startsWith("http://") || url.startsWith("https://")) return url;
  if (url.startsWith(API_BASE_URL)) return new URL(url, window.location.origin).toString();
  return new URL(`${API_BASE_URL}${url.startsWith("/") ? "" : "/"}${url}`, window.location.origin).toString();
}
