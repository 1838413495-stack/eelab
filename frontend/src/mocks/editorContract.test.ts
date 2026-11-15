import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { setupServer } from "msw/node";
import { ApiError } from "@/api/envelope";
import {
  createReport,
  fetchReportDetail,
  fetchReportVersion,
  listReportVersions,
  rollbackReport,
  saveReportDraft,
} from "@/api/modules/reports";
import { uploadReportFile, uploadRejection } from "@/api/modules/files";
import { filesHandlers } from "@/mocks/handlers/files";
import { reportsHandlers } from "@/mocks/handlers/reports";
import { useSession } from "@/stores/session";
import type { Identity } from "@/stores/session";

/**
 * #22 编辑器依赖的写侧契约，打在真实 mock 端点上（api-conventions 第 13.3 节）。
 *
 * 这里验的是"mock 复刻了后端行为"，不是页面渲染：限流的确定性退避信号、合并窗口的原地更新、
 * 容量闸的字段定位、回滚不改历史。将来接真实后端时，同一批断言应当仍然成立。
 */

const IDENTITY: Identity = {
  user_id: 1001,
  name: "张三",
  role: "STUDENT",
  class_ids: [3],
  course_ids: [7],
};

const server = setupServer(...reportsHandlers, ...filesHandlers);

beforeAll(() => {
  server.listen({ onUnhandledRequest: "error" });
  useSession.getState().setSession("mock.STUDENT.1001", IDENTITY);
});
afterAll(() => {
  useSession.getState().clear();
  server.close();
});

async function rejection(promise: Promise<unknown>): Promise<ApiError> {
  try {
    await promise;
  } catch (error) {
    if (!(error instanceof ApiError)) throw error;
    return error;
  }
  throw new Error("期望请求失败，实际成功");
}

describe("自动保存的两道闸", () => {
  it("第一次保存切新版本，紧接着的第二次被限流并给出退避秒数", async () => {
    const content = { sections: { purpose: { blocks: [{ block_id: "p1", kind: "TEXT", text: "验证增益。" }] } } };
    const saved = await saveReportDraft(301, content, { idempotencyKey: "draft-301-first" });
    expect(saved).toMatchObject({ report_id: 301, coalesced: false, status: "DRAFT" });
    expect(saved.version).toBeGreaterThan(2);

    const error = await rejection(
      saveReportDraft(301, { sections: {} }, { idempotencyKey: "draft-301-second" }),
    );
    expect(error.code).toBe("COMMON_RATE_LIMITED");
    expect(error.httpStatus).toBe(429);
    expect(error.retryAfter).toBeGreaterThanOrEqual(1);
    expect(error.details).toMatchObject({ report_id: 301 });
  });

  it("退避窗口过后的连续保存原地更新同一个版本（合并窗口 300 秒）", async () => {
    await new Promise((resolve) => setTimeout(resolve, 2100));
    const first = await saveReportDraft(301, { sections: { purpose: { blocks: [{ block_id: "p1", kind: "TEXT", text: "第一版" }] } } });
    await new Promise((resolve) => setTimeout(resolve, 2100));
    const second = await saveReportDraft(301, { sections: { purpose: { blocks: [{ block_id: "p1", kind: "TEXT", text: "第二版" }] } } });

    expect(first.version).toBe(second.version);
    expect(second.coalesced).toBe(true);
    // 原地更新不追加版本行：一次两小时的编写只留几行草稿历史。
    const history = await listReportVersions(301, { page_size: 100 });
    expect(history.items.filter((item) => item.version === first.version)).toHaveLength(1);
    const detail = await fetchReportDetail(301);
    expect(JSON.stringify(detail.content)).toContain("第二版");
  });

  it("正文不是对象或超过 1 MiB 都在字段级说清楚", async () => {
    await new Promise((resolve) => setTimeout(resolve, 2100));
    const shape = await rejection(saveReportDraft(301, [{ key: "purpose" }] as never));
    expect(shape.code).toBe("COMMON_VALIDATION_ERROR");
    expect(shape.httpStatus).toBe(422);

    await new Promise((resolve) => setTimeout(resolve, 2100));
    const tooLarge = await rejection(
      saveReportDraft(301, { sections: { purpose: { blocks: [{ block_id: "p", kind: "TEXT", text: "字".repeat(400000) }] } } }),
    );
    expect(tooLarge.code).toBe("COMMON_VALIDATION_ERROR");
    const fields = (tooLarge.details as { fields: { field: string; type: string }[] }).fields;
    expect(fields[0]).toMatchObject({ field: "body.content", type: "content_too_large" });
  });

  it("已进评阅管线的报告不能自动保存（先由教师退回）", async () => {
    const error = await rejection(saveReportDraft(303, { sections: {} }));
    expect(error.code).toBe("REPORT_STATE_INVALID");
    expect(error.httpStatus).toBe(409);
    expect(error.details).toMatchObject({ report_id: 303, status: expect.stringMatching(/^(SUBMITTED|PARSING|AWAITING_REVIEW)$/), action: "draft" });
  });
});

describe("回滚与新建", () => {
  it("回到某一版是复制成新版本，历史一行都不删", async () => {
    const before = await listReportVersions(304, { page_size: 100 });
    const first = await fetchReportVersion(304, 1);
    const rolled = await rollbackReport(304, 1);
    expect(rolled.status).toBe("RETURNED");

    const after = await listReportVersions(304, { page_size: 100 });
    expect(after.total).toBe(before.total + 1);
    expect(after.items.some((item) => item.version === 1)).toBe(true);
    expect(after.items.some((item) => item.kind === "ROLLBACK")).toBe(true);

    const detail = await fetchReportDetail(304);
    expect(JSON.stringify(detail.content)).toBe(JSON.stringify(first.content));
  });

  it("回滚到不存在的版本按契约报错", async () => {
    const error = await rejection(rollbackReport(304, 999));
    expect(error.code).toBe("REPORT_VERSION_NOT_FOUND");
    expect(error.httpStatus).toBe(404);
  });

  it("报告还不存在时开一份，重复打开拿回同一份", async () => {
    const created = await createReport(10, "实验六 波形观测 报告");
    expect(created).toMatchObject({ experiment_id: 10, status: "DRAFT", title: "实验六 波形观测 报告" });
    const again = await createReport(10);
    expect(again.id).toBe(created.id);
    // 新建时还没有版本行：正文要等第一次自动保存。
    expect(created.latest_version).toBe(0);
  });

  it("教师不能替学生开报告（学生端动作）", async () => {
    useSession.getState().setSession("mock.TEACHER.2001", { ...IDENTITY, user_id: 2001, role: "TEACHER" });
    const error = await rejection(createReport(10));
    expect(error.code).toBe("AUTH_FORBIDDEN");
    useSession.getState().setSession("mock.STUDENT.1001", IDENTITY);
  });
});

describe("报告块上传（#8 三步契约）", () => {
  it("小文件走 PROXY：登记、发字节、直接拿到定稿元数据", async () => {
    const png = new Uint8Array([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
    const file = new File([png], "no-load.png", { type: "image/png" });
    expect(uploadRejection("image", file)).toBeNull();

    const uploaded = await uploadReportFile("image", file);
    expect(uploaded).toMatchObject({ name: "no-load.png", status: "READY", category: "IMAGE" });
    expect(uploaded.size_bytes).toBe(png.byteLength);
  });

  it("客户端预检先拦住后端一定会拒的类型与大小，文案带上真实白名单", () => {
    const exe = new File([new Uint8Array(1)], "tool.exe", { type: "application/x-msdownload" });
    expect(uploadRejection("image", exe)).toBe("不支持的格式 .exe（图片仅接受 png / jpg / jpeg / webp / gif）。");
    expect(uploadRejection("attachment", new File([new Uint8Array(1)], "tool.exe", { type: "application/x-msdownload" })))
      .toContain("附件仅接受");

    const huge = new File([new Uint8Array(11 * 1024 * 1024)], "big.png", { type: "image/png" });
    expect(uploadRejection("image", huge)).toBe("文件 11.0 MB，超过 10.0 MB 上限。");
    expect(uploadRejection("image", new File([""], "empty.png", { type: "image/png" }))).toBe(
      "图片是空文件，重新选一个再上传。",
    );
  });

  it("浏览器给不出 MIME 时按扩展名补标准类型，xlsx/docx/pptx 不被误拒", async () => {
    const cases = [
      ["data.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"],
      ["report.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"],
      ["slides.pptx", "application/vnd.openxmlformats-officedocument.presentationml.presentation"],
    ] as const;
    for (const [name, mime] of cases) {
      const file = new File([new Uint8Array(1)], name, { type: "" });
      expect(uploadRejection("attachment", file)).toBeNull();
      const uploaded = await uploadReportFile("attachment", file);
      expect(uploaded.content_type).toBe(mime);
    }
  });

  it("CSV 不在报告块附件白名单，预检文案列出真实类型", () => {
    const csv = new File(["a,b"], "data.csv", { type: "text/csv" });
    expect(uploadRejection("attachment", csv)).toBe(
      "不支持的格式 .csv（附件仅接受 pdf / zip / doc / docx / xls / xlsx / ppt / pptx / txt）。",
    );
  });

  it("绕过预检直接上传不支持的类型，后端按契约回 415", async () => {
    const svg = new File(["<svg></svg>"], "wave.svg", { type: "image/svg+xml" });
    expect(uploadRejection("image", svg)).toContain("不支持的格式");
    const error = await rejection(uploadReportFile("image", svg));
    expect(error.code).toBe("FILE_TYPE_NOT_ALLOWED");
    expect(error.httpStatus).toBe(415);
  });
});
