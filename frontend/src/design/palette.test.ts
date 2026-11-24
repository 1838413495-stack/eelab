import { readdirSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { join, resolve } from "node:path";

import { describe, expect, it } from "vitest";

import { eelabTheme } from "./antd-theme";
import { tokens } from "./tokens";

/**
 * 色板守卫。tokens.json 是唯一色源：antd 主题、tokens.css 变量表、对比度校验都从它派生，
 * 业务代码里写死一个色值就等于绕过这条派生链——换色时它不变，校验也看不见它。
 */

// 6/8 位十六进制；3/4 位必须含字母，否则「账号 #1001」这类文本会被误判。
const HEX = /#(?:[0-9a-fA-F]{6,8}|(?=[0-9a-fA-F]*[a-fA-F])[0-9a-fA-F]{3,4})\b(?![-\w])/;
const RGB = /\brgba?\(\s*\d/;

const srcRoot = resolve(fileURLToPath(new URL("..", import.meta.url)));
const designRoot = join(srcRoot, "design");

function sourceFiles(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const path = resolve(dir, entry.name);
    if (entry.isDirectory()) return path === designRoot ? [] : sourceFiles(path);
    return /\.(ts|tsx|css)$/.test(entry.name) && !path.endsWith(".test.ts") ? [path] : [];
  });
}

describe("色板基线", () => {
  it("主色取设计基线的青绿，antd 主题与 token 同源", () => {
    expect(tokens.color.brand.primary).toBe("#087C88");
    expect(eelabTheme.token?.colorPrimary).toBe(tokens.color.brand.primary);
  });

  it("业务代码不出现字面色值，颜色一律走 token", () => {
    const offenders = sourceFiles(srcRoot).flatMap((file) =>
      readFileSync(file, "utf8")
        .split(/\r?\n/)
        .map((text, index) => ({ text, line: index + 1 }))
        .filter(({ text }) => HEX.test(text) || RGB.test(text))
        .map(({ text, line }) => `${file.slice(srcRoot.length + 1)}:${line}: ${text.trim()}`),
    );

    expect(offenders).toEqual([]);
  });
});
