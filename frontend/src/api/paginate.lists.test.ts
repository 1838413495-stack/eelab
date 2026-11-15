import { afterEach, afterAll, beforeAll, describe, expect, it } from "vitest";
import { setupServer } from "msw/node";
import { listAllExperiments, listExperiments } from "@/api/modules/experiments";
import { listAllReports } from "@/api/modules/reports";
import { buildTasks, taskAction } from "@/features/studentTasks";
import { experimentsHandlers } from "@/mocks/handlers/experiments";
import { reportsHandlers } from "@/mocks/handlers/reports";
import { useSession } from "@/stores/session";
import type { Identity } from "@/stores/session";

/**
 * 分页收集打在真实 mock 端点上（#21 复核）：页面只发一次 listExperiments() 时，
 * 第 1 页之后的实验不出现、其报告被 join 成"尚未创建"。这里用小页长把跨页情形跑成真请求。
 */

const IDENTITY: Identity = {
  user_id: 1001,
  name: "张三",
  role: "STUDENT",
  class_ids: [3],
  course_ids: [7],
};

const server = setupServer(...experimentsHandlers, ...reportsHandlers);

beforeAll(() => {
  server.listen({ onUnhandledRequest: "error" });
  // mock 的鉴权只认令牌形状 mock.<ROLE>.<user_id>，与 handlers/auth.ts 的 ACCOUNTS 对齐。
  useSession.getState().setSession("mock.STUDENT.1001", IDENTITY);
});
afterEach(() => server.resetHandlers());
afterAll(() => {
  useSession.getState().clear();
  server.close();
});

describe("学生任务列表的全量取数", () => {
  it("逐页收集实验，小页长也能取到全部 7 项", async () => {
    const collected = await listAllExperiments(undefined, { pageSize: 2 });
    expect(collected.total).toBe(7);
    expect(collected.truncated).toBe(false);
    expect(collected.items.map((row) => row.experiment_id)).toEqual([5, 6, 7, 8, 9, 10, 11]);
  });

  it("逐页收集我的报告，第 3 页的报告也在", async () => {
    const collected = await listAllReports({}, { pageSize: 2 });
    // 307 是 #29 给演示学生 1001 种的待评阅报告：同一实验并存草稿与提交版，队列故事要用。
    expect(collected.total).toBe(6);
    expect(collected.truncated).toBe(false);
    expect(collected.items.map((row) => row.id).sort((a, b) => a - b)).toEqual([
      301, 302, 303, 304, 305, 307,
    ]);
  });

  it("join 后每条任务的报告都在：最后一页的实验不会显示成尚未创建", async () => {
    const experiments = await listAllExperiments(undefined, { pageSize: 2 });
    const reports = await listAllReports({}, { pageSize: 2 });
    const tasks = buildTasks(experiments.items, reports.items);

    const last = tasks.find((task) => task.experiment.experiment_id === 11);
    expect(last?.report?.id).toBe(305);
    expect(taskAction(last!).label).toBe("查看反馈");

    // 只有真没建报告的实验才是"查看要求"（实验九未下发、实验六 10 无报告）。
    const noReport = tasks.filter((task) => !task.report).map((task) => task.experiment.experiment_id);
    expect(noReport).toEqual([9, 10]);
    expect(tasks.filter((task) => task.report)).toHaveLength(5);
  });

  it("越界页码返回空 items 而非报错（契约第 7 节）", async () => {
    const page = await listExperiments(undefined, 99, 2);
    expect(page.items).toHaveLength(0);
    expect(page.total).toBe(7);
    expect(page.page).toBe(99);
  });
});
