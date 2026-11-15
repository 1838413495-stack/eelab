// @vitest-environment jsdom
import { App } from "antd";
import type { ReactNode } from "react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fetchExperimentDetail, fetchExperimentTemplate } from "@/api/modules/experiments";
import { fetchReportDetail, saveReportDraft } from "@/api/modules/reports";
import type { DraftOut, ReportDetailOut } from "@/api/modules/reports";
import { draftBufferKey } from "@/hooks/useDraftAutosave";
import { useSession } from "@/stores/session";
import StudentReportEditorPage from "@/pages/StudentReportEditorPage";

// 与 #21 的页面测试同一套打法：只替网络出入口，页面、schema、命令都跑真实代码。
vi.mock("@/api/modules/reports", async (importOriginal) => {
  const actual = await importOriginal<Record<string, unknown>>();
  return { ...actual, fetchReportDetail: vi.fn(), saveReportDraft: vi.fn() };
});
vi.mock("@/api/modules/experiments", async (importOriginal) => {
  const actual = await importOriginal<Record<string, unknown>>();
  return {
    ...actual,
    fetchExperimentTemplate: vi.fn(),
    fetchExperimentDetail: vi.fn(),
  };
});

const SECTIONS = [
  { id: 101, key: "purpose", title: "实验目的", guidance: null, answer_type: "TEXT", required: true, sort_order: 1 },
  { id: 102, key: "principle", title: "实验原理", guidance: null, answer_type: "TEXT", required: true, sort_order: 2 },
  { id: 103, key: "data", title: "数据记录", guidance: null, answer_type: "DATA_TABLE", required: true, sort_order: 3 },
  { id: 104, key: "analysis", title: "结果分析", guidance: null, answer_type: "TEXT", required: false, sort_order: 4 },
  { id: 105, key: "conclusion", title: "结论", guidance: null, answer_type: "TEXT", required: true, sort_order: 5 },
];

/** 块形状正文：purpose 与 principle 已填，data 与 conclusion 还缺 → 必要项 2/4。 */
const BLOCK_CONTENT = {
  sections: {
    purpose: { blocks: [{ block_id: "b1", kind: "TEXT", text: "验证静态工作点对波形的影响。" }] },
    principle: {
      blocks: [
        { block_id: "b2", kind: "TEXT", text: "共射电路中频增益约 -Rc/rbe。" },
        { block_id: "b3", kind: "FORMULA", src: "A_v \\approx -\\frac{R_c}{r_{be}}" },
      ],
    },
  },
};

function report(status: string, content: unknown): ReportDetailOut {
  return {
    id: 301,
    experiment_id: 5,
    student_id: 1001,
    template_id: 16,
    title: "实验一 · 单级共射放大电路报告",
    status,
    source: "ONLINE",
    latest_version: 2,
    submitted_version: null,
    parse_attempts: 0,
    submitted_at: null,
    returned_at: null,
    import_batch_id: null,
    created_at: "2026-11-04T19:05:00.000Z",
    updated_at: "2026-11-12T21:30:00.000Z",
    content,
    anomalies: [],
  } as unknown as ReportDetailOut;
}

function renderEditorPage() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  const WithApp = ({ children }: { children: ReactNode }) => <App>{children}</App>;
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={["/student/reports/301/edit"]}>
        <WithApp>
          <Routes>
            <Route path="/student/reports/:reportId/edit" element={<StudentReportEditorPage />} />
          </Routes>
        </WithApp>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

// jsdom 不提供 matchMedia，antd 的响应式组件会直接抛错。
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
  // 插入菜单的 Dropdown 靠它量宽度。
  class Observer {
    observe(): void {}

    unobserve(): void {}

    disconnect(): void {}
  }
  vi.stubGlobal("ResizeObserver", Observer);
});

function stubLoad(status = "DRAFT", content: unknown = BLOCK_CONTENT) {
  vi.mocked(fetchReportDetail).mockResolvedValue(report(status, content));
  vi.mocked(fetchExperimentTemplate).mockResolvedValue({
    id: 16,
    experiment_id: 5,
    name: "实验一 报告模板",
    instructions: null,
    sections: SECTIONS,
    source: "TEACHER_AUTHORED",
    status: "CONFIRMED",
    version: 2,
    confirmed_at: null,
    confirmed_by: null,
    task_understanding_job_id: null,
  } as never);
  vi.mocked(fetchExperimentDetail).mockResolvedValue({
    id: 5,
    title: "实验一 · 单级共射放大电路",
    due_at: "2026-11-20T23:59:00.000Z",
    status: "PUBLISHED",
  } as never);
}

function savedDraft(): DraftOut {
  return {
    report_id: 301,
    version: 3,
    saved_at: "2026-11-15T10:32:00.000Z",
    coalesced: true,
    status: "DRAFT",
  };
}

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  sessionStorage.clear();
});

describe("撰写视图的三栏（#34 信息架构 + #22 编辑器）", () => {
  it("大纲列出生效模板章节，正文渲染出已写的块", async () => {
    stubLoad();
    renderEditorPage();

    const outline = await screen.findByText("章节大纲");
    expect(outline).toBeTruthy();
    const outlineCol = outline.closest(".eelab-editor-side") as HTMLElement;
    for (const title of ["实验目的", "实验原理", "数据记录", "结果分析", "结论"]) {
      // 大纲每章一条；正文头另有一条，缺项还会在右栏点名，所以按栏数而不按全页数。
      expect(within(outlineCol).getAllByText(title)).toHaveLength(1);
      expect(document.querySelectorAll(".eelab-editor-section-title")).toHaveLength(5);
    }
    expect(screen.getByText("验证静态工作点对波形的影响。")).toBeTruthy();
    expect(document.querySelectorAll(".eelab-editor-section")).toHaveLength(5);
  });

  it("门槛按 answer_type 判定：缺数据表格与结论就说清楚还差什么", async () => {
    stubLoad();
    renderEditorPage();

    const panel = await screen.findByText("必要项 2/4");
    expect(panel).toBeTruthy();
    expect(await screen.findByText("数据记录：还缺一个数据表格内容块")).toBeTruthy();
    expect(await screen.findByText("结论：还缺一个文本内容块")).toBeTruthy();
    expect((await screen.findAllByRole("button", { name: /定位过去/ })).length).toBe(2);
  });

  it("legacy 纯文正文照样进得了编辑器，不被读成空报告", async () => {
    stubLoad("DRAFT", { sections: { purpose: { text: "验证增益。" } } });
    renderEditorPage();

    expect(await screen.findByText("验证增益。")).toBeTruthy();
    expect(await screen.findByText("必要项 1/4")).toBeTruthy();
  });

  it("非可编辑状态给解释的只读态，正文不可写", async () => {
    stubLoad("AWAITING_REVIEW", BLOCK_CONTENT);
    renderEditorPage();

    expect(await screen.findByText("当前状态只能查看，不能撰写")).toBeTruthy();
    expect(await screen.findByText(/只有草稿、退回修改与已撤回可以改/)).toBeTruthy();
    const editable = await screen.findByText("验证静态工作点对波形的影响。");
    expect(editable.closest('[contenteditable="true"]')).toBeNull();
    // 只读态不该给"定位过去"的行动入口之外的写操作暗示。
    expect(within(document.body).queryByText("必要项 2/4")).toBeTruthy();
  });

  it("点大纲条目把光标落到对应章节", async () => {
    stubLoad();
    renderEditorPage();

    const outline = await screen.findByText("章节大纲");
    const outlineCol = outline.closest(".eelab-editor-side") as HTMLElement;
    const outlineButton = within(outlineCol).getByText("数据记录").closest("button");
    expect(outlineButton).toBeTruthy();
    fireEvent.click(outlineButton as HTMLButtonElement);
    // Tiptap 的 focus 排在下一帧，所以等一帧而不是断同步态：落到章节就是把光标写进正文，点完能直接敲字。
    await waitFor(() => expect(document.activeElement?.closest(".eelab-editor-main")).toBeTruthy());
  });
});

describe("草稿自动保存（#22 切片④）", () => {
  it("块改动马上进入待保存，停手 2 秒后真的发出保存请求", async () => {
    stubLoad();
    vi.mocked(saveReportDraft).mockResolvedValue(savedDraft());
    renderEditorPage();

    await waitFor(() => expect(document.querySelector('[data-section-key="purpose"]')).toBeTruthy());
    const section = document.querySelector('[data-section-key="purpose"]') as HTMLElement;
    fireEvent.click(within(section).getByText("+ 插入内容块"));
    fireEvent.click(await screen.findByRole("menuitem", { name: /^公式/ }));

    // 不谎报"已保存"：事务发生的那一刻只承诺"待保存"。
    expect(await screen.findByText("有改动待保存…")).toBeTruthy();
    await waitFor(() => expect(vi.mocked(saveReportDraft)).toHaveBeenCalledTimes(1), { timeout: 4_000 });
    expect(await screen.findByText(/已自动保存 \d{2}:\d{2}/)).toBeTruthy();
    expect(screen.queryByText("有改动待保存…")).toBeNull();
  });

  it("刷新后恢复未上云的正文并提示正在补存", async () => {
    stubLoad();
    vi.mocked(saveReportDraft).mockResolvedValue(savedDraft());
    sessionStorage.setItem(
      draftBufferKey(301),
      JSON.stringify({
        saved_at: Date.now(),
        content: { sections: { purpose: { blocks: [{ block_id: "b9", kind: "TEXT", text: "刷新前刚写的补充。" }] } } },
      }),
    );
    renderEditorPage();

    expect(await screen.findByText("已恢复上次未保存的改动")).toBeTruthy();
    expect(await screen.findByText("刷新前刚写的补充。")).toBeTruthy();
    expect(await screen.findByText("有改动待保存…")).toBeTruthy();
  });

  it("只读态不显示保存入口，也不排保存", async () => {
    stubLoad("AWAITING_REVIEW", BLOCK_CONTENT);
    renderEditorPage();

    expect(await screen.findByText("当前状态只能查看，不能撰写")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "保存并前往提交" })).toBeNull();
  });
});

describe("辅助检查面板（#24）", () => {
  const CHECK_CONTENT = {
    sections: {
      purpose: { blocks: [{ block_id: "b1", kind: "TEXT", text: "验证静态工作点。" }] },
      data: {
        blocks: [
          { block_id: "tbl", kind: "DATA_TABLE", caption: "工作点", head: ["测量点", "UCE"], rows: [["Q1", "3.84"], ["Q2", ""]] },
        ],
      },
    },
  };

  function login() {
    useSession.setState({
      token: "t",
      identity: { user_id: 1001, name: "演示学生", role: "STUDENT", class_ids: [1], course_ids: [1] },
    });
  }

  it("列出建议并可忽略/恢复，忽略记录随自动保存写进正文", async () => {
    login();
    stubLoad("DRAFT", CHECK_CONTENT);
    vi.mocked(saveReportDraft).mockResolvedValue(savedDraft());
    renderEditorPage();

    expect(await screen.findByText("辅助检查 · 建议 2 条")).toBeTruthy();
    const unitItem = (await screen.findByText("表 1 的 UCE 列未标注单位。")).closest(".eelab-editor-missing") as HTMLElement;
    fireEvent.click(within(unitItem).getByRole("button", { name: "忽略" }));

    // 忽略是一次正文变更：等自动保存落地，检查记录真的进了 content。
    await waitFor(() => expect(vi.mocked(saveReportDraft)).toHaveBeenCalled(), { timeout: 4_000 });
    const savedContent = vi.mocked(saveReportDraft).mock.calls.at(-1)?.[1] as Record<string, unknown>;
    const ignores = savedContent.check_ignores as { id: string }[];
    expect(ignores.some((item) => item.id === "unit:tbl:UCE")).toBe(true);

    // 已忽略项显示时间与恢复入口；恢复后记录移除。
    expect(await screen.findByText(/已忽略 · .* · 随提交记录/)).toBeTruthy();
    const ignoredItem = (await screen.findByText("表 1 的 UCE 列未标注单位。")).closest(".eelab-editor-missing") as HTMLElement;
    fireEvent.click(within(ignoredItem).getByRole("button", { name: "恢复" }));
    await waitFor(() => {
      const content = vi.mocked(saveReportDraft).mock.calls.at(-1)?.[1] as Record<string, unknown>;
      const list = (content.check_ignores as { id: string }[] | undefined) ?? [];
      expect(list.some((item) => item.id === "unit:tbl:UCE")).toBe(false);
    }, { timeout: 4_000 });
    useSession.setState({ token: null, identity: null });
  });

  it("只读态显示建议但不给忽略/恢复操作", async () => {
    login();
    stubLoad("AWAITING_REVIEW", CHECK_CONTENT);
    renderEditorPage();

    expect(await screen.findByText("辅助检查 · 建议 2 条")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "忽略" })).toBeNull();
    expect(screen.queryByRole("button", { name: "恢复" })).toBeNull();
    useSession.setState({ token: null, identity: null });
  });
});
