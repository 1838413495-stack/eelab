// @vitest-environment jsdom
import { App } from "antd";
import type { ReactNode } from "react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ApiError } from "@/api/envelope";
import { fetchExperimentTemplate } from "@/api/modules/experiments";
import { fetchReportDetail, fetchReportVersion, listReportVersions, rollbackReport, submitReport } from "@/api/modules/reports";
import type { ReportDetailOut } from "@/api/modules/reports";
import StudentReportPage from "@/pages/StudentReportPage";

// 只替网络出入口，页面与状态判定跑真实代码；msw 的 node 拦截在 jsdom 里不走 fetch 链。
vi.mock("@/api/modules/reports", async (importOriginal) => {
  const actual = await importOriginal<Record<string, unknown>>();
  return {
    ...actual,
    fetchReportDetail: vi.fn(),
    fetchReportVersion: vi.fn(),
    listReportVersions: vi.fn(),
    submitReport: vi.fn(),
    withdrawReport: vi.fn(),
    rollbackReport: vi.fn(),
  };
});
vi.mock("@/api/modules/experiments", async (importOriginal) => {
  const actual = await importOriginal<Record<string, unknown>>();
  return { ...actual, fetchExperimentTemplate: vi.fn() };
});

const DETAIL = {
  id: 301,
  experiment_id: 5,
  student_id: 1001,
  template_id: 16,
  title: "实验一 · 单级共射放大电路报告",
  status: "DRAFT",
  source: "ONLINE",
  latest_version: 2,
  submitted_version: null,
  parse_attempts: 0,
  submitted_at: null,
  returned_at: null,
  import_batch_id: null,
  created_at: "2026-11-04T19:05:00.000Z",
  updated_at: "2026-11-12T21:30:00.000Z",
  // 生效模板 4 个必要项里只填了 purpose、principle：确认框应报 2/4。
  content: {
    sections: {
      purpose: { text: "验证静态工作点对波形的影响。" },
      principle: { text: "共射电路在中频段增益约为 -Rc/rbe。" },
    },
  },
  anomalies: [],
} as unknown as ReportDetailOut;

const SECTIONS = [
  { id: 101, key: "purpose", title: "实验目的", answer_type: "TEXT", required: true, sort_order: 1 },
  { id: 102, key: "principle", title: "实验原理", answer_type: "TEXT", required: true, sort_order: 2 },
  { id: 103, key: "data", title: "数据记录", answer_type: "DATA_TABLE", required: true, sort_order: 3 },
  { id: 104, key: "analysis", title: "结果分析", answer_type: "TEXT", required: false, sort_order: 4 },
  { id: 105, key: "conclusion", title: "结论", answer_type: "TEXT", required: true, sort_order: 5 },
];

function template(sections: unknown[]) {
  return {
    id: 16,
    experiment_id: 5,
    name: "实验一 单级共射放大电路 报告模板",
    instructions: "必要项未填写仍可保存草稿。",
    sections,
    source: "TEACHER_AUTHORED",
    status: "CONFIRMED",
    version: 2,
    confirmed_at: null,
    confirmed_by: null,
    task_understanding_job_id: null,
  };
}

const templateError = new ApiError({
  kind: "http",
  code: "COMMON_INTERNAL_ERROR",
  httpStatus: 500,
  message: "模板服务暂不可用",
});

function renderReportPage() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  const WithApp = ({ children }: { children: ReactNode }) => <App>{children}</App>;
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={["/student/reports/301"]}>
        <WithApp>
          <Routes>
            <Route path="/student/reports/:reportId" element={<StudentReportPage />} />
          </Routes>
        </WithApp>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

// jsdom 不提供 matchMedia，antd 的响应式断点（Descriptions 等）会直接抛错。
beforeAll(() => {
  Object.defineProperty(window, "matchMedia", {
    writable: true,
    value: (query: string) =>
      ({
        matches: false,
        media: query,
        onchange: null,
        addListener: () => {},
        removeListener: () => {},
        addEventListener: () => {},
        removeEventListener: () => {},
        dispatchEvent: () => false,
      }) as unknown as MediaQueryList,
  });
});

async function submitButton() {  const button = await screen.findByRole("button", { name: /提交报告/ });
  return button as HTMLButtonElement;
}

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("报告页的提交门槛（#21 复核：不清楚要求就不能提交）", () => {
  it("模板加载成功时按钮可用，确认框报出必要项完成度", async () => {
    vi.mocked(fetchReportDetail).mockResolvedValue(DETAIL);
    vi.mocked(listReportVersions).mockResolvedValue({ items: [], total: 0, page: 1, page_size: 20 });
    vi.mocked(fetchExperimentTemplate).mockResolvedValue(template(SECTIONS) as never);

    renderReportPage();
    const submit = await submitButton();
    await waitFor(() => expect(submit.disabled).toBe(false));

    fireEvent.click(submit);
    const dialog = await screen.findByRole("dialog");
    // 曾经这里在模板没到手时也照样弹出"必要项 0/0"，学生看不到要求就能确认提交。
    expect(within(dialog).getByText(/必要项 2\/4/)).toBeTruthy();
    expect(within(dialog).getByText(/仍有必要项未填写/)).toBeTruthy();
  });

  it("模板请求失败时禁用提交、给出可重试错误，确认框不会出现", async () => {
    vi.mocked(fetchReportDetail).mockResolvedValue(DETAIL);
    vi.mocked(listReportVersions).mockResolvedValue({ items: [], total: 0, page: 1, page_size: 20 });
    vi.mocked(fetchExperimentTemplate).mockRejectedValue(templateError);
    vi.mocked(submitReport).mockResolvedValue(DETAIL as never);

    renderReportPage();
    const submit = await submitButton();
    await waitFor(() => expect(submit.disabled).toBe(true));
    expect(await screen.findByText(/生效模板）未加载成功/)).toBeTruthy();
    expect(await screen.findByText(/code=COMMON_INTERNAL_ERROR/)).toBeTruthy();

    fireEvent.click(submit);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(submitReport).not.toHaveBeenCalled();

    const retry = await screen.findByRole("button", { name: /重试加载要求/ });
    fireEvent.click(retry);
    await waitFor(() =>
      expect(vi.mocked(fetchExperimentTemplate).mock.calls.length).toBeGreaterThan(1),
    );
  });

  it("重试成功后按钮恢复可用", async () => {
    vi.mocked(fetchReportDetail).mockResolvedValue(DETAIL);
    vi.mocked(listReportVersions).mockResolvedValue({ items: [], total: 0, page: 1, page_size: 20 });
    vi.mocked(fetchExperimentTemplate)
      .mockRejectedValueOnce(templateError)
      .mockResolvedValue(template(SECTIONS) as never);

    renderReportPage();
    const submit = await submitButton();
    await waitFor(() => expect(submit.disabled).toBe(true));

    fireEvent.click(await screen.findByRole("button", { name: /重试加载要求/ }));
    await waitFor(() => expect(submit.disabled).toBe(false));
  });

  it("生效模板确实没有必要项时说清楚，而不是显示 0/0", async () => {
    vi.mocked(fetchReportDetail).mockResolvedValue(DETAIL);
    vi.mocked(listReportVersions).mockResolvedValue({ items: [], total: 0, page: 1, page_size: 20 });
    vi.mocked(fetchExperimentTemplate).mockResolvedValue(template([]) as never);

    renderReportPage();
    const submit = await submitButton();
    await waitFor(() => expect(submit.disabled).toBe(false));

    fireEvent.click(submit);
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(/未标必要项/)).toBeTruthy();
    expect(within(dialog).queryByText(/0\/0/)).toBeNull();
  });
});

describe("版本回滚（#22 切片④）", () => {
  const VERSIONS = {
    items: [
      { id: 1, version: 1, kind: "DRAFT", created_at: "2026-11-05T09:00:00.000Z" },
      { id: 2, version: 2, kind: "DRAFT", created_at: "2026-11-06T09:00:00.000Z" },
    ],
    total: 2,
    page: 1,
    page_size: 20,
  };

  it("草稿看旧版时可回到那一版，调用的是回滚而不是覆盖历史", async () => {
    vi.mocked(fetchReportDetail).mockResolvedValue(DETAIL);
    vi.mocked(listReportVersions).mockResolvedValue(VERSIONS as never);
    vi.mocked(fetchExperimentTemplate).mockResolvedValue(template(SECTIONS) as never);
    vi.mocked(fetchReportVersion).mockResolvedValue({
      id: 1,
      report_id: 301,
      version: 1,
      kind: "DRAFT",
      content: { sections: { purpose: { text: "旧版内容。" } } },
      content_hash: null,
      file_id: null,
      created_by: 1001,
      created_at: "2026-11-05T09:00:00.000Z",
      updated_at: "2026-11-05T09:00:00.000Z",
    } as never);
    vi.mocked(rollbackReport).mockResolvedValue(DETAIL as never);

    renderReportPage();
    const views = await screen.findAllByRole("button", { name: "查看" });
    fireEvent.click(views[0]);
    expect(await screen.findByText("旧版内容。")).toBeTruthy();

    fireEvent.click(await screen.findByRole("button", { name: "回到这一版" }));
    const dialogs = await screen.findAllByRole("dialog");
    const confirm = dialogs[dialogs.length - 1];
    expect(within(confirm).getByText(/版本历史不会删除/)).toBeTruthy();
    fireEvent.click(within(confirm).getByRole("button", { name: "确认回到" }));

    await waitFor(() => expect(vi.mocked(rollbackReport)).toHaveBeenCalledWith(301, 1));
  });

  it("看最新版时不给回滚入口", async () => {
    vi.mocked(fetchReportDetail).mockResolvedValue(DETAIL);
    vi.mocked(listReportVersions).mockResolvedValue(VERSIONS as never);
    vi.mocked(fetchExperimentTemplate).mockResolvedValue(template(SECTIONS) as never);
    vi.mocked(fetchReportVersion).mockResolvedValue({
      id: 2,
      report_id: 301,
      version: 2,
      kind: "DRAFT",
      content: { sections: { purpose: { text: "最新版内容。" } } },
      content_hash: null,
      file_id: null,
      created_by: 1001,
      created_at: "2026-11-06T09:00:00.000Z",
      updated_at: "2026-11-06T09:00:00.000Z",
    } as never);

    renderReportPage();
    const views = await screen.findAllByRole("button", { name: "查看" });
    fireEvent.click(views[1]);
    expect(await screen.findByText("最新版内容。")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "回到这一版" })).toBeNull();
  });
});
