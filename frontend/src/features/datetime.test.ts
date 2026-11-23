import { describe, expect, it } from "vitest";
import { formatDate, formatDateTime } from "@/features/datetime";

describe("统一时间口径（#20 复核：真实服务 ISO 串不得裸奔）", () => {
  it("formatDateTime 把带毫秒的 Z 串翻成本地 年-月-日 时:分", () => {
    const out = formatDateTime("2026-12-14T10:58:11.797Z");
    expect(out).toMatch(/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$/);
    expect(out).not.toContain("T");
    expect(out).not.toContain("Z");
  });

  it("formatDate 只留日期段（截止日口径）", () => {
    expect(formatDate("2026-12-14T10:58:11.797Z")).toMatch(/^\d{4}-\d{2}-\d{2}$/);
  });

  it("空值给破折号、非法串原样露出而不是 NaN", () => {
    expect(formatDateTime(null)).toBe("—");
    expect(formatDateTime(undefined)).toBe("—");
    expect(formatDateTime("")).toBe("—");
    expect(formatDateTime("不是时间")).toBe("不是时间");
  });
});
