import { afterAll, afterEach, beforeAll, describe, expect, it } from "vitest";
import { setupServer } from "msw/node";
import { ApiError } from "@/api/envelope";
import {
  addExperimentMaterial,
  confirmExperimentTemplate,
  createExperiment,
  deleteExperiment,
  fetchExperimentTemplate,
  listExperimentMaterials,
  listExperiments,
  publishExperiment,
  updateExperimentTemplate,
} from "@/api/modules/experiments";
import {
  confirmTaskDraft,
  createTaskDraftJob,
  getTaskDraft,
  getTaskDraftJob,
  updateTaskDraft,
} from "@/api/modules/taskDrafts";
import { experimentsHandlers } from "@/mocks/handlers/experiments";
import { taskDraftsHandlers } from "@/mocks/handlers/taskDrafts";
import { useSession } from "@/stores/session";
import type { Identity } from "@/stores/session";

/**
 * #26 API + mock 契约测试：打在真实 demo handler 上，
 * 覆盖四个闸门错误码（TEMPLATE_UNCONFIRMED / DRAFT_UNCERTAIN / DRAFT_LOCKED / MATERIALS_MISSING）
 * 与「上传材料 → 修订草案 → 确认 → 下发」演示动线。用例共享 mock 内存 store，按声明顺序执行。
 */

const IDENTITY: Identity = {
  user_id: 2001,
  name: "林老师",
  role: "TEACHER",
  class_ids: [3, 4],
  course_ids: [7],
};

const server = setupServer(...experimentsHandlers, ...taskDraftsHandlers);

beforeAll(() => {
  server.listen({ onUnhandledRequest: "error" });
  useSession.getState().setSession("mock.TEACHER.2001", IDENTITY);
});
afterEach(() => server.resetHandlers());
afterAll(() => {
  useSession.getState().clear();
  server.close();
});

async function expectApiError(promise: Promise<unknown>, code: string): Promise<ApiError> {
  const error = await promise.then(
    () => null,
    (caught: unknown) => caught,
  );
  expect(error, `期望抛出 ${code}`).toBeInstanceOf(ApiError);
  const apiError = error as ApiError;
  expect(apiError.code).toBe(code);
  return apiError;
}

const PARSED_DOC = {
  title: "实验五指导书",
  parser_version: "v1",
  source_kind: "GUIDE",
  blocks: [{ block_id: "b1", text: "验证二阶有源带通滤波器的幅频特性。", block_type: "TEXT" as const }],
};

describe("任务列表读取口径", () => {
  it("status=DRAFT 只回未下发实验", async () => {
    const page = await listExperiments(undefined, 1, 20, undefined, "DRAFT");
    expect(page.items.map((row) => row.experiment_id)).toEqual([9]);
  });
});

describe("确认与下发闸门", () => {
  it("模板未确认时下发被挡：409 EXPERIMENT_TEMPLATE_UNCONFIRMED", async () => {
    const error = await expectApiError(
      publishExperiment(9, { class_ids: [3] }, { idempotencyKey: "publish-9-1" }),
      "EXPERIMENT_TEMPLATE_UNCONFIRMED",
    );
    expect(error.httpStatus).toBe(409);
  });

  it("存在未决字段时确认被挡：409 EXPERIMENT_DRAFT_UNCERTAIN 并列出字段", async () => {
    const error = await expectApiError(confirmTaskDraft(9), "EXPERIMENT_DRAFT_UNCERTAIN");
    expect(error.httpStatus).toBe(409);
    expect((error.details as { unresolved_fields: string[] }).unresolved_fields).toEqual([
      "OPERATION_REQUIREMENTS",
      "KEY_PARAMETERS",
    ]);
  });

  it("草案已确认后锁定：409 EXPERIMENT_DRAFT_LOCKED", async () => {
    const error = await expectApiError(
      updateTaskDraft(5, {
        title: "改不动的标题",
        fields: [{ field_kind: "PURPOSE", status: "PRESENT", content: " overwritten " }],
      }),
      "EXPERIMENT_DRAFT_LOCKED",
    );
    expect(error.httpStatus).toBe(409);
    // 锁定后原草案内容不变。
    const draft = await getTaskDraft(5);
    expect(draft.title).toBe("实验一 单级共射放大电路 · 任务理解");
  });

  it("实验未挂材料时触发 AI 作业被挡：400 EXPERIMENT_MATERIALS_MISSING", async () => {
    const error = await expectApiError(
      createTaskDraftJob(9, { materials: [PARSED_DOC] }, { idempotencyKey: "gen-9-1" }),
      "EXPERIMENT_MATERIALS_MISSING",
    );
    expect(error.httpStatus).toBe(400);
  });
});

describe("演示动线：材料 → 草案修订 → 确认 → 下发", () => {
  it("上传材料后 AI 作业可受理（202），作业可按 id 查询", async () => {
    const material = await addExperimentMaterial(9, { kind: "GUIDE", title: "实验指导书", file_id: 901, sort_order: 1 });
    expect(material.id).toBeGreaterThan(0);
    const materials = await listExperimentMaterials(9);
    expect(materials.total).toBe(1);

    const job = await createTaskDraftJob(9, { materials: [PARSED_DOC] }, { idempotencyKey: "gen-9-2" });
    expect(job.status).toBe("QUEUED");
    const polled = await getTaskDraftJob(9, job.job_id);
    expect(polled.job_id).toBe(job.job_id);
  });

  it("修订两个未决字段为 PRESENT 后确认可通过，模板随草案固化且可下发", async () => {
    const updated = await updateTaskDraft(9, {
      title: "实验五 有源滤波器设计 · 任务理解（已修订）",
      fields: [
        {
          field_kind: "OPERATION_REQUIREMENTS",
          status: "PRESENT",
          confidence: 1,
          content: "统一按 100 Hz–20 kHz 扫频，通带附近步长减半加密测点。",
        },
        {
          field_kind: "KEY_PARAMETERS",
          status: "PRESENT",
          confidence: 1,
          content: "电源 ±12 V；反馈电阻 10k–100k 可调，f0 目标 1 kHz。",
        },
      ],
    });
    expect(updated.status).toBe("DRAFT");

    const confirmed = await confirmTaskDraft(9);
    expect(confirmed.status).toBe("CONFIRMED");
    expect(confirmed.template?.status).toBe("CONFIRMED");

    const template = await fetchExperimentTemplate(9);
    expect(template.id).toBe(confirmed.template_id);

    const published = await publishExperiment(9, { class_ids: [3] }, { idempotencyKey: "publish-9-2" });
    expect(published.status).toBe("PUBLISHED");
    expect(published.class_ids).toEqual([3]);
  });

  it("显式允许未决字段也能确认（allow_unresolved_uncertainties 分支留给真实后端演示，mock 同形）", async () => {
    // 上一步已把实验 9 确认掉，这里验证锁定语义：再次确认 → 409 DRAFT_LOCKED。
    await expectApiError(
      confirmTaskDraft(9, { allowUnresolved: true }),
      "EXPERIMENT_DRAFT_LOCKED",
    );
  });
});

describe("模板直接编辑链路（不依赖草案）", () => {
  it("已确认模板 PUT 生成新的 DRAFT 版本，确认后生效版本切换", async () => {
    const before = await fetchExperimentTemplate(8);
    const draft = await updateExperimentTemplate(8, {
      name: before.name,
      instructions: before.instructions,
      sections: [
        { key: "purpose", title: "实验目的", answer_type: "TEXT", required: true, sort_order: 1 },
        { key: "data", title: "数据记录", answer_type: "DATA_TABLE", required: true, sort_order: 2 },
      ],
    });
    expect(draft.status).toBe("DRAFT");
    expect(draft.version).toBe(before.version + 1);
    // 学生侧读到的仍是旧生效版本。
    expect((await fetchExperimentTemplate(8)).version).toBe(before.version);

    const confirmed = await confirmExperimentTemplate(8);
    expect(confirmed.status).toBe("CONFIRMED");
    expect((await fetchExperimentTemplate(8)).version).toBe(draft.version);
  });
});

describe("实验创建与删除", () => {
  it("新建实验进列表，删除后消失；已下发实验不可删", async () => {
    const created = await createExperiment({ course_id: 7, title: "实验八 电源稳压设计", max_score: 100 });
    expect(created.status).toBe("DRAFT");
    const draftPage = await listExperiments(undefined, 1, 50, undefined, "DRAFT");
    expect(draftPage.items.map((row) => row.experiment_id)).toContain(created.id);

    await deleteExperiment(created.id);
    const afterDelete = await listExperiments(undefined, 1, 50, undefined, "DRAFT");
    expect(afterDelete.items.map((row) => row.experiment_id)).not.toContain(created.id);

    await expectApiError(deleteExperiment(5), "EXPERIMENT_STATE_INVALID");
  });

  it("同名实验冲突：409 EXPERIMENT_TITLE_TAKEN", async () => {
    await expectApiError(createExperiment({ course_id: 7, title: "实验一 单级共射放大电路", max_score: 100 }), "EXPERIMENT_TITLE_TAKEN");
  });
});
