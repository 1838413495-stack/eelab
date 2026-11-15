import type { ReportContent, ReportStatus } from "@/api/modules/reports";
import { sectionPlainText } from "@/features/reportContent";

/**
 * #21 报告视图的纯计算：把状态机映射成"处理进度"阶段，从正文里取一个章节的纯文本。
 * 放这里是为了单测覆盖，页面只做渲染。
 */

export const REPORT_STAGES = ["已提交", "解析中", "待评阅", "已评阅", "成绩发布"] as const;

/** 状态 → 当前阶段下标；未进入提交管线（草稿/退回/撤回）返回 null。 */
export function reportStageIndex(status: ReportStatus): number | null {
  switch (status) {
    case "SUBMITTED":
    case "PARSING":
      return 1;
    case "AWAITING_REVIEW":
      return 2;
    case "CONFIRMED":
      return 3;
    case "PUBLISHED":
      return 4;
    default:
      return null;
  }
}

/**
 * 章节纯文本：只读视图与证据偏移共用 `reportContent.sectionPlainText` 一套口径，
 * 块形状与历史 `sections[key].text` 都能取到，不再各写一份抽取逻辑。
 */
export function sectionTextFromContent(content: ReportContent | null | undefined, key: string): string {
  if (!content || typeof content !== "object") return "";
  const sections = (content as { sections?: unknown }).sections;
  if (!sections || typeof sections !== "object") return "";
  const entry = (sections as Record<string, unknown>)[key];
  return entry === undefined ? "" : sectionPlainText(entry);
}
