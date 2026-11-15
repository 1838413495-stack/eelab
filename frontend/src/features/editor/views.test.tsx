// @vitest-environment jsdom
import { App } from "antd";
import { useEffect, useMemo, useState } from "react";
import type { RefObject } from "react";
import type { ReportContent } from "@/api/modules/reports";
import { EditorContent, useEditor } from "@tiptap/react";
import type { Editor } from "@tiptap/react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import {
  REPORT_UPLOAD_MAX_BYTES,
  fetchDownloadUrl,
  fetchPreviewUrl,
  uploadReportFile,
} from "@/api/modules/files";
import type { FileOut, SignedUrlOut } from "@/api/modules/files";
import { BlockNumbersContext } from "@/features/editor/blockNumbersContext";
import { REPORT_EDITOR_EXTENSIONS } from "@/features/editor/extensions";
import { docFromContent, sectionsFromDoc } from "@/features/editor/serialize";
import {
  blockNumbers,
  toSectionModel,
  type SectionModel,
  type TemplateSectionLike,
} from "@/features/reportContent";

/**
 * #22 切片③的 NodeView 接线测试（docs/content-blocks.md 第 2/3/4 节）。
 *
 * 跑真 Tiptap + 真 React NodeView：四态是一段交互轨迹，只有把块渲染出来才验得出
 * "按了预览才出错误文案""预检不过不发请求""删一块后编号重排"这三件事。
 * 文件接口只替掉真要发网络的三个函数，预检 `uploadRejection` 留真实实现——
 * 预检本身就是被测行为，mock 掉它等于把要验的东西藏起来。
 */

vi.mock("@/api/modules/files", async (importOriginal) => {
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...actual,
    uploadReportFile: vi.fn(),
    fetchPreviewUrl: vi.fn(),
    fetchDownloadUrl: vi.fn(),
  };
});

const SECTIONS: TemplateSectionLike[] = [
  { key: "purpose", title: "实验目的", required: true, answer_type: "TEXT", sort_order: 1 },
  { key: "data", title: "数据记录", required: true, answer_type: "DATA_TABLE", sort_order: 2 },
  { key: "wave", title: "仿真与波形", required: true, answer_type: "WAVEFORM_IMAGE", sort_order: 3 },
];

function signed(url: string, name: string, purpose: "PREVIEW" | "DOWNLOAD"): SignedUrlOut {
  return {
    url,
    file_id: 91,
    name,
    content_type: name.endsWith(".png") ? "image/png" : "application/pdf",
    purpose,
    expires_at: "2026-11-15T11:00:00.000Z",
  };
}

function uploaded(name: string): FileOut {
  return {
    file_id: 91,
    name,
    size_bytes: 4096,
    content_type: "image/png",
    category: "IMAGE",
    class_id: null,
    created_at: "2026-11-15T10:00:00.000Z",
    owner_user_id: 1001,
    sha256: null,
    status: "READY",
    uploaded_at: null,
  } as unknown as FileOut;
}

/** 与撰写页同一套接线：模型由 doc 派生，编号算一次后经 context 递给每个块。 */
function Harness({
  content,
  editable = true,
  editorRef,
}: {
  content: ReportContent | null;
  editable?: boolean;
  editorRef: RefObject<Editor | null>;
}) {
  const [models, setModels] = useState<SectionModel[]>(() => toSectionModel(content, SECTIONS));
  const editor = useEditor({
    extensions: REPORT_EDITOR_EXTENSIONS,
    content: docFromContent(content, SECTIONS),
    editable,
    onUpdate: ({ editor: instance }) => setModels(sectionsFromDoc(instance.getJSON())),
  });
  const numbers = useMemo(() => blockNumbers(models), [models]);

  useEffect(() => {
    editorRef.current = editor;
  }, [editor, editorRef]);

  if (!editor) return null;
  return (
    <BlockNumbersContext.Provider value={numbers}>
      {/* 撰写页把这个动作放在大纲栏，这里只留命令本身：章节 NodeView 才是被测对象。 */}
      <button type="button" onClick={() => editor.commands.addFreeSection()}>
        + 添加补充章节
      </button>
      <EditorContent editor={editor} />
    </BlockNumbersContext.Provider>
  );
}

/**
 * NodeView 走 portal，首帧与每次事务后的重渲染都排在一个微任务之后，
 * 所以挂载与每步操作都要等一拍——这也是 `waitFor` 在这里存在的唯一理由。
 */
async function mount(content: ReportContent | null, editable = true) {
  const editorRef: RefObject<Editor | null> = { current: null };
  const utils = render(
    <App>
      <Harness content={content} editable={editable} editorRef={editorRef} />
    </App>,
  );
  await waitFor(() => expect(utils.container.querySelector(".eelab-editor-section-head")).toBeTruthy());
  return { ...utils, editorRef };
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
  // antd 的 Select / Dropdown 靠它量宽度，jsdom 没给。
  class Observer {
    observe(): void {}

    unobserve(): void {}

    disconnect(): void {}
  }
  vi.stubGlobal("ResizeObserver", Observer);
  vi.mocked(fetchDownloadUrl).mockResolvedValue(signed("https://files.test/signed/91", "raw.pdf", "DOWNLOAD"));
  vi.mocked(fetchPreviewUrl).mockResolvedValue(signed("https://files.test/preview/91", "scope.png", "PREVIEW"));
});

afterEach(() => {
  cleanup();
  vi.mocked(uploadReportFile).mockReset();
  vi.mocked(fetchDownloadUrl).mockClear();
  vi.mocked(fetchPreviewUrl).mockClear();
});

function blockOf(container: HTMLElement, kind: string): HTMLElement {
  const block = container.querySelector(`[data-block-kind="${kind}"]`) as HTMLElement | null;
  expect(block, `没有渲染出 ${kind} 块`).toBeTruthy();
  return block as HTMLElement;
}

async function blockOfType(container: HTMLElement, kind: string): Promise<HTMLElement> {
  const selector = `[data-block-kind="${kind}"]`;
  await waitFor(() => expect(container.querySelector(selector)).toBeTruthy());
  return container.querySelector(selector) as HTMLElement;
}

/** 状态标签单独一个容器：四态断言只读那一个词，不跟着类型名和动作按钮漂。 */
function stateOf(block: HTMLElement): string {
  return block.querySelector(".eelab-block-state")?.textContent?.trim() ?? "";
}

async function expectState(block: HTMLElement, label: string): Promise<void> {
  await waitFor(() => expect(stateOf(block)).toBe(label));
}

function clickAction(block: HTMLElement, label: string): void {
  const buttons = within(block).getAllByRole("button");
  const button = buttons.find((item) => (item.textContent ?? "").replace(/\s+/g, "") === label);
  expect(button, `块内没有「${label}」，现有：${buttons.map((b) => b.textContent).join("/")}`).toBeTruthy();
  fireEvent.click(button as HTMLElement);
}

/** 块上的键只认 doc：NodeView 读的是节点属性，界面与正文必须是同一个来源。 */
function attrOf(editorRef: RefObject<Editor | null>, blockId: string, key: string): unknown {
  let value: unknown = null;
  editorRef.current?.state.doc.descendants((node) => {
    if (node.attrs.blockId === blockId) value = node.attrs[key];
    return true;
  });
  return value;
}

/** 输入 → 落到节点属性 → NodeView 用新属性重渲染，中间那一拍等出来再断言。 */
async function typeInto(
  editorRef: RefObject<Editor | null>,
  block: HTMLElement,
  label: string,
  value: string,
  blockId: string,
  attr: string,
  expected?: unknown,
): Promise<void> {
  fireEvent.change(within(block).getByLabelText(label), { target: { value } });
  await waitFor(() => expect(attrOf(editorRef, blockId, attr)).toEqual(expected ?? value));
}

function pickFile(block: HTMLElement, file: File): void {
  const picker = block.querySelector(".eelab-block-picker") as HTMLInputElement;
  expect(picker).toBeTruthy();
  // file input 的 files 是只读的，jsdom 里也只能这样塞。
  Object.defineProperty(picker, "files", { value: [file], configurable: true });
  fireEvent.change(picker);
}

function oversizedFile(): File {
  const file = new File(["x"], "big.png", { type: "image/png" });
  // 10 MiB 的字节真造出来只是让测试变慢，容量判定看的是 size 字段。
  Object.defineProperty(file, "size", { value: REPORT_UPLOAD_MAX_BYTES + 1 });
  return file;
}

describe("块外壳与只读态", () => {
  it("每块端出类型、状态与下一步；有内容的块直接是预览", async () => {
    const { container, editorRef } = await mount({
      sections: {
        purpose: { blocks: [{ block_id: "p1", kind: "TEXT", text: "验证静态工作点对波形的影响。" }] },
        data: {
          blocks: [{ block_id: "t1", kind: "DATA_TABLE", caption: "", head: ["", "", ""], rows: [["", "", ""]] }],
        },
      },
    });
    const text = blockOf(container, "TEXT");
    await expectState(text, "预览");
    expect(text.textContent).toContain("文本");
    expect(text.textContent).toContain("验证静态工作点对波形的影响。");
    const table = blockOf(container, "DATA_TABLE");
    await expectState(table, "空");
    expect(table.textContent).toContain("表格块为空。点「创建表格」生成表头与数据行。");

    // 文本块没有"编辑器/渲染"两套界面：焦点进块就是编辑中，块外回到预览。
    expect(editorRef.current).toBeTruthy();
    fireEvent.focus(container.querySelector(".tiptap") as HTMLElement);
    await expectState(text, "编辑中");
    fireEvent.blur(container.querySelector(".tiptap") as HTMLElement);
    await expectState(text, "预览");
  });

  it("只读态只端内容，不给任何写动作", async () => {
    const { container } = await mount(
      {
        sections: {
          data: {
            blocks: [{ block_id: "t1", kind: "DATA_TABLE", caption: "静态工作点", head: ["参数"], rows: [["Vce"]] }],
          },
        },
      },
      false,
    );
    const table = blockOf(container, "DATA_TABLE");
    await expectState(table, "预览");
    expect(table.querySelectorAll("button")).toHaveLength(0);
    expect(container.querySelector(".eelab-editor-insert")).toBeNull();
  });
});

describe("四态状态机", () => {
  it("公式：编辑态输入即报原因，按预览才落错误态", async () => {
    const { container, editorRef } = await mount({
      sections: { purpose: { blocks: [{ block_id: "f1", kind: "FORMULA", src: "" }] } },
    });
    const block = blockOf(container, "FORMULA");
    await expectState(block, "空");
    clickAction(block, "开始填写");
    await expectState(block, "编辑中");

    await typeInto(editorRef, block, "公式 LaTeX 源码", "\\frac{1}", "f1", "src");
    // 不阻断输入：原因写在编辑框下面一条提示里。
    expect(within(block).getByText("命令缺少参数。")).toBeTruthy();
    expect(block.querySelector("[data-live-preview] .katex")).toBeNull();

    clickAction(block, "预览");
    await expectState(block, "错误");
    expect(block.textContent).toContain("命令缺少参数。");

    clickAction(block, "返回编辑");
    await expectState(block, "编辑中");
    await typeInto(editorRef, block, "公式 LaTeX 源码", "\\frac{1}{2}", "f1", "src");
    // 编辑态输入即渲染实时预览（#23 KaTeX）。
    expect(block.querySelector("[data-live-preview] .katex")).not.toBeNull();
    clickAction(block, "预览");
    await expectState(block, "预览");
    expect(block.querySelector(".katex")).not.toBeNull();
  });

  it("表格：表题空着就拦下，补完进预览并端出派生表号", async () => {
    const { container, editorRef } = await mount({
      sections: {
        data: { blocks: [{ block_id: "t1", kind: "DATA_TABLE", caption: "", head: ["", "", ""], rows: [["", "", ""]] }] },
      },
    });
    const block = blockOf(container, "DATA_TABLE");
    await expectState(block, "空");
    clickAction(block, "创建表格");
    await expectState(block, "编辑中");
    await typeInto(editorRef, block, "表头第 1 列", "参数", "t1", "head", ["参数", "", ""]);
    await typeInto(editorRef, block, "表头第 2 列", "测量值", "t1", "head", ["参数", "测量值", ""]);
    await typeInto(editorRef, block, "表头第 3 列", "单位", "t1", "head", ["参数", "测量值", "单位"]);
    await typeInto(editorRef, block, "第 1 行第 1 列", "Vce", "t1", "rows", [["Vce", "", ""]]);
    clickAction(block, "预览");
    await expectState(block, "错误");
    expect(block.textContent).toContain("表题不能为空（格式规范：表 n + 表题）。");

    await typeInto(editorRef, block, "图题或表题", "静态工作点", "t1", "caption");
    clickAction(block, "预览");
    await expectState(block, "预览");
    // 表题在表上方，号是渲染期派生的第 1 号表，输入框前缀同样带着它。
    expect(block.textContent).toContain("表 1 静态工作点");
    expect(block.textContent).toContain("编号自动");
  });

  it("代码：括号不配对的块开在编辑态，CodeMirror 挂载且跟随外部改动", async () => {
    const { container, editorRef } = await mount({
      sections: { purpose: { blocks: [{ block_id: "c1", kind: "CODE", lang: "python", code: "print(1" }] } },
    });
    const block = blockOf(container, "CODE");
    await expectState(block, "编辑中");
    clickAction(block, "预览");
    await expectState(block, "错误");
    expect(block.textContent).toContain("括号未闭合：(。");
    clickAction(block, "返回编辑");

    // CM 在 jsdom 里能挂起来：真编辑器的键盘输入交给浏览器实测，这里验挂载与同步。
    const content = () => block.querySelector(".cm-content") as HTMLElement | null;
    await waitFor(() => expect(content()).toBeTruthy());
    expect(content()?.getAttribute("contenteditable")).toBe("true");
    expect(block.querySelector(".cm-line")?.textContent).toBe("print(1");

    // 外部改动（回滚、刷新恢复）要同步进编辑器，否则学生改的是一份看不见的旧稿。
    act(() => {
      editorRef.current?.commands.setBlockAttrs("c1", { code: "print(1)" });
    });
    await waitFor(() => expect(content()?.textContent).toContain("print(1)"));

    // 语言切换只重配高亮 compartment，不重建编辑器、不丢内容。
    act(() => {
      editorRef.current?.commands.setBlockAttrs("c1", { lang: "c" });
    });
    await waitFor(() => expect(content()?.getAttribute("data-language")).toBe("cpp"));

    clickAction(block, "预览");
    await expectState(block, "预览");
  });
});

describe("插入菜单、补充章节与编号", () => {
  it("菜单七项，选一项就在该章节末尾落一个自由块", async () => {
    const { container } = await mount(null);
    const section = container.querySelector('[data-section-key="purpose"]') as HTMLElement;
    fireEvent.click(within(section).getByText("+ 插入内容块"));
    for (const name of ["文本", "公式", "数据表格", "电路图", "波形图", "代码", "附件"]) {
      expect(await screen.findByRole("menuitem", { name: new RegExp(`^${name}`) })).toBeTruthy();
    }
    fireEvent.click(await screen.findByRole("menuitem", { name: /^公式/ }));

    const block = await blockOfType(container, "FORMULA");
    const blockId = block.getAttribute("data-block-id") ?? "";
    expect(blockId).toMatch(/^blk-/);
    await expectState(block, "空");
    expect(block.textContent).toContain("自由补充");
    expect(block.textContent).toContain("公式块为空。点「开始填写」输入 LaTeX 源码，预览态渲染。");
  });

  it("图号按文档顺序派生，删掉前一块后面回退", async () => {
    const file = (id: number, name: string) => ({ file_id: id, name, size_bytes: 1, content_type: "image/png" });
    const { container } = await mount({
      sections: {
        wave: {
          blocks: [
            { block_id: "w1", kind: "WAVEFORM_IMAGE", caption: "空载", file: file(1, "a.png"), free: true },
            { block_id: "w2", kind: "WAVEFORM_IMAGE", caption: "负载", file: file(2, "b.png"), free: true },
          ],
        },
      },
    });
    await waitFor(() => expect(container.querySelectorAll('[data-block-kind="WAVEFORM_IMAGE"]')).toHaveLength(2));
    const blocks = container.querySelectorAll('[data-block-kind="WAVEFORM_IMAGE"]');
    await waitFor(() => expect(blocks[0].textContent).toContain("图 1"));
    expect(blocks[1].textContent).toContain("图 2");

    clickAction(blocks[0] as HTMLElement, "删除");
    await waitFor(() => expect(container.querySelectorAll('[data-block-kind="WAVEFORM_IMAGE"]')).toHaveLength(1));
    const rest = container.querySelectorAll('[data-block-kind="WAVEFORM_IMAGE"]');
    expect(rest[0].textContent).toContain("负载");
    // 号在渲染期重算：留下的这张图不再是"图 2"。
    expect(rest[0].textContent).toContain("图 1");
  });

  it("补充章节可加可改名可删，模板章节锁定", async () => {
    const { container } = await mount(null);
    fireEvent.click(screen.getByText("+ 添加补充章节"));
    await waitFor(() => expect(container.querySelector('[data-section-key^="free-"]')).toBeTruthy());
    const freeSection = () => container.querySelector('[data-section-key^="free-"]') as HTMLElement;

    const input = within(freeSection()).getByLabelText("补充章节标题");
    fireEvent.change(input, { target: { value: "六、误差讨论" } });
    fireEvent.blur(input);
    // 改名只落 title：key 是证据与批注的锚点，改一个字历史就断了。
    const key = freeSection().getAttribute("data-section-key");
    await waitFor(() =>
      expect((within(freeSection()).getByLabelText("补充章节标题") as HTMLInputElement).value).toBe("六、误差讨论"),
    );
    expect(freeSection().getAttribute("data-section-key")).toBe(key);

    fireEvent.click(within(freeSection()).getByText("删除章节"));
    await waitFor(() => expect(container.querySelector('[data-section-key^="free-"]')).toBeNull());
    expect(container.querySelector('[data-section-key="purpose"]')?.textContent).toContain("不可删除或排序");
  });
});

describe("上传：预检先行", () => {
  it("格式不过就一次请求都不发", async () => {
    const { container } = await mount({
      sections: { wave: { blocks: [{ block_id: "w1", kind: "WAVEFORM_IMAGE", caption: "空载波形", file: null }] } },
    });
    const block = blockOf(container, "WAVEFORM_IMAGE");
    clickAction(block, "上传");
    pickFile(block, new File(["x"], "scope.tif", { type: "image/tiff" }));
    await expectState(block, "错误");
    expect(block.textContent).toContain("不支持的格式 .tif");
    expect(uploadReportFile).not.toHaveBeenCalled();
  });

  it("超过 10 MiB 同样不发请求，文案说清上限", async () => {
    const { container } = await mount({
      sections: { wave: { blocks: [{ block_id: "w1", kind: "WAVEFORM_IMAGE", caption: "空载波形", file: null }] } },
    });
    const block = blockOf(container, "WAVEFORM_IMAGE");
    clickAction(block, "上传");
    pickFile(block, oversizedFile());
    await expectState(block, "错误");
    expect(block.textContent).toContain(`超过 ${(REPORT_UPLOAD_MAX_BYTES / 1024 / 1024).toFixed(1)} MB 上限`);
    expect(uploadReportFile).not.toHaveBeenCalled();
  });

  it("上传成功但图题还空着：文件留下、块落错误态，补完题直接预览", async () => {
    vi.mocked(uploadReportFile).mockResolvedValue(uploaded("scope.png"));
    const { container, editorRef } = await mount({
      sections: { wave: { blocks: [{ block_id: "w1", kind: "WAVEFORM_IMAGE", caption: "", file: null }] } },
    });
    const block = blockOf(container, "WAVEFORM_IMAGE");
    clickAction(block, "上传");
    pickFile(block, new File(["data"], "scope.png", { type: "image/png" }));

    // 文件已经进块，缺的只是图题：证据不丢，必要项也不算完成。
    await waitFor(() => expect(within(block).getByText("scope.png")).toBeTruthy());
    expect(await within(block).findByText("图题不能为空（格式规范：图 n + 图题）。")).toBeTruthy();
    expect(uploadReportFile).toHaveBeenCalledTimes(1);
    await expectState(block, "错误");

    await typeInto(editorRef, block, "图题或表题", "空载输出波形", "w1", "caption");
    clickAction(block, "预览");
    await expectState(block, "预览");
    await waitFor(() => expect(block.querySelector("img")).toBeTruthy());
  });

  it("附件预览态给下载入口，走签名地址而不是拼出来的路径", async () => {
    vi.mocked(fetchDownloadUrl).mockResolvedValue(
      signed("https://files.test/signed/91?exp=1", "raw.pdf", "DOWNLOAD"),
    );
    const open = vi.spyOn(window, "open").mockImplementation(() => null);
    const { container } = await mount({
      sections: {
        purpose: {
          blocks: [
            {
              block_id: "a1",
              kind: "ATTACHMENT",
              file: { file_id: 91, name: "raw.pdf", size_bytes: 2048, content_type: "application/pdf" },
            },
          ],
        },
      },
    });
    try {
      const block = blockOf(container, "ATTACHMENT");
      await expectState(block, "预览");
      expect(block.textContent).toContain("raw.pdf");
      clickAction(block, "下载");
      await waitFor(() => expect(fetchDownloadUrl).toHaveBeenCalledWith(91));
      await waitFor(() =>
        expect(open).toHaveBeenCalledWith(expect.stringContaining("signed/91"), "_blank", "noopener"),
      );
    } finally {
      open.mockRestore();
    }
  });
});
