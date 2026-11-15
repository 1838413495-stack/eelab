import { describe, expect, it } from "vitest";
import type { ReportStatus } from "@/api/modules/reports";
import { REPORT_STAGES, reportStageIndex, sectionTextFromContent } from "./reportView";

describe("reportStageIndex 状态机 → 处理进度阶段", () => {
  it("未提交与退回/撤回不进阶段条", () => {
    const beforeSubmit: ReportStatus[] = ["DRAFT", "RETURNED", "WITHDRAWN"];
    for (const status of beforeSubmit) expect(reportStageIndex(status)).toBeNull();
  });

  it("提交后按管线推进，且不越过阶段表", () => {
    expect(reportStageIndex("SUBMITTED")).toBe(1);
    expect(reportStageIndex("PARSING")).toBe(1);
    expect(reportStageIndex("AWAITING_REVIEW")).toBe(2);
    expect(reportStageIndex("CONFIRMED")).toBe(3);
    expect(reportStageIndex("PUBLISHED")).toBe(REPORT_STAGES.length - 1);
  });

  it("八值状态都有确定的阶段归属", () => {
    const all: ReportStatus[] = [
      "DRAFT",
      "SUBMITTED",
      "PARSING",
      "AWAITING_REVIEW",
      "CONFIRMED",
      "PUBLISHED",
      "RETURNED",
      "WITHDRAWN",
    ];
    for (const status of all) {
      const index = reportStageIndex(status);
      expect(index === null || index >= 0).toBe(true);
      if (index !== null) expect(REPORT_STAGES[index]).toBeTruthy();
    }
  });
});

/**
 * 抽取口径整体交给 `reportContent.sectionPlainText`（与后端 parsing.py 逐字符对齐，
 * 已在 reportContent.test.ts 里钉住），这里只验"章节节点取出来了没有"。
 */
describe("sectionTextFromContent 正文抽取", () => {
  it("历史 sections[key].text 与块形状都取得到文本", () => {
    expect(sectionTextFromContent({ sections: { purpose: { text: "验证增益" } } }, "purpose")).toBe("验证增益");
    expect(
      sectionTextFromContent(
        { sections: { purpose: { blocks: [{ block_id: "p1", kind: "TEXT", text: "块里的文本" }] } } },
        "purpose",
      ),
    ).toBe("块里的文本");
    expect(sectionTextFromContent({ sections: { purpose: { text: "验证增益" } } }, "data")).toBe("");
  });

  it("正文形状不对时按未填写处理，不抛错", () => {
    expect(sectionTextFromContent(null, "purpose")).toBe("");
    expect(sectionTextFromContent({}, "purpose")).toBe("");
    expect(sectionTextFromContent({ sections: null }, "purpose")).toBe("");
    expect(sectionTextFromContent({ sections: { purpose: { text: 42 } } }, "purpose")).toBe("");
    // 章节节点直接是字符串也是后端会取到值的一种形状，不再当成"没填"静默丢掉。
    expect(sectionTextFromContent({ sections: { purpose: "文本直接放这儿" } }, "purpose")).toBe("文本直接放这儿");
  });
});
