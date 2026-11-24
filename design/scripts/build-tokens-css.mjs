import { readFileSync, writeFileSync, existsSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, resolve as resolvePath } from "node:path";

const checkOnly = process.argv.includes("--check");
const flagValue = (flag) => {
  const index = process.argv.indexOf(flag);
  return index === -1 ? undefined : process.argv[index + 1];
};
// 参数相对 design/ 解析，绝对路径原样接受；不给参数时行为与原来一致。
const designDir = dirname(dirname(fileURLToPath(import.meta.url)));
const resolve = (path, fallback) => resolvePath(designDir, path ?? fallback);

const tokensPath = resolve(flagValue("--tokens"), "tokens.json");
const outputPath = resolve(flagValue("--out"), "tokens.css");

const tokens = JSON.parse(readFileSync(tokensPath, "utf8"));
const meta = tokens.meta ?? {};
delete tokens.meta;

const pxPrefixes = [
  "space.",
  "radius.",
  "typography.fontSize.",
  "layout.",
  "focus.width",
  "focus.offset",
  "icon.",
];

const kebab = (key) =>
  key
    .replace(/([a-z0-9])([A-Z])/g, "$1-$2")
    .replace(/[^a-zA-Z0-9-]/g, "-")
    .toLowerCase();

const formatValue = (path, value) => {
  if (typeof value === "string") return value;
  if (typeof value !== "number") {
    throw new Error(`Unsupported token value at ${path}: ${String(value)}`);
  }
  return pxPrefixes.some((prefix) => path.startsWith(prefix)) ? `${value}px` : String(value);
};

const lines = [];
const emit = (path, value) => {
  const name = `--eelab-${path.split(".").map(kebab).join("-")}`;
  lines.push(`  ${name}: ${formatValue(path, value)};`);
};

const walk = (node, path = "") => {
  for (const [key, value] of Object.entries(node)) {
    const nextPath = path ? `${path}.${key}` : key;
    if (value !== null && typeof value === "object" && !Array.isArray(value)) {
      walk(value, nextPath);
    } else {
      emit(nextPath, value);
    }
  }
};

walk(tokens);

const output = `/* 由 design/scripts/build-tokens-css.mjs 从 ${tokensPath.split(/[\\/]/).pop()} 生成，请勿手改。 */
/* ${meta.name ?? "EELab Design Tokens"} v${meta.version ?? "1.0.0"} · ${meta.updated ?? ""} */

:root {
${lines.join("\n")}
}
`;

if (checkOnly) {
  const outName = outputPath.split(/[\\/]/).pop();
  const inName = tokensPath.split(/[\\/]/).pop();
  if (!existsSync(outputPath)) {
    console.error(`${outName} 不存在，请运行 npm run tokens:build`);
    process.exit(1);
  }
  const current = readFileSync(outputPath, "utf8");
  if (current !== output) {
    console.error(`${outName} 与 ${inName} 不一致，请运行 npm run tokens:build`);
    process.exit(1);
  }
  console.log(`${outName} 与 ${inName} 一致`);
  process.exit(0);
}

writeFileSync(outputPath, output, "utf8");
console.log(`已生成 ${outputPath}（${lines.length} 个变量）`);
