import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const flagIndex = process.argv.indexOf("--tokens");
const tokensPath =
  flagIndex === -1
    ? fileURLToPath(new URL("../tokens.json", import.meta.url))
    : fileURLToPath(new URL(process.argv[flagIndex + 1], new URL("../", import.meta.url)));

const tokens = JSON.parse(readFileSync(tokensPath, "utf8"));

const get = (path) =>
  path.split(".").reduce((node, key) => (node == null ? node : node[key]), tokens);

const toRgb = (hex) => {
  const value = hex.replace("#", "");
  if (!/^[0-9a-f]{6}$/i.test(value)) {
    throw new Error(`仅支持 6 位十六进制颜色：${hex}`);
  }
  return value.match(/../g).map((part) => Number.parseInt(part, 16) / 255);
};

const luminance = (hex) => {
  const [r, g, b] = toRgb(hex).map((channel) =>
    channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4,
  );
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
};

const contrast = (foreground, background) => {
  const a = luminance(foreground);
  const b = luminance(background);
  return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
};

const white = "color.neutral.textInverse";

const checks = [
  ["正文", "color.neutral.textPrimary", white, 7],
  ["次要正文", "color.neutral.textSecondary", white, 4.5],
  ["三级文字", "color.neutral.textTertiary", white, 4.5],
  ["三级文字（浅底）", "color.neutral.textTertiary", "color.neutral.bgLayout", 4.5],
  ["占位文字", "color.neutral.textPlaceholder", white, 4.5],
  ["链接文字", "color.brand.primary", white, 4.5],
  ["主按钮文字", white, "color.brand.primary", 4.5],
  ["主按钮悬停", white, "color.brand.primaryHover", 4.5],
  ["主按钮按下", white, "color.brand.primaryActive", 4.5],
  ["成功按钮文字", white, "color.success.base", 4.5],
  ["警告按钮文字", white, "color.warning.base", 4.5],
  ["危险按钮文字", white, "color.error.base", 4.5],
  ["主色浅底文字", "color.brand.primarySoftText", "color.brand.primarySoft", 4.5],
  ["成功浅底文字", "color.success.softText", "color.success.soft", 4.5],
  ["警告浅底文字", "color.warning.softText", "color.warning.soft", 4.5],
  ["错误浅底文字", "color.error.softText", "color.error.soft", 4.5],
  ["学生角色标签", "color.role.student.fg", "color.role.student.bg", 4.5],
  ["教师角色标签", "color.role.teacher.fg", "color.role.teacher.bg", 4.5],
  ["管理员角色标签", "color.role.admin.fg", "color.role.admin.bg", 4.5],
  ["中性状态标签", "color.status.neutral.fg", "color.status.neutral.bg", 4.5],
  ["进行中状态标签", "color.status.processing.fg", "color.status.processing.bg", 4.5],
  ["成功状态标签", "color.status.success.fg", "color.status.success.bg", 4.5],
  ["需关注状态标签", "color.status.warning.fg", "color.status.warning.bg", 4.5],
  ["失败状态标签", "color.status.error.fg", "color.status.error.bg", 4.5],
  ["键盘焦点环（白底）", "focus.ring", white, 3],
  ["键盘焦点环（浅底）", "focus.ring", "color.neutral.bgLayout", 3],
  ["控件边框（白底）", "color.neutral.borderControl", white, 3],
  ["控件边框（浅底）", "color.neutral.borderControl", "color.neutral.bgLayout", 3],
  ["禁用文字（仅参考）", "color.neutral.textDisabled", white, null],
];

let failed = 0;
const rows = checks.map(([label, foregroundPath, backgroundPath, minimum]) => {
  const foreground = get(foregroundPath);
  const background = get(backgroundPath);
  const ratio = contrast(foreground, background);
  const pass = minimum === null ? null : ratio >= minimum;
  if (pass === false) failed += 1;
  const requirement = minimum === null ? "—" : `${minimum}:1`;
  const result = pass === null ? "参考" : pass ? "通过" : "未通过";
  return `| ${label} | \`${foreground}\` | \`${background}\` | ${ratio.toFixed(2)}:1 | ${requirement} | ${result} |`;
});

console.log("| 用途 | 前景 | 背景 | 对比度 | 要求 | 结果 |");
console.log("|---|---|---|---:|---:|---|");
console.log(rows.join("\n"));

if (failed > 0) {
  console.error(`\n${failed} 项对比度未达到要求`);
  process.exit(1);
}

console.log("\n全部对比度阈值通过");
