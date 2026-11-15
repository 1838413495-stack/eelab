import katex from "katex";
import "katex/dist/katex.min.css";

/**
 * 公式块的解析与渲染（docs/content-blocks.md 第 2/5 节：正式以 KaTeX 解析失败为准）。
 *
 * 校验与渲染共用一次 `renderToString`：KaTeX 给出的 ParseError 是唯一事实源，
 * 只有它认不出的写法才算错；原先原型里的手写白名单（`\times` 之外全拒）已删除，
 * 否则学生用 `\approx`、`\begin{pmatrix}` 这类合法写法会被自己的工具拦下。
 *
 * 错误文案沿用 #35 的冻结口径（未知命令 / 未闭合的 { / 多余的 } / 命令缺少参数）。
 * KaTeX 的原文会随版本变化，所以映射只认句式、并在版本升级时由测试兜底，不把英文原文
 * 直接端给学生。KaTeX 没覆盖的句式给中文前缀 + 去上下文的原文，宁可难看也不假装懂。
 */

export type FormulaCheck = { ok: true; html: string } | { ok: false; message: string };

const ERROR_PREFIX = /^KaTeX parse error:\s*/;
const ERROR_TAIL = /\s+at (?:position \d+|end of input):[\s\S]*$/;

function cleanMessage(raw: string): string {
  return raw.replace(ERROR_PREFIX, "").replace(ERROR_TAIL, "").replace(/\.$/, "");
}

/** 括号是否还开着：KaTeX 对「\frac{1」与「\frac」给同一句英文，中文文案要靠源码区分。 */
function braceOpen(src: string): boolean {
  let depth = 0;
  for (let index = 0; index < src.length; index += 1) {
    const char = src[index];
    if (char === "\\") {
      index += 1;
      continue;
    }
    if (char === "{") depth += 1;
    else if (char === "}") depth -= 1;
  }
  return depth > 0;
}

function copyFor(src: string, error: unknown): string {
  const message = cleanMessage(error instanceof Error ? error.message : String(error));
  const unknown = /^Undefined control sequence:\s*(\\.*)$/.exec(message);
  if (unknown) return `未知命令 ${unknown[1]}。`;
  if (/^Expected 'EOF', got '\}'/.test(message)) return "多余的 }。";
  if (/^Unexpected end of input in a macro argument/.test(message)) {
    return braceOpen(src) ? "未闭合的 {。" : "命令缺少参数。";
  }
  if (/^Expected '\}', got 'EOF'/.test(message)) return "未闭合的 {。";
  if (/^Expected group/.test(message)) return "命令缺少参数。";
  if (/^Expected & or/.test(message)) return "矩阵环境缺 \\end。";
  return `公式无法解析：${message}。`;
}

export function checkFormula(src: string): FormulaCheck {
  if (!src.trim()) return { ok: false, message: "公式为空。" };
  try {
    const html = katex.renderToString(src, {
      displayMode: true,
      throwOnError: true,
      strict: false,
      trust: false,
      output: "htmlAndMathml",
    });
    return { ok: true, html };
  } catch (error) {
    return { ok: false, message: copyFor(src, error) };
  }
}

export function formulaProblem(src: string): string | null {
  const result = checkFormula(src);
  return result.ok ? null : result.message;
}
