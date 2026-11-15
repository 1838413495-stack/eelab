// @vitest-environment jsdom
import { Editor } from "@tiptap/core";
import { NodeSelection } from "@tiptap/pm/state";
import { describe, expect, it } from "vitest";
import { emptyBlock } from "@/features/reportContent";
import type { TemplateSectionLike } from "@/features/reportContent";
import type { ReportContent } from "@/api/modules/reports";
import { REPORT_EDITOR_EXTENSIONS } from "@/features/editor/extensions";
import { contentFromDoc, docFromContent, sectionsFromDoc } from "@/features/editor/serialize";

/**
 * #22 编辑器骨架的接线测试：doc 是线格式的可编辑投影，两边必须无损来回。
 *
 * 这里跑真 Tiptap（jsdom），因为 schema 的 content 表达式、marks 白名单与命令的位置计算
 * 只有在真实 ProseMirror 状态里才验得出来；纯 JSON 的往返测试盖不住这些。
 */

const TEMPLATE: TemplateSectionLike[] = [
  { key: "purpose", title: "实验目的", required: true, answer_type: "TEXT", sort_order: 1 },
  { key: "data", title: "数据记录", required: true, answer_type: "DATA_TABLE", sort_order: 2 },
  { key: "wave", title: "仿真与波形", required: true, answer_type: "WAVEFORM_IMAGE", sort_order: 3 },
  { key: "analysis", title: "结果分析", required: false, answer_type: "TEXT", sort_order: 4 },
];

function editorFor(content: ReportContent | null): Editor {
  return new Editor({ extensions: REPORT_EDITOR_EXTENSIONS, content: docFromContent(content, TEMPLATE) });
}

describe("doc 与线格式的往返", () => {
  it("七类块原样回来，字段与 block_id 都不变", () => {
    const content: ReportContent = {
      sections: {
        purpose: {
          blocks: [
            { block_id: "p1", kind: "TEXT", text: "验证静态工作点对波形的影响。" },
            { block_id: "p2", kind: "TEXT", text: "自由补写的一段。", free: true },
          ],
        },
        data: {
          blocks: [
            {
              block_id: "t1",
              kind: "DATA_TABLE",
              caption: "静态工作点",
              head: ["参数", "数值"],
              rows: [["Vce", "4.8"], ["Ic", "2.4"]],
            },
          ],
        },
        wave: {
          blocks: [
            {
              block_id: "w1",
              kind: "WAVEFORM_IMAGE",
              caption: "空载输出波形",
              file: { file_id: 9, name: "no-load.png", size_bytes: 2048, content_type: "image/png" },
            },
          ],
        },
        analysis: {
          blocks: [
            { block_id: "f1", kind: "FORMULA", src: "\\frac{R_c}{r_{be}}" },
            { block_id: "c1", kind: "CODE", lang: "python", code: "print(round(1 / 3, 2))" },
          ],
        },
      },
    };
    const editor = editorFor(content);
    expect(contentFromDoc(editor.getJSON())).toEqual(content);
    editor.destroy();
  });

  it("章节标题是渲染出来的头，不会被读成正文", () => {
    const editor = editorFor({
      sections: { purpose: { blocks: [{ block_id: "p1", kind: "TEXT", text: "验证增益。" }] } },
    });
    const block = sectionsFromDoc(editor.getJSON())[0].blocks[0];
    expect(block).toMatchObject({ kind: "TEXT", text: "验证增益。" });
    // 标题走 HTML 头，但正文 JSON 里不该出现"实验目的"这四个字。
    expect(editor.getHTML()).toContain("实验目的");
    expect(JSON.stringify(contentFromDoc(editor.getJSON()))).not.toContain("实验目的");
    editor.destroy();
  });

  it("HTML 往返保住 block_id：编辑器内复制粘贴不弄丢证据锚点", () => {
    const editor = editorFor({
      sections: { purpose: { blocks: [{ block_id: "p1", kind: "TEXT", text: "验证增益。" }] } },
    });
    const reparsed = new Editor({ extensions: REPORT_EDITOR_EXTENSIONS, content: editor.getHTML() });
    expect(contentFromDoc(reparsed.getJSON())).toEqual(contentFromDoc(editor.getJSON()));
    editor.destroy();
    reparsed.destroy();
  });

  it("序列化键序冻结：block_id、kind、free、内容字段", () => {
    const editor = editorFor({
      sections: { purpose: { blocks: [{ block_id: "p1", kind: "TEXT", text: "一段。", free: true }] } },
    });
    const saved = contentFromDoc(editor.getJSON());
    expect(JSON.stringify((saved.sections as Record<string, { blocks: unknown[] }>).purpose.blocks[0])).toBe(
      '{"block_id":"p1","kind":"TEXT","free":true,"text":"一段。"}',
    );
    editor.destroy();
  });

  it("模板章节恒在，没写的章节空块起步，不靠补段落撑结构", () => {
    const editor = editorFor(null);
    const sections = sectionsFromDoc(editor.getJSON());
    expect(sections.map((section) => section.key)).toEqual(["purpose", "data", "wave", "analysis"]);
    expect(sections.every((section) => section.blocks.length === 0)).toBe(true);
    expect(sections.every((section) => section.locked)).toBe(true);
    editor.destroy();
  });

  it("旧只读形状转成稳定 id 的文本块后再保存就是块形状", () => {
    const editor = editorFor({ sections: { purpose: { text: "验证增益。" } } });
    const saved = contentFromDoc(editor.getJSON());
    expect(JSON.stringify(saved)).toContain("legacy-purpose");
    expect((saved.sections as Record<string, { blocks: unknown[] }>).purpose.blocks).toHaveLength(1);
    editor.destroy();
  });

  it("编号是渲染期派生的，序列化里不出现图/表前缀", () => {
    const editor = editorFor({
      sections: {
        wave: {
          blocks: [
            { block_id: "w1", kind: "WAVEFORM_IMAGE", caption: "空载", file: null },
            { block_id: "w2", kind: "WAVEFORM_IMAGE", caption: "负载", file: null },
          ],
        },
      },
    });
    expect(JSON.stringify(contentFromDoc(editor.getJSON()))).not.toMatch(/ordinal|"图 ?\d/);
    editor.destroy();
  });

  it("正文里没有的富文本结构压根不在 schema 里，粘贴不会静默改形状", () => {
    const editor = editorFor(null);
    expect(editor.schema.marks.bold).toBeUndefined();
    expect(editor.schema.nodes.heading).toBeUndefined();
    expect(editor.schema.nodes.paragraph).toBeDefined();
    editor.destroy();
  });
});

describe("块命令", () => {
  it("insertBlock 追加到章节末尾，新块空态且可删除", () => {
    const editor = editorFor({
      sections: { purpose: { blocks: [{ block_id: "p1", kind: "TEXT", text: "已有内容。" }] } },
    });
    expect(editor.commands.insertBlock("purpose", "TEXT")).toBe(true);
    const blocks = sectionsFromDoc(editor.getJSON())[0].blocks;
    expect(blocks.map((block) => block.block_id)).toContain("p1");
    expect(blocks).toHaveLength(2);
    expect(blocks[1]).toMatchObject({ kind: "TEXT", free: true });
    expect(emptyBlock("DATA_TABLE").kind).toBe("DATA_TABLE");
    editor.destroy();
  });

  it("空章节插空块也保住 block_id：报告全篇没字时新块就是锚点", () => {
    const editor = editorFor(null);
    expect(editor.commands.insertBlock("purpose", "DATA_TABLE")).toBe(true);
    const block = sectionsFromDoc(editor.getJSON())[0].blocks[0];
    expect(block.block_id).toMatch(/^blk-/);
    expect(block).toMatchObject({ kind: "DATA_TABLE", free: true });
    editor.destroy();
  });

  it("插入后光标落进新块，第一次敲字不会触发清格式", () => {
    const editor = editorFor(null);
    expect(editor.commands.insertBlock("purpose", "TEXT")).toBe(true);
    expect(editor.state.selection.constructor.name).toBe("TextSelection");
    editor.commands.insertContent("敲进去的字");
    const block = sectionsFromDoc(editor.getJSON())[0].blocks[0];
    expect(block).toMatchObject({ kind: "TEXT", text: "敲进去的字", free: true });
    editor.destroy();
  });

  it("setBlockAttrs 改内容字段，blockId 不动", () => {
    const editor = editorFor({ sections: { purpose: { blocks: [{ block_id: "f1", kind: "FORMULA", src: "" }] } } });
    expect(editor.commands.setBlockAttrs("f1", { src: "\\frac{1}{2}" })).toBe(true);
    const block = sectionsFromDoc(editor.getJSON())[0].blocks[0];
    expect(block).toMatchObject({ block_id: "f1", kind: "FORMULA", src: "\\frac{1}{2}" });
    editor.destroy();
  });

  it("删除只认自由块：模板预置与导入块删不掉", () => {
    const editor = editorFor({
      sections: {
        purpose: {
          blocks: [
            { block_id: "preset", kind: "TEXT", text: "导入的正文。" },
            { block_id: "mine", kind: "TEXT", text: "自己插的。", free: true },
          ],
        },
      },
    });
    expect(editor.commands.removeBlock("preset")).toBe(false);
    expect(editor.commands.removeBlock("mine")).toBe(true);
    expect(sectionsFromDoc(editor.getJSON())[0].blocks.map((block) => block.block_id)).toEqual(["preset"]);
    editor.destroy();
  });

  it("自由章节可加可删，模板章节删不掉（key 是证据锚点）", () => {
    const editor = editorFor(null);
    expect(editor.commands.addFreeSection("五、误差讨论")).toBe(true);
    const withFree = sectionsFromDoc(editor.getJSON());
    const free = withFree[withFree.length - 1];
    expect(free.key.startsWith("free-")).toBe(true);
    expect(free.title).toBe("五、误差讨论");
    expect(free.locked).toBe(false);
    expect(editor.commands.removeFreeSection("purpose")).toBe(false);
    expect(editor.commands.removeFreeSection(free.key)).toBe(true);
    expect(sectionsFromDoc(editor.getJSON()).map((section) => section.key)).toEqual([
      "purpose",
      "data",
      "wave",
      "analysis",
    ]);
    editor.destroy();
  });

  it("自由章节标题可改，模板章节标题不可改", () => {
    const editor = editorFor(null);
    expect(editor.commands.setSectionTitle("purpose", "改掉的标题")).toBe(false);
    editor.commands.addFreeSection();
    const key = sectionsFromDoc(editor.getJSON()).slice(-1)[0].key;
    expect(editor.commands.setSectionTitle(key, "  六、心得  ")).toBe(true);
    expect(sectionsFromDoc(editor.getJSON()).slice(-1)[0].title).toBe("六、心得");
    editor.destroy();
  });

  it("focusSection 能把光标落到指定章节，大纲点击有落点", () => {
    const editor = editorFor({ sections: { data: { blocks: [{ block_id: "t1", kind: "TEXT", text: "一段文字。" }] } } });
    expect(editor.commands.focusSection("data")).toBe(true);
    const { $from } = editor.state.selection;
    const section = $from.node(1);
    expect(section.type.name).toBe("reportSection");
    expect(section.attrs.key).toBe("data");
    editor.destroy();
  });

  it("focusBlock 定位到具体块：原子块选中整块，文本块落进块内（#24）", () => {
    const editor = editorFor({
      sections: {
        data: {
          blocks: [
            { block_id: "tbl", kind: "DATA_TABLE", caption: "工作点", head: ["U/V"], rows: [["1"]] },
            { block_id: "txt", kind: "TEXT", text: "一段文字。" },
          ],
        },
      },
    });
    expect(editor.commands.focusBlock("tbl")).toBe(true);
    const atomSelection = editor.state.selection;
    expect(atomSelection instanceof NodeSelection).toBe(true);
    expect((atomSelection as NodeSelection).node.attrs.blockId).toBe("tbl");
    expect(editor.commands.focusBlock("txt")).toBe(true);
    expect(editor.state.selection.$from.node(2).attrs.blockId).toBe("txt");
    expect(editor.commands.focusBlock("nope")).toBe(false);
    editor.destroy();
  });
});
