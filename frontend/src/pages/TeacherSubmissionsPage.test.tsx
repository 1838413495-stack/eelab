// @vitest-environment jsdom
import { App } from "antd";
import type { ReactNode } from "react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { listAllExperiments } from "@/api/modules/experiments";
import { listAllClasses, listAllClassStudents, listCourses } from "@/api/modules/teaching";
import {
  listAllReportAnomalies,
  listAllReports,
  listAllRosterGaps,
} from "@/api/modules/reports";
import TeacherSubmissionsPage from "@/pages/TeacherSubmissionsPage";

vi.mock("@/api/modules/experiments", async (importOriginal) => {
  const actual = await importOriginal<Record<string, unknown>>();
  return { ...actual, listAllExperiments: vi.fn() };
});
vi.mock("@/api/modules/teaching", async (importOriginal) => {
  const actual = await importOriginal<Record<string, unknown>>();
  return {
    ...actual,
    listCourses: vi.fn(),
    listAllClasses: vi.fn(),
    listAllClassStudents: vi.fn(),
  };
});
vi.mock("@/api/modules/reports", async (importOriginal) => {
  const actual = await importOriginal<Record<string, unknown>>();
  return {
    ...actual,
    listAllReports: vi.fn(),
    listAllRosterGaps: vi.fn(),
    listAllReportAnomalies: vi.fn(),
  };
});

function renderPage() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  const WithApp = ({ children }: { children: ReactNode }) => <App>{children}</App>;
  return render(
    <QueryClientProvider client={client}>
      <WithApp>
        <TeacherSubmissionsPage />
      </WithApp>
    </QueryClientProvider>,
  );
}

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
  class Observer {
    observe(): void {}

    unobserve(): void {}

    disconnect(): void {}
  }
  vi.stubGlobal("ResizeObserver", Observer);
});

function stub() {
  vi.mocked(listCourses).mockResolvedValue({
    items: [
      {
        id: 7,
        code: "EE201",
        name: "模拟电子技术",
        description: null,
        department: null,
        academic_year: "2026-2027",
        semester: 1,
        status: "ACTIVE",
        created_at: "2026-09-01T08:00:00.000Z",
        updated_at: "2026-09-01T08:00:00.000Z",
      },
    ],
    total: 1,
    page: 1,
    page_size: 20,
  } as never);
  vi.mocked(listAllExperiments).mockResolvedValue({
    items: [
      {
        experiment_id: 5,
        course_id: 7,
        title: "实验一 · 单级共射放大电路",
        status: "PUBLISHED",
        due_at: null,
      },
    ],
    total: 1,
    truncated: false,
  } as never);
  vi.mocked(listAllClasses).mockResolvedValue({
    items: [{ id: 1, course_id: 7, name: "电子2401班", status: "ACTIVE", teachers: [] }],
    total: 1,
    truncated: false,
  } as never);
  vi.mocked(listAllClassStudents).mockResolvedValue({
    items: [
      { student_id: 1001, student_no: "20260001", name: "演示学生" },
      { student_id: 1002, student_no: "20260002", name: "演示学生二" },
    ],
    total: 2,
    truncated: false,
  } as never);
  vi.mocked(listAllRosterGaps).mockResolvedValue({
    items: [
      {
        student_id: 1002,
        student_no: "20260002",
        name: "演示学生二",
        report_id: null,
        report_status: null,
      },
    ],
    total: 1,
    truncated: false,
  } as never);
  vi.mocked(listAllReportAnomalies).mockResolvedValue({
    items: [
      {
        id: 9001,
        report_id: 303,
        kind: "PARSE_FAILED",
        status: "OPEN",
        error_code: "REPORT_PARSE_UNWIRED",
        note: null,
        resolved_at: null,
        resolved_by: null,
        created_at: "2026-11-15T10:00:00.000Z",
      },
    ],
    total: 1,
    truncated: false,
  } as never);
  vi.mocked(listAllReports).mockResolvedValue({
    items: [
      {
        id: 303,
        experiment_id: 5,
        student_id: 1001,
        title: "实验三 · 差分放大电路数据记录",
        status: "AWAITING_REVIEW",
        source: "ONLINE",
        latest_version: 3,
        submitted_version: 3,
        submitted_at: "2026-11-11T15:40:00.000Z",
        returned_at: null,
        import_batch_id: null,
        template_id: 16,
        created_at: "2026-11-09T09:00:00.000Z",
        updated_at: "2026-11-11T15:40:00.000Z",
      },
      {
        id: 301,
        experiment_id: 5,
        student_id: 1001,
        title: "实验一 · 单级共射放大电路报告",
        status: "DRAFT",
        source: "ONLINE",
        latest_version: 2,
        submitted_version: null,
        submitted_at: null,
        returned_at: null,
        import_batch_id: null,
        template_id: 16,
        created_at: "2026-11-04T19:05:00.000Z",
        updated_at: "2026-11-12T21:30:00.000Z",
      },
    ],
    total: 2,
    truncated: false,
  } as never);
}

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("教师提交管理台（#28）", () => {
  it("默认实验落第一项，未提交名单区分名单与报告现状", async () => {
    stub();
    renderPage();

    expect(await screen.findByText("提交管理")).toBeTruthy();
    expect(await screen.findByText("演示学生二")).toBeTruthy();
    expect(await screen.findByText("从未创建")).toBeTruthy();
    expect(screen.getByText(/未提交 1/)).toBeTruthy();
  });

  it("异常视图列出类型与错误码，并给处理入口", async () => {
    stub();
    renderPage();

    fireEvent.click(await screen.findByRole("tab", { name: "异常" }));
    expect(await screen.findByText("解析异常")).toBeTruthy();
    expect(await screen.findByText("REPORT_PARSE_UNWIRED")).toBeTruthy();
    expect(screen.getAllByRole("button", { name: "标记已处理" }).length).toBeGreaterThan(0);
  });

  it("待复核视图按状态过滤，并显示退回/确认动作", async () => {
    stub();
    renderPage();

    fireEvent.click(await screen.findByRole("tab", { name: "待复核" }));
    expect(await screen.findByText("实验三 · 差分放大电路数据记录")).toBeTruthy();
    expect(screen.queryByText("实验一 · 单级共射放大电路报告")).toBeNull();
    expect(screen.getAllByRole("button", { name: "退回" }).length).toBeGreaterThan(0);
    expect(screen.getAllByRole("button", { name: "确认" }).length).toBeGreaterThan(0);

    fireEvent.click(screen.getAllByRole("button", { name: "退回" })[0]);
    await waitFor(() => expect(screen.getByText("退回修改")).toBeTruthy());
    fireEvent.click(screen.getByRole("button", { name: /取\s*消/ }));
  });

  it("实验未就绪时不给导入入口", async () => {
    stub();
    vi.mocked(listAllExperiments).mockResolvedValue({ items: [], total: 0, truncated: false } as never);
    renderPage();

    expect(await screen.findByText("先选择一个实验")).toBeTruthy();
    expect(
      (screen.getByRole("button", { name: "导入历史报告" }) as HTMLButtonElement).disabled,
    ).toBe(true);
  });
});
