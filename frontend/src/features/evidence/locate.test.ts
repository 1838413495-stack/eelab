import { describe, expect, it } from "vitest";
import type { EvidenceRecordRead } from "@/api/modules/aiReviews";
import {
  boxPercentStyle,
  codeLineRange,
  describeTarget,
  evidenceTarget,
  firstImageBlockId,
  locateBlock,
  sliceCodePoints,
  tableCellText,
} from "@/features/evidence/locate";

/** #29 证据定位纯函数：码点口径、locator 解析、越界降级都要钉住。 */

function evidence(over: Partial<EvidenceRecordRead> = {}): EvidenceRecordRead {
  return {
    id: 1,
    result_id: 1,
    dimension_id: null,
    source: "REPORT",
    kind: "TEXT",
    report_version: 2,
    section_key: "data",
    file_id: null,
    page: null,
    start_offset: null,
    end_offset: null,
    locator: null,
    excerpt: null,
    confidence: null,
    created_at: "2026-11-13T18:00:00.000Z",
    ...over,
  } as EvidenceRecordRead;
}

describe("evidenceTarget", () => {
  it("MATERIAL 证据只看页码与文件，不找正文块", () => {
    expect(evidenceTarget(evidence({ source: "MATERIAL", file_id: 9002, locator: { page: 3 } }))).toEqual({
      kind: "page",
      fileId: 9002,
      page: 3,
    });
  });

  it("TEXT 带码点区间；FORMULA 缺偏移则整块", () => {
    expect(evidenceTarget(evidence({ kind: "TEXT", start_offset: 4, end_offset: 9, locator: { block_id: "b1" } }))).toEqual({
      kind: "text",
      blockId: "b1",
      start: 4,
      end: 9,
    });
    expect(evidenceTarget(evidence({ kind: "FORMULA", locator: { block_id: "f1" } }))).toEqual({
      kind: "text",
      blockId: "f1",
      start: null,
      end: null,
    });
  });

  it("TABLE 保留 0 基行列与表头；CODE 行号下限为 1 且 to≥from", () => {
    expect(evidenceTarget(evidence({ kind: "TABLE", locator: { block_id: "t", row: 2, column: 1, header: "增益实测" } }))).toEqual({
      kind: "cell",
      blockId: "t",
      row: 2,
      column: 1,
      header: "增益实测",
    });
    expect(evidenceTarget(evidence({ kind: "CODE", locator: { line_from: 0, line_to: -2 } }))).toMatchObject({
      kind: "lines",
      from: 1,
      to: 1,
    });
  });

  it("IMAGE 包围盒截断到 0..1", () => {
    expect(evidenceTarget(evidence({ kind: "IMAGE", locator: { x: -0.2, y: 0.5, w: 1.4, h: 0.9 } }))).toEqual({
      kind: "box",
      blockId: null,
      x: 0,
      y: 0.5,
      w: 1,
      h: 0.5,
    });
  });

  it("locator 是字符串数字也认；未知 kind 降级 unsupported", () => {
    expect(evidenceTarget(evidence({ kind: "TABLE", locator: { row: "3", column: "1" } }))).toMatchObject({ row: 3, column: 1 });
    expect(evidenceTarget(evidence({ kind: "AUDIO" as never }))).toEqual({ kind: "unsupported" });
  });
});

describe("码点切片与落点查找", () => {
  const text = "测得 ICQ=2.4mA😀，增益约 10 倍。";

  it("代理对算一个字：emoji 前后切片不串位", () => {
    const chars = Array.from(text);
    expect(chars.length).toBe(text.length - 1);
    expect(sliceCodePoints(text, 10, 11)).toBe(chars[10]);
    expect(sliceCodePoints(text, null, null)).toBe(text);
    expect(sliceCodePoints(text, 30, 40)).toBe("");
    expect(sliceCodePoints(text, 5, 2)).toBe("");
  });

  it("locateBlock 跨章节按 block_id 找回块", () => {
    const content = {
      sections: {
        purpose: { blocks: [{ block_id: "a", kind: "TEXT", text: "目的" }] },
        data: { blocks: [{ block_id: "b", kind: "CODE", lang: "py", code: "x=1" }] },
      },
    };
    expect(locateBlock(content as never, "b")).toMatchObject({ kind: "CODE" });
    expect(locateBlock(content as never, "zz")).toBeNull();
    expect(locateBlock(null, "b")).toBeNull();
  });

  it("IMAGE 缺 block_id 时回退章节/全文档第一张图", () => {
    const content = {
      sections: {
        purpose: { blocks: [{ block_id: "a", kind: "TEXT", text: "目的" }] },
        data: {
          blocks: [
            { block_id: "img1", kind: "CIRCUIT_IMAGE", caption: "", file: null },
            { block_id: "img2", kind: "WAVEFORM_IMAGE", caption: "", file: null },
          ],
        },
      },
    };
    expect(firstImageBlockId(content as never, "data")).toBe("img1");
    expect(firstImageBlockId(content as never, "purpose")).toBe("img1");
    expect(firstImageBlockId(content as never, null)).toBe("img1");
    expect(firstImageBlockId({ sections: { purpose: { blocks: [] } } } as never, null)).toBeNull();
  });

  it("表格单元格越界返回 null；代码行区间截到真实行数", () => {
    const table = { block_id: "t", kind: "DATA_TABLE", caption: "", head: ["f", "Av"], rows: [["100", "9.8"], ["10k", "8.9"]] };
    expect(tableCellText(table as never, 1, 1)).toBe("8.9");
    expect(tableCellText(table as never, 5, 0)).toBeNull();
    const code = { block_id: "c", kind: "CODE", lang: "py", code: "l1\nl2\nl3" };
    expect(codeLineRange(code as never, 2, 9)).toEqual([2, 3]);
    expect(codeLineRange(null, 1, 2)).toEqual([0, 0]);
  });
});

describe("展示口径", () => {
  it("包围盒换成百分比样式", () => {
    expect(boxPercentStyle({ x: 0.62, y: 0.55, w: 0.3, h: 0.32 })).toEqual({
      left: "62%",
      top: "55%",
      width: "30%",
      height: "32%",
    });
  });

  it("定位说明说人话", () => {
    expect(describeTarget(evidence(), { kind: "text", blockId: null, start: 4, end: 9 })).toBe("第 5–9 字");
    expect(describeTarget(evidence(), { kind: "cell", blockId: null, row: 2, column: 1, header: "增益实测" })).toBe(
      "表格「增益实测」列，第 3 行",
    );
    expect(describeTarget(evidence(), { kind: "page", fileId: null, page: 3 })).toBe("指导书第 3 页");
  });
});
