import { describe, expect, it } from "vitest";
import {
  MAX_CONTENT_BYTES,
  blockNumbers,
  contentBytes,
  contentSizeProblem,
  emptyBlock,
  fromSectionModel,
  newFreeSectionKey,
  requiredProgress,
  sectionPlainText,
  toSectionModel,
  validateBlock,
} from "@/features/reportContent";
import type { SectionModel } from "@/features/reportContent";

/**
 * #22 内容模型的口径测试。
 *
 * `sectionPlainText` 的期望值是从后端 `app/modules/reports/parsing.py` 实跑取回的（含两处
 * 反直觉行为：表格逐格一行、code 的语言名与文件名进文本）。证据偏移两边必须逐字符相等，
 * 所以这里钉的是后端行为，不是前端的偏好。
 */

const TEMPLATE = [
  { key: "purpose", title: "实验目的", required: true, answer_type: "TEXT", sort_order: 1 },
  { key: "data", title: "数据记录", required: true, answer_type: "DATA_TABLE", sort_order: 2 },
  { key: "wave", title: "仿真与波形", required: true, answer_type: "WAVEFORM_IMAGE", sort_order: 3 },
  { key: "analysis", title: "结果分析", required: false, answer_type: "TEXT", sort_order: 4 },
];

describe("纯文本口径与后端对齐", () => {
  it("块数组按后端字段 content 取文本，块之间用换行拼接", () => {
    const section = {
      blocks: [
        { block_id: "b1", kind: "TEXT", content: "结果✅正确" },
        { block_id: "b2", kind: "TEXT", content: "误差 2.1%" },
      ],
    };
    expect(sectionPlainText(section)).toBe("结果✅正确\n误差 2.1%");
    // emoji 占一个 Unicode 码点：偏移口径要能按码点切片（后端测试同一条断言）。
    expect(Array.from(sectionPlainText(section)).slice(3, 5)).toEqual(["正", "确"]);
  });

  it("Tiptap 节点树按段落取文本", () => {
    const section = {
      type: "doc",
      content: [
        { type: "paragraph", content: [{ type: "text", text: "第一行" }] },
        { type: "paragraph", content: [{ type: "text", text: "第二行" }] },
      ],
    };
    expect(sectionPlainText(section)).toBe("第一行\n第二行");
  });

  it("表格逐格一行、语言名与文件名会进文本（后端实测行为）", () => {
    const section = {
      blocks: [
        { block_id: "b1", kind: "TEXT", content: "结果✅正确" },
        {
          block_id: "b2",
          kind: "DATA_TABLE",
          caption: "静态工作点",
          head: ["参数", "数值"],
          rows: [["Vce", "4.8"], ["", "2.1"]],
        },
        { block_id: "b3", kind: "CODE", lang: "python", code: "print(1)" },
        { block_id: "b4", kind: "FORMULA", src: "A_v = -R_c/r_{be}" },
        { block_id: "b5", kind: "WAVEFORM_IMAGE", caption: "空载输出波形", file: { name: "a.png", size: 12 } },
      ],
    };
    expect(sectionPlainText(section)).toBe(
      [
        "结果✅正确",
        "静态工作点",
        "参数",
        "数值",
        "Vce",
        "4.8",
        "2.1",
        "python",
        "print(1)",
        "A_v = -R_c/r_{be}",
        "空载输出波形",
        "a.png",
      ].join("\n"),
    );
  });

  it("编辑器写出的正文自己就能读出同一段文本（往返不改变口径）", () => {
    const models: SectionModel[] = [
      {
        key: "data",
        title: "数据记录",
        required: true,
        locked: true,
        answerType: "DATA_TABLE",
        blocks: [
          { block_id: "t1", kind: "DATA_TABLE", caption: "静态工作点", head: ["参数", "数值"], rows: [["Vce", "4.8"]] },
        ],
      },
    ];
    const content = fromSectionModel(models);
    const section = (content.sections as Record<string, unknown>).data;
    expect(sectionPlainText(section)).toBe("静态工作点\n参数\n数值\nVce\n4.8");
  });
});

describe("正文与模板的双向转换", () => {
  it("模板章节恒在，正文缺的章节空块起步", () => {
    const models = toSectionModel({ sections: { purpose: { blocks: [{ block_id: "p1", kind: "TEXT", text: "验证增益。" }] } } }, TEMPLATE);
    expect(models.map((model) => model.key)).toEqual(["purpose", "data", "wave", "analysis"]);
    expect(models.every((model) => model.locked)).toBe(true);
    expect(models[0].blocks).toEqual([{ block_id: "p1", kind: "TEXT", text: "验证增益。" }]);
    expect(models[1].blocks).toEqual([]);
  });

  it("正文里多出来的 key 作为自由章节保留，不丢学生内容", () => {
    const content = {
      sections: {
        purpose: { blocks: [{ block_id: "p1", kind: "TEXT", text: "验证增益。" }] },
        "free-error": { title: "五、误差讨论", blocks: [{ block_id: "f1", kind: "TEXT", text: "电阻精度 1%。" }] },
      },
    };
    const models = toSectionModel(content, TEMPLATE);
    const free = models.find((model) => model.key === "free-error");
    expect(free?.locked).toBe(false);
    expect(free?.title).toBe("五、误差讨论");
    expect(fromSectionModel(models).sections).toBeTruthy();
    // 自由章节的标题要能存回去，否则刷新即丢。
    expect(JSON.stringify(fromSectionModel(models))).toContain("五、误差讨论");
  });

  it("旧只读形状 sections[key].text 转成稳定 id 的文本块", () => {
    const models = toSectionModel({ sections: { purpose: { text: "验证静态工作点。" } } }, TEMPLATE);
    expect(models[0].blocks).toEqual([{ block_id: "legacy-purpose", kind: "TEXT", text: "验证静态工作点。" }]);
    const again = toSectionModel(fromSectionModel(models), TEMPLATE);
    expect(again[0].blocks[0].block_id).toBe("legacy-purpose");
  });

  it("数组形状的章节也接得住（后端 structural_errors 同口径）", () => {
    const models = toSectionModel(
      { sections: [{ key: "purpose", blocks: [{ block_id: "p1", kind: "TEXT", text: "验证增益。" }] }] },
      TEMPLATE,
    );
    expect(models[0].blocks[0].kind).toBe("TEXT");
  });

  it("自由章节 key 用 free- 前缀且不与已有 key 相撞", () => {
    const models = toSectionModel(null, TEMPLATE);
    const key = newFreeSectionKey(models);
    expect(key.startsWith("free-")).toBe(true);
    expect(models.some((model) => model.key === key)).toBe(false);
  });
});

describe("图表编号派生", () => {
  const models: SectionModel[] = [
    {
      key: "circuit",
      title: "电路图",
      required: false,
      locked: true,
      answerType: "CIRCUIT_IMAGE",
      blocks: [
        { block_id: "fig1", kind: "CIRCUIT_IMAGE", caption: "共射电路", file: null },
        { block_id: "tbl1", kind: "DATA_TABLE", caption: "静态工作点", head: ["a"], rows: [] },
      ],
    },
    {
      key: "wave",
      title: "波形",
      required: false,
      locked: true,
      answerType: "WAVEFORM_IMAGE",
      blocks: [
        { block_id: "fig2", kind: "WAVEFORM_IMAGE", caption: "空载", file: null },
        { block_id: "fig3", kind: "WAVEFORM_IMAGE", caption: "", file: null },
      ],
    },
  ];

  it("图与表各自成序列，空态块也占号", () => {
    const numbers = blockNumbers(models);
    expect(numbers.get("fig1")).toEqual({ kind: "figure", ordinal: 1, prefix: "图" });
    expect(numbers.get("tbl1")).toEqual({ kind: "table", ordinal: 1, prefix: "表" });
    expect(numbers.get("fig2")).toEqual({ kind: "figure", ordinal: 2, prefix: "图" });
    expect(numbers.get("fig3")?.ordinal).toBe(3);
    expect(numbers.has("circuit-text")).toBe(false);
  });

  it("前插一块后整篇重排，编号不写进序列化", () => {
    const inserted: SectionModel[] = [
      { ...models[0], blocks: [{ block_id: "fig0", kind: "WAVEFORM_IMAGE", caption: "新图", file: null }, ...models[0].blocks] },
      models[1],
    ];
    const numbers = blockNumbers(inserted);
    expect(numbers.get("fig0")?.ordinal).toBe(1);
    expect(numbers.get("fig1")?.ordinal).toBe(2);
    expect(JSON.stringify(fromSectionModel(inserted))).not.toMatch(/ordinal|"图 /);
  });
});

describe("块校验文案（#35 第 2 节冻结）", () => {
  // 校验结论统一成 {ok, message}：联合类型在断言里来回窄化只会掩盖真正要比的文案。
  const check = (block: Parameters<typeof validateBlock>[0]) => {
    const result = validateBlock(block);
    return { ok: result.ok, message: result.ok ? "" : result.message };
  };

  it("文本非空与码点上限", () => {
    expect(check({ block_id: "b", kind: "TEXT", text: "  " })).toEqual({
      ok: false,
      message: "内容不能为空，先写一点再预览。",
    });
    const tooLong = "字".repeat(20001);
    expect(check({ block_id: "b", kind: "TEXT", text: tooLong })).toEqual({
      ok: false,
      message: "单块文本超过 20000 字上限，请拆成多个块。",
    });
    // 代理对按一个码点计：emoji 不因为 UTF-16 占两个码元就被判超限。
    expect(check({ block_id: "b", kind: "TEXT", text: "👍".repeat(20000) }).ok).toBe(true);
  });

  it("公式按 KaTeX 解析报错，文案仍是 #35 的冻结口径", () => {
    expect(check({ block_id: "b", kind: "FORMULA", src: "" }).message).toBe("公式为空。");
    expect(check({ block_id: "b", kind: "FORMULA", src: "\\frac{1" }).message).toBe("未闭合的 {。");
    expect(check({ block_id: "b", kind: "FORMULA", src: "a}" }).message).toBe("多余的 }。");
    expect(check({ block_id: "b", kind: "FORMULA", src: "\\foo" }).message).toBe("未知命令 \\foo。");
    expect(check({ block_id: "b", kind: "FORMULA", src: "\\begin" }).message).toBe("命令缺少参数。");
    expect(check({ block_id: "b", kind: "FORMULA", src: "\\frac{1}" }).message).toBe("命令缺少参数。");
    expect(check({ block_id: "b", kind: "FORMULA", src: "\\begin{matrix}a" }).message).toBe("矩阵环境缺 \\end。");
    // KaTeX 认得的写法不再被手写白名单拦下：原型只放行 \times 一类符号，\approx 与矩阵都误杀。
    expect(check({ block_id: "b", kind: "FORMULA", src: "a \\ b" }).ok).toBe(true);
    expect(check({ block_id: "b", kind: "FORMULA", src: "\\times" }).ok).toBe(true);
    expect(check({ block_id: "b", kind: "FORMULA", src: "\\alpha \\cdot \\frac{R_c}{r_{be}}" }).ok).toBe(true);
    expect(
      check({ block_id: "b", kind: "FORMULA", src: "\\begin{pmatrix} 1 & 0 \\\\ 0 & 1 \\end{pmatrix}" }).ok,
    ).toBe(true);
  });

  it("代码括号配对只看字符串与注释之外，注释符随语言走", () => {
    expect(check({ block_id: "b", kind: "CODE", lang: "python", code: "  " }).message).toBe("代码不能为空。");
    expect(check({ block_id: "b", kind: "CODE", lang: "python", code: "print(1" }).message).toBe("括号未闭合：(。");
    expect(check({ block_id: "b", kind: "CODE", lang: "python", code: "a)" }).message).toBe("括号不配对：)。");
    expect(check({ block_id: "b", kind: "CODE", lang: "python", code: 'x = "(]"\n# ) (\nprint(1)' }).ok).toBe(true);
    // 三引号文档字符串整段跳过。
    expect(check({ block_id: "b", kind: "CODE", lang: "python", code: '"""说明 ) 与 ("""\nprint(1)' }).ok).toBe(true);
    // C 的 // 与块注释、MATLAB 的 % 都不能被当成括号。
    expect(check({ block_id: "b", kind: "CODE", lang: "c", code: "int a[2]; // ]\n/* ) ( */" }).ok).toBe(true);
    expect(check({ block_id: "b", kind: "CODE", lang: "matlab", code: "x = [1 2]; % ]\ny = x(1);" }).ok).toBe(true);
    // 注释之外的括号照旧要拦。
    expect(check({ block_id: "b", kind: "CODE", lang: "c", code: "int a[2;" }).message).toBe("括号未闭合：[。");
    expect(check({ block_id: "b", kind: "CODE", lang: "matlab", code: "y = x(1;" }).message).toBe("括号未闭合：(。");
  });

  it("MATLAB 的撇号按位置区分转置与字符串", () => {
    // 转置跟在操作数后面，不开字符串：早先整行被当字符串吞掉，反报"括号未闭合"。
    expect(check({ block_id: "b", kind: "CODE", lang: "matlab", code: "y = (A' + B);" }).ok).toBe(true);
    expect(check({ block_id: "b", kind: "CODE", lang: "matlab", code: "z = A.';" }).ok).toBe(true);
    expect(check({ block_id: "b", kind: "CODE", lang: "matlab", code: "v = x(1)';" }).ok).toBe(true);
    // 字符串里照样跳过括号，连写两个引号表示一个引号。
    expect(check({ block_id: "b", kind: "CODE", lang: "matlab", code: "disp('it''s (')" }).ok).toBe(true);
    expect(check({ block_id: "b", kind: "CODE", lang: "matlab", code: "s = '(]';" }).ok).toBe(true);
    // 含转置的行里真少了右括号，仍然要拦。
    expect(check({ block_id: "b", kind: "CODE", lang: "matlab", code: "y = (A' + B;" }).message).toBe(
      "括号未闭合：(。",
    );
  });

  it("表格查表题、表头空列与重复列名，空格不算重复", () => {
    expect(
      check({ block_id: "b", kind: "DATA_TABLE", caption: "", head: ["参数", "数值"], rows: [] }).message,
    ).toBe("表题不能为空（格式规范：表 n + 表题）。");
    expect(
      check({ block_id: "b", kind: "DATA_TABLE", caption: "工作点", head: ["参数", " "], rows: [] }).message,
    ).toBe("表头第 2 列为空。");
    expect(
      check({ block_id: "b", kind: "DATA_TABLE", caption: "工作点", head: ["参数", "参数"], rows: [] }).message,
    ).toBe("表头列名重复：参数。");
    // 空数据单元格不报错（归 #24 辅助建议）。
    expect(
      check({ block_id: "b", kind: "DATA_TABLE", caption: "工作点", head: ["参数", "数值"], rows: [["", ""]] }).ok,
    ).toBe(true);
  });

  it("图片要文件 + 图题，附件只要文件", () => {
    expect(check({ block_id: "b", kind: "WAVEFORM_IMAGE", caption: "空载", file: null }).message).toBe("请先上传图片。");
    const file = { file_id: 7, name: "no-load.png", size_bytes: 1024, content_type: "image/png" };
    expect(check({ block_id: "b", kind: "WAVEFORM_IMAGE", caption: "", file }).message).toBe(
      "图题不能为空（格式规范：图 n + 图题）。",
    );
    expect(check({ block_id: "b", kind: "ATTACHMENT", file: null }).message).toBe("请先上传附件。");
    expect(check({ block_id: "b", kind: "ATTACHMENT", file }).ok).toBe(true);
  });

  it("新块一律从空态开始", () => {
    expect(validateBlock(emptyBlock("TEXT")).ok).toBe(false);
    expect(emptyBlock("DATA_TABLE").kind).toBe("DATA_TABLE");
    expect(emptyBlock("CODE")).toMatchObject({ lang: "python", code: "" });
    expect(emptyBlock("TEXT").block_id).not.toBe(emptyBlock("TEXT").block_id);
  });
});

describe("插入块的可删除性（free 标记入库）", () => {
  it("学生插入的块刷新后仍可删除，模板预置/导入块默认可删性不变", () => {
    const inserted = emptyBlock("TEXT", true);
    const models: SectionModel[] = [
      {
        key: "purpose",
        title: "实验目的",
        required: true,
        locked: true,
        answerType: "TEXT",
        blocks: [{ block_id: "preset", kind: "TEXT", text: "模板预置。" }, inserted],
      },
    ];
    const again = toSectionModel(fromSectionModel(models), TEMPLATE);
    expect(again[0].blocks.map((block) => Boolean(block.free))).toEqual([false, true]);
    expect(again[0].blocks[1].block_id).toBe(inserted.block_id);
  });

  it("free 是布尔值，不进纯文本，证据偏移口径不受影响", () => {
    const withFree = {
      blocks: [
        { block_id: "b1", kind: "TEXT", content: "结果✅正确", free: true },
        { block_id: "b2", kind: "TEXT", content: "误差 2.1%" },
      ],
    };
    const withoutFree = {
      blocks: [
        { block_id: "b1", kind: "TEXT", content: "结果✅正确" },
        { block_id: "b2", kind: "TEXT", content: "误差 2.1%" },
      ],
    };
    expect(sectionPlainText(withFree)).toBe(sectionPlainText(withoutFree));
  });

  it("未标 free 的旧正文不会被读成可删除", () => {
    const models = toSectionModel({ sections: { purpose: { blocks: [{ block_id: "p1", kind: "TEXT", text: "验证增益。" }] } } }, TEMPLATE);
    expect(models[0].blocks[0].free).toBeUndefined();
  });
});

describe("必要项门槛", () => {
  const models = (withData: boolean, withWave: boolean): SectionModel[] => [
    {
      key: "purpose",
      title: "实验目的",
      required: true,
      locked: true,
      answerType: "TEXT",
      blocks: [{ block_id: "p1", kind: "TEXT", text: "验证静态工作点对波形的影响。" }],
    },
    {
      key: "data",
      title: "数据记录",
      required: true,
      locked: true,
      answerType: "DATA_TABLE",
      blocks: withData
        ? [{ block_id: "t1", kind: "DATA_TABLE", caption: "静态工作点", head: ["参数", "数值"], rows: [["Vce", "6.1"]] }]
        : [emptyBlock("DATA_TABLE")],
    },
    {
      key: "wave",
      title: "仿真与波形",
      required: true,
      locked: true,
      answerType: "WAVEFORM_IMAGE",
      blocks: withWave
        ? [
            {
              block_id: "w1",
              kind: "WAVEFORM_IMAGE",
              caption: "空载输出波形",
              file: { file_id: 9, name: "a.png", size_bytes: 2048, content_type: "image/png" },
            },
          ]
        : [],
    },
  ];

  it("只数模板必要章节，且按 answer_type 认块", () => {
    const progress = requiredProgress(models(false, false));
    expect(progress).toMatchObject({ done: 1, total: 3 });
    expect(progress.missing.map((item) => item.key)).toEqual(["data", "wave"]);
    expect(requiredProgress(models(true, true)).done).toBe(3);
  });

  it("缺项提示说清还差哪一类块", () => {
    const missing = requiredProgress(models(false, false)).missing;
    expect(missing[0].hint).toBe("数据记录：还缺一个数据表格内容块");
  });

  it("模板未标必要项时 total 为 0，不假装完成", () => {
    expect(requiredProgress([])).toMatchObject({ done: 0, total: 0, missing: [] });
  });
});

describe("正文容量闸", () => {
  it("字节口径与后端一致（UTF-8 序列化）", () => {
    const content = fromSectionModel([
      {
        key: "purpose",
        title: "实验目的",
        required: true,
        locked: true,
        answerType: "TEXT",
        blocks: [{ block_id: "p1", kind: "TEXT", text: "验证" }],
      },
    ]);
    expect(contentBytes(content)).toBe(new TextEncoder().encode(JSON.stringify(content)).length);
    expect(contentSizeProblem(content)).toBeNull();
  });

  it("超过 1 MiB 给出可解释的红线，而不是让后端报错", () => {
    const content = { sections: { purpose: { blocks: [{ block_id: "p", kind: "TEXT", text: "字".repeat(400000) }] } } };
    expect(MAX_CONTENT_BYTES).toBe(1024 * 1024);
    expect(contentSizeProblem(content)).toContain("超过");
  });
});
