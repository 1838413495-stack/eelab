import { afterAll, afterEach, beforeAll, describe, expect, it } from "vitest";
import { setupServer } from "msw/node";
import { ApiError } from "@/api/envelope";
import {
  archiveRubric,
  confirmRubricVersion,
  createRubric,
  createRubricVersion,
  getRubric,
  getRubricVersion,
  listRubricVersions,
  listRubrics,
  updateRubric,
} from "@/api/modules/rubrics";
import { rubricsHandlers } from "@/mocks/handlers/rubrics";
import { useSession } from "@/stores/session";
import type { Identity } from "@/stores/session";

/**
 * #27 API + mock 契约测试：打在真实 demo handler 上，覆盖
 * AI_RUBRIC_DIMENSION_DUPLICATE / WEIGHT_INVALID / VERSION_IMMUTABLE 与版本状态机
 * DRAFT→ACTIVE→SUPERSEDED。用例共享 mock 内存 store，按声明顺序执行。
 */

const IDENTITY: Identity = {
  user_id: 2001,
  name: "林老师",
  role: "TEACHER",
  class_ids: [3, 4],
  course_ids: [7],
};

const server = setupServer(...rubricsHandlers);

beforeAll(() => {
  server.listen({ onUnhandledRequest: "error" });
  useSession.getState().setSession("mock.TEACHER.2001", IDENTITY);
});
afterEach(() => server.resetHandlers());
afterAll(() => {
  useSession.getState().clear();
  server.close();
});

async function expectApiError(promise: Promise<unknown>, code: string, status: number): Promise<ApiError> {
  const error = await promise.then(
    () => null,
    (caught: unknown) => caught,
  );
  expect(error, `期望抛出 ${code}`).toBeInstanceOf(ApiError);
  const apiError = error as ApiError;
  expect(apiError.code).toBe(code);
  expect(apiError.httpStatus).toBe(status);
  return apiError;
}

describe("量规列表与可见性", () => {
  it("默认含归档（契约如此），status 参数按态过滤", async () => {
    const all = await listRubrics();
    expect(all.items.map((r) => r.id)).toEqual([401, 402, 403]);
    const active = await listRubrics({ status: "ACTIVE" });
    expect(active.items.map((r) => r.id)).toEqual([401, 402]);
    const byExperiment = await listRubrics({ experimentId: 5 });
    expect(byExperiment.items.map((r) => r.id)).toEqual([401]);
    const archived = await listRubrics({ status: "ARCHIVED" });
    expect(archived.items.map((r) => r.id)).toEqual([403]);
  });
});

describe("版本状态机（401：v1 SUPERSEDED / v2 ACTIVE / v3 DRAFT）", () => {
  it("版本列表按号倒序", async () => {
    const versions = await listRubricVersions(401);
    expect(versions.map((v) => [v.version, v.status])).toEqual([
      [3, "DRAFT"],
      [2, "ACTIVE"],
      [1, "SUPERSEDED"],
    ]);
  });

  it("确认草案 v3：v2 转 SUPERSEDED，v3 转 ACTIVE", async () => {
    const confirmed = await confirmRubricVersion(401, 3);
    expect(confirmed.status).toBe("ACTIVE");
    const versions = await listRubricVersions(401);
    expect(versions.find((v) => v.version === 2)?.status).toBe("SUPERSEDED");
    expect(versions.find((v) => v.version === 3)?.confirmed_by).toBe(2001);
  });

  it("再确认任何非草案 409 VERSION_IMMUTABLE", async () => {
    await expectApiError(confirmRubricVersion(401, 3), "AI_RUBRIC_VERSION_IMMUTABLE", 409);
    await expectApiError(confirmRubricVersion(401, 2), "AI_RUBRIC_VERSION_IMMUTABLE", 409);
  });

  it("不存在的版本 404 VERSION_NOT_FOUND、量规 404 NOT_FOUND", async () => {
    await expectApiError(getRubricVersion(401, 99), "AI_RUBRIC_VERSION_NOT_FOUND", 404);
    await expectApiError(getRubric(9999), "AI_RUBRIC_NOT_FOUND", 404);
  });
});

describe("草案编辑动线（402：仅 v1 DRAFT，默认五维）", () => {
  it("v1 默认五维权重 25/25/20/15/15 且 max_score 已推导", async () => {
    const v1 = await getRubricVersion(402, 1);
    expect((v1.dimensions ?? []).map((d) => d.weight_percent)).toEqual([
      "25.00",
      "25.00",
      "20.00",
      "15.00",
      "15.00",
    ]);
    expect((v1.dimensions ?? []).map((d) => d.max_score)).toEqual(["25.00", "25.00", "20.00", "15.00", "15.00"]);
  });

  it("新草案权重和不为 100 → 400 WEIGHT_INVALID", async () => {
    await expectApiError(
      createRubricVersion(402, {
        total_score: "100.00",
        dimensions: [
          { key: "a", name: "甲", weight_percent: "60", max_score: null, enabled: true, sort_order: 0, check_items: [] },
          { key: "b", name: "乙", weight_percent: "30", max_score: null, enabled: true, sort_order: 1, check_items: [] },
        ],
      }),
      "AI_RUBRIC_WEIGHT_INVALID",
      400,
    );
  });

  it("维度 key 重复 → 400 DIMENSION_DUPLICATE 并列明重复键", async () => {
    const error = await expectApiError(
      createRubricVersion(402, {
        total_score: "100.00",
        dimensions: [
          { key: "a", name: "甲", weight_percent: "50", max_score: null, enabled: true, sort_order: 0, check_items: [] },
          { key: "a", name: "乙", weight_percent: "50", max_score: null, enabled: true, sort_order: 1, check_items: [] },
        ],
      }),
      "AI_RUBRIC_DIMENSION_DUPLICATE",
      400,
    );
    expect(error.details).toMatchObject({ duplicate_keys: ["a"] });
  });

  it("合法新草案落 v2 DRAFT，确认后 v1 不复活、生效位切到 v2", async () => {
    const created = await createRubricVersion(402, {
      total_score: "100.00",
      dimensions: [
        {
          key: "wiring",
          name: "接线规范",
          weight_percent: "40",
          max_score: null,
          enabled: true,
          sort_order: 0,
          check_items: [{ name: "布线整齐", severity: "MINOR", required: false, sort_order: 0, description: null }],
        },
        { key: "data", name: "数据", weight_percent: "60", max_score: null, enabled: true, sort_order: 1, check_items: [] },
      ],
    });
    expect(created.version).toBe(2);
    expect(created.status).toBe("DRAFT");
    expect((created.dimensions ?? []).find((d) => d.key === "wiring")?.max_score).toBe("40.00");
    expect((created.dimensions ?? []).find((d) => d.key === "wiring")?.check_items).toHaveLength(1);

    await confirmRubricVersion(402, 2);
    const versions = await listRubricVersions(402);
    expect(versions.find((v) => v.version === 1)?.status).toBe("DRAFT");
    expect(versions.find((v) => v.version === 2)?.status).toBe("ACTIVE");
  });

  it("dimensions 省略时复制最近一版", async () => {
    const copied = await createRubricVersion(402, { total_score: "100.00" });
    expect(copied.version).toBe(3);
    expect((copied.dimensions ?? []).map((d) => d.key)).toEqual(["wiring", "data"]);
  });
});

describe("量规 CRUD", () => {
  it("新建默认落首版 DRAFT（默认五维）", async () => {
    const created = await createRubric({
      name: "数字时钟量规",
      description: null,
      experiment_id: 11,
      course_id: null,
      first_version: { total_score: "100.00", dimensions: null },
    });
    expect(created.name).toBe("数字时钟量规");
    const v1 = await getRubricVersion(created.id, 1);
    expect(v1.status).toBe("DRAFT");
    expect(v1.dimensions).toHaveLength(5);
  });

  it("新建时首版校验同规则：权重和 ≠ 100 直接 400", async () => {
    await expectApiError(
      createRubric({
        name: "坏权重量规",
        first_version: {
          total_score: "100.00",
          dimensions: [
            { key: "x", name: "X", weight_percent: "80", max_score: null, enabled: true, sort_order: 0, check_items: [] },
          ],
        },
      }),
      "AI_RUBRIC_WEIGHT_INVALID",
      400,
    );
  });

  it("PUT 改元数据、DELETE 归档后从 ACTIVE 视角消失", async () => {
    const updated = await updateRubric(403, { name: "旧版模电综合量规（终）", status: "ARCHIVED" });
    expect(updated.name).toBe("旧版模电综合量规（终）");
    const before = await listRubrics({ status: "ACTIVE" });
    expect(before.items.map((r) => r.id)).toContain(401);
    await archiveRubric(401);
    const after = await listRubrics({ status: "ACTIVE" });
    expect(after.items.find((r) => r.id === 401)).toBeUndefined();
  });
});
