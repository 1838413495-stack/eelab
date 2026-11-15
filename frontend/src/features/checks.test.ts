import { describe, expect, it } from "vitest";
import {
  auxChecks,
  partitionChecks,
  readCheckIgnores,
  withCheckIgnores,
  type CheckIgnore,
} from "@/features/checks";
import type { ReportBlock, SectionModel } from "@/features/reportContent";

function section(key: string, blocks: ReportBlock[]): SectionModel {
  return { key, title: key, required: false, locked: true, answerType: "TEXT", blocks };
}

const table = (over: Partial<Extract<ReportBlock, { kind: "DATA_TABLE" }>> = {}): ReportBlock => ({
  block_id: "t1",
  kind: "DATA_TABLE",
  caption: "静态工作点",
  head: ["测量点", "UB/V", "UCE"],
  rows: [
    ["Q1", "2.91", "3.84"],
    ["Q2", "2.88", ""],
  ],
  ...over,
});

describe("辅助检查引擎（#24）", () => {
  it("数值列符号表头缺单位才提示，带单位/中文/非数值列不提示", () => {
    const checks = auxChecks([section("s", [table()])]);
    const unit = checks.filter((c) => c.kind === "数据单位");
    expect(unit).toHaveLength(1);
    expect(unit[0].label).toBe("表 1 的 UCE 列未标注单位。");
    expect(unit[0].id).toBe("unit:t1:UCE");
    expect(unit[0].section_key).toBe("s");
    expect(unit[0].ignorable).toBe(true);
    // UB/V 带单位、测量点是中文，都不提示。
    expect(auxChecks([section("s", [table({ head: ["测量点", "UB/V"], rows: [["Q1", "2.91"]] })])]).filter(
      (c) => c.kind === "数据单位",
    )).toHaveLength(0);
    // 符号表头但列里不是数值，不提示。
    expect(
      auxChecks([section("s", [table({ head: ["UCE"], rows: [["abc"]] })])]).filter((c) => c.kind === "数据单位"),
    ).toHaveLength(0);
  });

  it("空单元格聚合一条并列出位置，全空表说还没有数据", () => {
    const checks = auxChecks([section("s", [table()])]);
    const empty = checks.find((c) => c.kind === "表格完整性");
    expect(empty?.label).toBe("表 1 存在空单元格（Q2 · UCE）。");
    expect(empty?.id).toBe("empty:t1");
    const allEmpty = auxChecks([section("s", [table({ rows: [["", "", ""], ["", "", ""]] })])]);
    expect(allEmpty.find((c) => c.kind === "表格完整性")?.label).toBe("表 1 还没有填入数据。");
    // 表头没立起来的默认空表不刷建议。
    expect(auxChecks([section("s", [table({ head: ["", "", ""], rows: [["", "", ""]] })])])).toHaveLength(0);
  });

  it("波形图注缺空载/负载才提示，电路图不查", () => {
    const wave: ReportBlock = { block_id: "w1", kind: "WAVEFORM_IMAGE", caption: "输出波形", file: null };
    const checks = auxChecks([section("s", [wave])]);
    expect(checks).toHaveLength(1);
    expect(checks[0].kind).toBe("格式");
    expect(checks[0].label).toBe("图 1 图注未注明仿真条件（空载/负载）。");
    expect(auxChecks([section("s", [{ ...wave, caption: "空载输出波形" }])])).toHaveLength(0);
    const circuit: ReportBlock = { block_id: "c1", kind: "CIRCUIT_IMAGE", caption: "电路", file: null };
    expect(auxChecks([section("s", [circuit])])).toHaveLength(0);
  });

  it("编号按文档顺序派生，前插块后前缀同步", () => {
    const first: ReportBlock = { block_id: "w0", kind: "WAVEFORM_IMAGE", caption: "波形", file: null };
    const checks = auxChecks([section("s", [first, table()])]);
    expect(checks.find((c) => c.block_id === "w0")?.label.startsWith("图 1")).toBe(true);
    expect(checks.find((c) => c.block_id === "t1")?.label.startsWith("表 1")).toBe(true);
  });
});

describe("忽略记录读写（#24）", () => {
  const ignore: CheckIgnore = { id: "unit:t1:UCE", ignored_at: "2026-11-15T10:00:00Z", actor: { user_id: 7, name: "学生" } };

  it("读：脏数据丢弃，合法记录保留", () => {
    expect(readCheckIgnores(null)).toEqual([]);
    expect(readCheckIgnores({})).toEqual([]);
    expect(readCheckIgnores({ check_ignores: [ignore, { id: "" }, "x", { id: "a", ignored_at: 1 }] })).toEqual([ignore]);
  });

  it("合并：空数组移除键，非空写入", () => {
    expect(withCheckIgnores({ sections: {} }, [])).toEqual({ sections: {} });
    expect(withCheckIgnores({ sections: {} }, [ignore])).toEqual({ sections: {}, check_ignores: [ignore] });
    // 不覆盖正文其它键。
    expect(withCheckIgnores({ sections: { a: 1 }, check_ignores: [] }, [ignore])).toEqual({
      sections: { a: 1 },
      check_ignores: [ignore],
    });
  });

  it("分区：未处理与已忽略分开，忽略记录带时间", () => {
    const checks = auxChecks([section("s", [table()])]);
    const { open, ignored } = partitionChecks(checks, [ignore]);
    expect(open.some((c) => c.id === "unit:t1:UCE")).toBe(false);
    expect(ignored).toHaveLength(1);
    expect(ignored[0].check.id).toBe("unit:t1:UCE");
    expect(ignored[0].ignore.ignored_at).toBe(ignore.ignored_at);
    expect(open.length).toBe(checks.length - 1);
  });
});