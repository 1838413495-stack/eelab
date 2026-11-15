import { describe, expect, it } from "vitest";
import { checkFormula, formulaProblem } from "@/features/formula";

/**
 * KaTeX 是公式校验的唯一事实源（docs/content-blocks.md 第 2/5 节）。
 * 这里锁两件事：错误句式到 #35 中文文案的映射（KaTeX 升版会改英文原文），
 * 以及渲染产物确实是 KaTeX 结构而不是源码回声。
 */
describe("公式校验与渲染", () => {
  it("合法公式渲染出 KaTeX 结构，源码只留在 MathML 的可访问性标注里", () => {
    const result = checkFormula("A_u = -\\frac{\\beta R_c}{r_{be}}");
    expect(result.ok).toBe(true);
    if (!result.ok) return;
    expect(result.html).toContain('class="katex"');
    expect(result.html).toContain("<math");
    expect(result.html).toContain('annotation encoding="application/x-tex"');
  });

  it("空公式不当作解析失败，直接说没填", () => {
    expect(formulaProblem("   ")).toBe("公式为空。");
  });

  it("KaTeX 的英文句式映射成 #35 冻结文案", () => {
    expect(formulaProblem("\\frac{1")).toBe("未闭合的 {。");
    expect(formulaProblem("a^{2")).toBe("未闭合的 {。");
    expect(formulaProblem("a}")).toBe("多余的 }。");
    expect(formulaProblem("\\foo")).toBe("未知命令 \\foo。");
    expect(formulaProblem("\\frac{1}")).toBe("命令缺少参数。");
    expect(formulaProblem("\\begin{matrix}a")).toBe("矩阵环境缺 \\end。");
  });

  it("KaTeX 没覆盖的句式保留原文，但先去掉了位置上下文", () => {
    expect(formulaProblem("\\left( x")).toBe("公式无法解析：Expected '\\right', got 'EOF'。");
  });

  it("曾经被手写白名单误杀的合法写法全部放行", () => {
    for (const src of [
      "a \\ b",
      "\\approx",
      "\\begin{pmatrix} 1 & 0 \\\\ 0 & 1 \\end{pmatrix}",
      "\\sqrt[3]{x}",
      "\\displaystyle\\int_0^T e^{-t}\\,dt",
    ]) {
      expect(formulaProblem(src), src).toBeNull();
    }
  });
});
