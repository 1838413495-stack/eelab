import { HttpResponse, http } from "msw";
import { API_BASE_URL } from "@/api/config";
import { fail, ok } from "@/mocks/envelope";
import { identityFromToken } from "@/mocks/handlers/auth";

/**
 * 文件服务 mock（#8 契约，#22 编辑器上传走这条链）。
 *
 * 复刻的是契约而不是便利：三步上传（登记 → 发字节 → 直传才收尾）、`headers` 逐字回显、
 * 按类别的类型白名单与大小上限、没有 `GET /files/{id}` 元数据端点。
 * 小文件走 PROXY（字节进本服务）、大文件走 DIRECT（预签名 + complete），
 * 两种模式都由同源地址承接，测试不必真连对象存储。
 */

type FileCategory = "MATERIAL" | "REPORT" | "IMAGE" | "EXPORT";

interface MockFile {
  file_id: number;
  name: string;
  size_bytes: number;
  content_type: string;
  category: FileCategory;
  visibility: "PRIVATE" | "CLASS" | "PUBLIC";
  status: "PENDING" | "READY";
  owner_user_id: number;
  class_id: number | null;
  sha256: string | null;
  storage_key: string;
  created_at: string;
  uploaded_at: string | null;
}

/** 与后端 CATEGORY_POLICY 同口径的白名单（产品 10 MiB 上限在前端预检，这里保留类别上限）。 */
const CATEGORY_POLICY: Record<FileCategory, { maxBytes: number; contentTypes: readonly string[] }> = {
  MATERIAL: {
    maxBytes: 200 * 1024 * 1024,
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
  },
  REPORT: {
    maxBytes: 80 * 1024 * 1024,
    contentTypes: [
      "application/pdf",
      "application/msword",
      "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
      "text/plain",
    ],
  },
  IMAGE: {
    maxBytes: 20 * 1024 * 1024,
    contentTypes: ["image/png", "image/jpeg", "image/webp", "image/gif"],
  },
  EXPORT: {
    maxBytes: 50 * 1024 * 1024,
    contentTypes: [
      "text/csv",
      "text/csv; charset=utf-8",
      "application/pdf",
      "application/zip",
      "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ],
  },
};

/** 内联预览只对浏览器能安全渲染的类型开放；SVG 不在其中（它是可带脚本的文档）。 */
const PREVIEWABLE = new Set(["application/pdf", "image/png", "image/jpeg", "image/webp", "image/gif"]);

/** S3_PROXY_MAX_BYTES 默认值：超过就必须直传，字节不能两次穿过进程。 */
const PROXY_MAX_BYTES = 5 * 1024 * 1024;

const SIGNED_TTL_MS = 15 * 60 * 1000;

const files = new Map<number, MockFile>();
/** DIRECT 模式下先落地、complete 时才核对的字节数。 */
const stagedBytes = new Map<number, number>();
let nextFileId = 9100;

/*
 * #29 证据查看器演示资产：9001 是截图占位（bbox 覆盖层演示），9002 是指导书 PDF（分页演示）。
 * PDF 在运行时拼字节而不是塞 base64——三页结构由代码生成，改页数不用改资产；
 * 正文只用 ASCII（Helvetica 标准字体不接中文），指导书中文在 chip 文案里体现。
 */
const seedBytes = new Map<number, Uint8Array>();

function buildTextPdf(pages: string[][]): Uint8Array {
  const n = pages.length;
  const fontId = 3 + 2 * n;
  const kids = Array.from({ length: n }, (_, i) => `${3 + 2 * i} 0 R`).join(" ");
  const objects: string[] = [
    "1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
    `2 0 obj\n<< /Type /Pages /Kids [${kids}] /Count ${n} >>\nendobj\n`,
  ];
  pages.forEach((lines, i) => {
    const pageId = 3 + 2 * i;
    const contentId = 4 + 2 * i;
    objects.push(
      `${pageId} 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 ${fontId} 0 R >> >> /Contents ${contentId} 0 R >>\nendobj\n`,
    );
    const body =
      "BT /F1 18 Tf 60 730 Td\n" +
      lines.map((line, j) => (j === 0 ? `(Page ${i + 1}: ${esc(line)}) Tj 0 -28 Td` : `(${esc(line)}) Tj 0 -22 Td`)).join("\n") +
      "ET";
    objects.push(`${contentId} 0 obj\n<< /Length ${body.length} >>\nstream\n${body}\nendstream\nendobj\n`);
  });
  objects.push(`${fontId} 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n`);

  let pdf = "%PDF-1.4\n";
  const offsets: number[] = [];
  for (const obj of objects) {
    offsets.push(pdf.length);
    pdf += obj;
  }
  const xrefAt = pdf.length;
  pdf += `xref\n0 ${objects.length + 1}\n0000000000 65535 f \n`;
  for (const off of offsets) pdf += `${String(off).padStart(10, "0")} 00000 n \n`;
  pdf += `trailer\n<< /Size ${objects.length + 1} /Root 1 0 R >>\nstartxref\n${xrefAt}\n%%EOF\n`;
  return new TextEncoder().encode(pdf);
}

function esc(line: string): string {
  return line.replace(/([()\\])/g, "\\$1");
}

function seedFile(
  fileId: number,
  name: string,
  contentType: string,
  category: FileCategory,
  bytes: Uint8Array,
): void {
  files.set(fileId, {
    file_id: fileId,
    name,
    size_bytes: bytes.byteLength,
    content_type: contentType,
    category,
    visibility: "CLASS",
    status: "READY",
    owner_user_id: 2001,
    class_id: 3,
    sha256: `mock-${fileId}-seed`,
    storage_key: `seed/${name}`,
    created_at: "2026-11-10T09:00:00.000Z",
    uploaded_at: "2026-11-10T09:00:00.000Z",
  });
  seedBytes.set(fileId, bytes);
}

// 1x1 灰底 PNG 放大即占位图；bbox 覆盖层演示看位置不看内容，够用。
seedFile(
  9001,
  "circuit-307.png",
  "image/png",
  "IMAGE",
  Uint8Array.from(atob("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="), (c) => c.charCodeAt(0)),
);
seedFile(
  9002,
  "guide-experiment1.pdf",
  "application/pdf",
  "MATERIAL",
  buildTextPdf([
    ["static working point measurement", "Rb range 180k-300k ohm"],
    ["record IBQ ICQ UCEQ and midband gain", "estimate rbe and compare with measured gain"],
    ["list every frequency point deviating more than 5 percent", "explain the high-frequency drop"],
  ]),
);

const nowIso = () => new Date().toISOString();

function view(file: MockFile) {
  const { storage_key: _storageKey, ...rest } = file;
  return rest;
}

/** 上传者与管理员可读（后端 PRIVATE 可见性的最小复现）。 */
function readable(
  fileId: number,
  request: Request,
): { file: MockFile; userId: number } | { error: Response } {
  const identity = identityFromToken(request.headers.get("Authorization"));
  if (!identity) return { error: fail(401, "AUTH_UNAUTHORIZED", "缺少或无效的访问令牌") };
  const file = files.get(fileId);
  if (!file) return { error: fail(404, "FILE_NOT_FOUND", "文件不存在", { file_id: fileId }) };
  if (identity.role !== "ADMIN" && file.owner_user_id !== identity.user_id) {
    return { error: fail(403, "AUTH_FORBIDDEN", "没有该操作的权限", { file_id: fileId }) };
  }
  return { file, userId: identity.user_id };
}

function tooLarge(file: MockFile, actual: number): Response | null {
  const max = CATEGORY_POLICY[file.category].maxBytes;
  if (actual <= max) return null;
  return fail(413, "FILE_TOO_LARGE", "文件超过该类别的大小上限", { size_bytes: actual, max_bytes: max });
}

function settled(file: MockFile, actual: number) {
  file.size_bytes = actual;
  file.status = "READY";
  file.uploaded_at = nowIso();
  file.sha256 = `mock-${file.file_id}-${actual}`;
}

export const filesHandlers = [
  http.post(`${API_BASE_URL}/files/uploads`, async ({ request }) => {
    const identity = identityFromToken(request.headers.get("Authorization"));
    if (!identity) return fail(401, "AUTH_UNAUTHORIZED", "缺少或无效的访问令牌");
    const payload = (await request.json().catch(() => null)) as {
      name?: string;
      content_type?: string;
      size_bytes?: number;
      category?: FileCategory;
      visibility?: MockFile["visibility"];
      class_id?: number | null;
    } | null;

    const category = payload?.category;
    const contentType = payload?.content_type ?? "";
    const size = Number(payload?.size_bytes ?? 0);
    const name = (payload?.name ?? "").trim();
    if (!name || !category || !CATEGORY_POLICY[category]) {
      return fail(422, "COMMON_VALIDATION_ERROR", "上传请求不完整", {
        fields: [{ field: "body", message: "name 与 category 必填且取值合法", type: "missing" }],
      });
    }
    if (!Number.isInteger(size) || size <= 0) {
      return fail(422, "COMMON_VALIDATION_ERROR", "声明字节数必须大于 0", {
        fields: [{ field: "body.size_bytes", message: "size_bytes 必须大于 0", type: "min_value" }],
      });
    }
    const policy = CATEGORY_POLICY[category];
    if (!policy.contentTypes.includes(contentType)) {
      return fail(415, "FILE_TYPE_NOT_ALLOWED", `不支持的文件类型 ${contentType}`, {
        category,
        allowed: policy.contentTypes,
      });
    }
    if (size > policy.maxBytes) {
      return fail(413, "FILE_TOO_LARGE", "文件超过该类别的大小上限", {
        size_bytes: size,
        max_bytes: policy.maxBytes,
      });
    }

    const file: MockFile = {
      file_id: nextFileId,
      name,
      size_bytes: size,
      content_type: contentType,
      category,
      visibility: payload?.visibility ?? "PRIVATE",
      status: "PENDING",
      owner_user_id: identity.user_id,
      class_id: payload?.class_id ?? null,
      sha256: null,
      storage_key: `uploads/${category.toLowerCase()}/2026-11/mock-${nextFileId}`,
      created_at: nowIso(),
      uploaded_at: null,
    };
    files.set(file.file_id, file);
    nextFileId += 1;

    const proxy = size <= PROXY_MAX_BYTES;
    return ok(
      {
        mode: proxy ? "PROXY" : "DIRECT",
        method: "PUT",
        // PROXY 打本服务接口；DIRECT 给同源的可拦截地址，测试不必真连对象存储。
        url: proxy
          ? `${API_BASE_URL}/files/uploads/${file.file_id}`
          : `${API_BASE_URL}/files/mock-storage/${file.file_id}`,
        // 预签名把 Content-Type 算进签名：这里逐字给什么，客户端就要发什么。
        headers: { "Content-Type": contentType },
        expires_at: proxy ? null : new Date(Date.now() + SIGNED_TTL_MS).toISOString(),
        file: view(file),
      },
      201,
    );
  }),

  /** PROXY 上传：字节进本服务即定稿，响应是元数据信封，不需要 complete。 */
  http.put(`${API_BASE_URL}/files/uploads/:uploadId`, async ({ params, request }) => {
    const guard = readable(Number(params.uploadId), request);
    if ("error" in guard) return guard.error;
    const file = guard.file;
    if (file.status === "READY") {
      return fail(409, "FILE_ALREADY_UPLOADED", "该上传已经收尾", { file_id: file.file_id });
    }
    const body = await request.arrayBuffer();
    const oversized = tooLarge(file, body.byteLength);
    if (oversized) return oversized;
    settled(file, body.byteLength);
    return ok(view(file));
  }),

  /** DIRECT 上传的字节落在预签名地址上（mock 用同源地址承接），响应没有信封。 */
  http.put(`${API_BASE_URL}/files/mock-storage/:uploadId`, async ({ params, request }) => {
    const fileId = Number(params.uploadId);
    const file = files.get(fileId);
    if (!file) return new HttpResponse(null, { status: 404 });
    const body = await request.arrayBuffer();
    stagedBytes.set(fileId, body.byteLength);
    return new HttpResponse(null, { status: 200 });
  }),

  /** 种子资产与直传字节都从同一地址读回：preview-url/download-url 给的链接在这里承接。 */
  http.get(`${API_BASE_URL}/files/mock-storage/:uploadId`, ({ params }) => {
    const fileId = Number(params.uploadId);
    const bytes = seedBytes.get(fileId);
    if (!bytes) return new HttpResponse(null, { status: 404 });
    const file = files.get(fileId);
    return new HttpResponse(bytes.slice().buffer as ArrayBuffer, {
      headers: { "Content-Type": file?.content_type ?? "application/octet-stream" },
    });
  }),

  http.post(`${API_BASE_URL}/files/uploads/:uploadId/complete`, ({ params, request }) => {
    const guard = readable(Number(params.uploadId), request);
    if ("error" in guard) return guard.error;
    const file = guard.file;
    if (file.status === "READY") {
      return fail(409, "FILE_ALREADY_UPLOADED", "该上传已经收尾", { file_id: file.file_id });
    }
    const staged = stagedBytes.get(file.file_id);
    if (staged === undefined) {
      return fail(409, "FILE_NOT_READY", "还没有收到上传字节", { file_id: file.file_id });
    }
    // 真实大小以收尾时读回的为准，与登记时声明值不符就拒。
    if (staged !== file.size_bytes) {
      return fail(409, "FILE_SIZE_MISMATCH", "实际字节数与声明不符", {
        file_id: file.file_id,
        declared: file.size_bytes,
        actual: staged,
      });
    }
    stagedBytes.delete(file.file_id);
    settled(file, staged);
    return ok(view(file));
  }),

  http.get(`${API_BASE_URL}/files/:fileId/download-url`, ({ params, request }) => {
    const guard = readable(Number(params.fileId), request);
    if ("error" in guard) return guard.error;
    const file = guard.file;
    if (file.status !== "READY") {
      return fail(409, "FILE_NOT_READY", "文件还没上传完", { file_id: file.file_id });
    }
    return ok({
      file_id: file.file_id,
      url: `${API_BASE_URL}/files/mock-storage/${file.file_id}?purpose=DOWNLOAD`,
      expires_at: new Date(Date.now() + SIGNED_TTL_MS).toISOString(),
      content_type: file.content_type,
      name: file.name,
      purpose: "DOWNLOAD",
    });
  }),

  http.get(`${API_BASE_URL}/files/:fileId/preview-url`, ({ params, request }) => {
    const guard = readable(Number(params.fileId), request);
    if ("error" in guard) return guard.error;
    const file = guard.file;
    if (file.status !== "READY") {
      return fail(409, "FILE_NOT_READY", "文件还没上传完", { file_id: file.file_id });
    }
    if (!PREVIEWABLE.has(file.content_type)) {
      return fail(415, "FILE_PREVIEW_UNSUPPORTED", "该类型不支持内联预览，请下载查看", {
        file_id: file.file_id,
        content_type: file.content_type,
      });
    }
    return ok({
      file_id: file.file_id,
      url: `${API_BASE_URL}/files/mock-storage/${file.file_id}?purpose=PREVIEW`,
      expires_at: new Date(Date.now() + SIGNED_TTL_MS).toISOString(),
      content_type: file.content_type,
      name: file.name,
      purpose: "PREVIEW",
    });
  }),
];
