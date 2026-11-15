// @vitest-environment jsdom
import { App } from "antd";
import type { ReactNode } from "react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  listAllClassStudents,
  listAllClasses,
  listAllCourses,
} from "@/api/modules/teaching";
import { listAllUsers } from "@/api/modules/users";
import { listOperationLogs } from "@/api/modules/operationLogs";
import AdminHome from "@/pages/AdminHome";

vi.mock("@/api/modules/teaching", async (importOriginal) => {
  const actual = await importOriginal<Record<string, unknown>>();
  return { ...actual, listAllCourses: vi.fn(), listAllClasses: vi.fn(), listAllClassStudents: vi.fn() };
});
vi.mock("@/api/modules/users", async (importOriginal) => {
  const actual = await importOriginal<Record<string, unknown>>();
  return { ...actual, listAllUsers: vi.fn() };
});
vi.mock("@/api/modules/operationLogs", async (importOriginal) => {
  const actual = await importOriginal<Record<string, unknown>>();
  return { ...actual, listOperationLogs: vi.fn() };
});

function renderPage() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  const WithApp = ({ children }: { children: ReactNode }) => <App>{children}</App>;
  return render(
    <QueryClientProvider client={client}>
      <WithApp>
        <AdminHome />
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

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

function stub() {
  vi.mocked(listAllUsers).mockResolvedValue({
    items: [
      {
        id: 1001,
        name: "演示学生",
        student_no: "20260001",
        email: "student@example.edu",
        phone: null,
        role: "STUDENT",
        status: "ACTIVE",
        last_login_at: null,
        created_at: "2026-09-01T08:00:00.000Z",
      },
      {
        id: 2001,
        name: "演示教师",
        student_no: null,
        email: null,
        phone: null,
        role: "TEACHER",
        status: "ACTIVE",
        last_login_at: null,
        created_at: "2026-09-01T08:00:00.000Z",
      },
    ],
    total: 2,
    truncated: false,
  } as never);
  vi.mocked(listAllCourses).mockResolvedValue({
    items: [
      {
        id: 7,
        code: "EE201",
        name: "模拟电子技术",
        description: null,
        department: "电子工程系",
        academic_year: "2026-2027",
        semester: 1,
        status: "ACTIVE",
        created_at: "2026-09-01T08:00:00.000Z",
        updated_at: "2026-09-01T08:00:00.000Z",
      },
    ],
    total: 1,
    truncated: false,
  } as never);
  vi.mocked(listAllClasses).mockResolvedValue({
    items: [
      {
        id: 1,
        course_id: 7,
        name: "电子2401班",
        status: "ACTIVE",
        teachers: [],
        created_at: "2026-09-01T08:00:00.000Z",
        updated_at: "2026-09-01T08:00:00.000Z",
      },
    ],
    total: 1,
    truncated: false,
  } as never);
  vi.mocked(listAllClassStudents).mockResolvedValue({
    items: [],
    total: 0,
    truncated: false,
  } as never);
  vi.mocked(listOperationLogs).mockResolvedValue({
    items: [
      {
        id: 1,
        actor_user_id: 1,
        actor_name: "演示管理员",
        actor_role: "ADMIN",
        action: "user.create",
        target_type: "user",
        target_id: 1001,
        request_id: "req-1",
        detail: { role: "STUDENT" },
        created_at: "2026-11-15T10:00:00.000Z",
      },
    ],
    total: 1,
    page: 1,
    page_size: 20,
  } as never);
}

describe("管理员工作区（#31）", () => {
  it("四个页签默认落在用户与角色，列表显示账号", async () => {
    stub();
    renderPage();

    expect(await screen.findByText("用户与教学组织")).toBeTruthy();
    expect(await screen.findByText("演示学生")).toBeTruthy();
    expect(screen.getByRole("tab", { name: "课程" })).toBeTruthy();
    expect(screen.getByRole("tab", { name: "教学班" })).toBeTruthy();
    expect(screen.getByRole("tab", { name: "操作记录" })).toBeTruthy();
    expect(screen.getByText("共 2 个账号")).toBeTruthy();
  });

  it("课程与教学班页签显示组织信息", async () => {
    stub();
    renderPage();

    fireEvent.click(await screen.findByRole("tab", { name: "课程" }));
    expect(await screen.findByText(/模拟电子技术/)).toBeTruthy();

    fireEvent.click(screen.getByRole("tab", { name: "教学班" }));
    expect(await screen.findByText("电子2401班")).toBeTruthy();
  });

  it("操作记录页签把动作与对象翻成中文", async () => {
    stub();
    renderPage();

    fireEvent.click(await screen.findByRole("tab", { name: "操作记录" }));
    expect(await screen.findByText("新建账号")).toBeTruthy();
    expect(await screen.findByText("账号 #1001")).toBeTruthy();
    expect(screen.getByText("演示管理员")).toBeTruthy();
  });
});
