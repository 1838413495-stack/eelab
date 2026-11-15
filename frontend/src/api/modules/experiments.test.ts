import { afterAll, afterEach, beforeAll, describe, expect, it } from "vitest";
import { http } from "msw";
import { setupServer } from "msw/node";
import { API_BASE_URL } from "@/api/config";
import {
  fetchExperimentDetail,
  fetchExperimentTemplate,
  listExperimentMaterials,
  MATERIAL_KIND_LABEL,
  SECTION_ANSWER_TYPES,
  SECTION_ANSWER_TYPE_LABEL,
} from "@/api/modules/experiments";
import { fail, ok } from "@/mocks/envelope";
import { useSession } from "@/stores/session";
import type { Identity } from "@/stores/session";

const IDENTITY: Identity = {
  user_id: 1001,
  name: "张三",
  role: "STUDENT",
  class_ids: [],
  course_ids: [],
};

const server = setupServer();

beforeAll(() => {
  server.listen({ onUnhandledRequest: "error" });
  useSession.getState().setSession("tok-1", IDENTITY);
});
afterEach(() => server.resetHandlers());
afterAll(() => {
  useSession.getState().clear();
  server.close();
});

describe("experiments 读侧契约（草案端点，定稿归 #7/#16/#17）", () => {
  it("详情、模板、素材命中各自路径并解出信封 data", async () => {
    const urls: string[] = [];
    server.use(
      http.get(`${API_BASE_URL}/experiments/5`, ({ request }) => {
        urls.push(request.url);
        return ok({ id: 5, title: "实验一", status: "PUBLISHED", max_score: 100 });
      }),
      http.get(`${API_BASE_URL}/experiments/5/template`, ({ request }) => {
        urls.push(request.url);
        return ok({ id: 16, experiment_id: 5, name: "模板", version: 2, sections: [] });
      }),
      http.get(`${API_BASE_URL}/experiments/5/materials`, ({ request }) => {
        urls.push(request.url);
        return ok({ items: [], total: 0, page: 1, page_size: 20 });
      }),
    );

    await expect(fetchExperimentDetail(5)).resolves.toMatchObject({ id: 5 });
    await expect(fetchExperimentTemplate(5)).resolves.toMatchObject({ version: 2 });
    await expect(listExperimentMaterials(5)).resolves.toMatchObject({ page: 1 });
    expect(urls).toEqual([
      `${API_BASE_URL}/experiments/5`,
      `${API_BASE_URL}/experiments/5/template`,
      `${API_BASE_URL}/experiments/5/materials?page=1&page_size=20`,
    ]);
  });

  it("素材列表默认带分页参数，显式 query 覆盖默认值", async () => {
    let url = "";
    server.use(
      http.get(`${API_BASE_URL}/experiments/6/materials`, ({ request }) => {
        url = request.url;
        return ok({ items: [], total: 0, page: 3, page_size: 5 });
      }),
    );
    await listExperimentMaterials(6, { page: 3, page_size: 5 });
    expect(url).toBe(`${API_BASE_URL}/experiments/6/materials?page=3&page_size=5`);
  });

  it("未下发实验的模板缺失走 404 分支，页面据此显示空态", async () => {
    server.use(
      http.get(`${API_BASE_URL}/experiments/9/template`, () =>
        fail(404, "TEMPLATE_NOT_FOUND", "该实验尚未确认报告模板"),
      ),
    );
    await expect(fetchExperimentTemplate(9)).rejects.toMatchObject({ code: "TEMPLATE_NOT_FOUND" });
  });

  it("七种作答类型与四类素材都有中文显示口径", () => {
    expect(SECTION_ANSWER_TYPES).toHaveLength(7);
    for (const type of SECTION_ANSWER_TYPES) {
      expect(SECTION_ANSWER_TYPE_LABEL[type].length).toBeGreaterThan(0);
    }
    for (const kind of ["COURSEWARE", "GUIDE", "REFERENCE", "DATASET"]) {
      expect(MATERIAL_KIND_LABEL[kind]).toBeTruthy();
    }
  });
});
