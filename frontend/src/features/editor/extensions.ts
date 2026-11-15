import { StarterKit } from "@tiptap/starter-kit";
import { ReportCommands } from "./commands";
import { ReportContentSchema } from "./schema";

/**
 * 编辑器扩展清单（#22）。
 *
 * 正文 JSON 只认七类块，标题/列表/引用/行内标记进来后会在序列化时静默丢内容，
 * 所以这里把 StarterKit 里对不上形状的都关掉，只留历史与光标辅助。
 * 公式与代码的专业编辑器归 #23：那时换的是 NodeView 的渲染，不是这份清单。
 */
export const REPORT_EDITOR_EXTENSIONS = [
  StarterKit.configure({
    bold: false,
    italic: false,
    strike: false,
    underline: false,
    code: false,
    link: false,
    heading: false,
    blockquote: false,
    bulletList: false,
    orderedList: false,
    listItem: false,
    listKeymap: false,
    codeBlock: false,
    horizontalRule: false,
    hardBreak: false,
    // 章节就是文档的顶层结构，末尾补一个段落会造出正文里没有的空块。
    trailingNode: false,
    // paragraph 保留：PM 的基础命令假设有它。它进不了章节的 content 表达式，粘贴时会被丢弃。
  }),
  ReportContentSchema,
  ReportCommands,
];
