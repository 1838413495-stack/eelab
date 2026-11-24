import { describe, expect, it } from "vitest";
import {
  AI_DISCLAIMER,
  AI_TOTAL_WITHHELD_LABEL,
  PROVENANCE_LABEL,
  RESOLVED_STATUS_LABEL,
  RESOLVED_STATUS_TONE,
  SEVERITY_LABEL,
  SEVERITY_TONE,
  UNCERTAINTY_CODES,
  UNCERTAINTY_CODE_LABEL,
  VERDICT_NHR_LABEL,
  evidenceKindLabel,
  evidenceSourceLabel,
  fieldStatusTone,
  formatConfidence,
  provenanceOf,
  severityIcon,
  uncertaintyCodeIcon,
  uncertaintyCodeLabel,
} from "@/features/aiState";

/** 词表测试守的是 docs/ai-visual-language.md 的表格，改文案要同步改规范。 */

describe("疑点 code 封闭词表", () => {
  it("九个 code 都有中文与图标，一个不多一个不少", () => {
    expect(UNCERTAINTY_CODES).toHaveLength(9);
    expect(Object.keys(UNCERTAINTY_CODE_LABEL).sort()).toEqual([...UNCERTAINTY_CODES].sort());
    for (const code of UNCERTAINTY_CODES) {
      expect(uncertaintyCodeLabel(code)).not.toBe(code);
      expect(uncertaintyCodeIcon(code)).toBeTruthy();
    }
  });

  it("词表外的 code 原样显示且拿不到图标", () => {
    expect(uncertaintyCodeLabel("FUTURE_CODE")).toBe("FUTURE_CODE");
    expect(uncertaintyCodeIcon("FUTURE_CODE")).toBeNull();
  });
});

describe("严重度与处置态", () => {
  it("高危红、中取样绿、低灰", () => {
    expect(SEVERITY_TONE).toEqual({ HIGH: "error", MEDIUM: "warning", LOW: "neutral" });
    expect(SEVERITY_LABEL).toEqual({ HIGH: "高危", MEDIUM: "中", LOW: "低" });
    for (const severity of ["HIGH", "MEDIUM", "LOW"] as const) {
      expect(severityIcon(severity)).toBeTruthy();
    }
  });

  it("已采信是成功绿，已改判是进行中——改判不得复用成功色", () => {
    expect(RESOLVED_STATUS_LABEL.ACCEPTED).toBe("已采信");
    expect(RESOLVED_STATUS_LABEL.OVERRIDDEN).toBe("已改判");
    expect(RESOLVED_STATUS_TONE.ACCEPTED).toBe("success");
    expect(RESOLVED_STATUS_TONE.OVERRIDDEN).toBe("processing");
  });
});

describe("来源层", () => {
  it("教师改过即教师为准", () => {
    expect(provenanceOf(false)).toBe("ai");
    expect(provenanceOf(true)).toBe("teacher");
    expect(PROVENANCE_LABEL.ai).toBe("AI 生成 · 未确认");
    expect(PROVENANCE_LABEL.teacher).toBe("教师为准");
  });

  it("AI 草案里的 PRESENT 不给成功绿（禁则 1）", () => {
    expect(fieldStatusTone("PRESENT", "ai")).toBe("processing");
    expect(fieldStatusTone("PRESENT", "teacher")).toBe("success");
    expect(fieldStatusTone("MISSING", "ai")).toBe("warning");
    expect(fieldStatusTone("UNCERTAIN", "teacher")).toBe("error");
  });
});

describe("固定文案", () => {
  it("免责句与 NHR 口径只有一个写法", () => {
    expect(AI_DISCLAIMER).toBe("仅供教师参考，不构成最终成绩");
    expect(VERDICT_NHR_LABEL).toBe("待人工判断");
    expect(AI_TOTAL_WITHHELD_LABEL).toBe(`${VERDICT_NHR_LABEL}，不给总分`);
  });
});

describe("置信度与证据标识", () => {
  it("字符串 Decimal 转百分比，非法值给破折号", () => {
    expect(formatConfidence("0.93")).toBe("93%");
    expect(formatConfidence(0.5)).toBe("50%");
    expect(formatConfidence(null)).toBe("—");
    expect(formatConfidence("abc")).toBe("—");
  });

  it("kind / source 的中文只有一套", () => {
    expect([
      evidenceKindLabel("TEXT"),
      evidenceKindLabel("FORMULA"),
      evidenceKindLabel("TABLE"),
      evidenceKindLabel("CODE"),
      evidenceKindLabel("IMAGE"),
    ]).toEqual(["文字", "公式", "表格", "代码", "图像"]);
    expect(evidenceSourceLabel("MATERIAL")).toBe("指导书");
    expect(evidenceSourceLabel("REPORT")).toBe("报告");
  });
});
