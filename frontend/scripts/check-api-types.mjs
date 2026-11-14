/**
 * 类型快照漂移检查：把 docs/api/openapi.json 重新生成到临时文件，与仓库里提交的
 * src/api/types/openapi.d.ts 逐字节比对。
 *
 * 存在的意义：api-conventions 第 12 节要求"前端从快照生成类型，禁止手写重复定义"，
 * 而后端改了接口、忘了跑 gen:api 时，提交的类型会静默落后于契约。
 *
 * 路径以本文件位置为锚（scripts/ 的上上级即仓库根），与调用时的 cwd 无关。
 */
import { spawnSync } from "node:child_process";
import { createRequire } from "node:module";
import { mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const scriptsDir = dirname(fileURLToPath(import.meta.url));
const repoRoot = join(scriptsDir, "..", "..");
const frontendRoot = join(repoRoot, "frontend");
const snapshot = join(repoRoot, "docs", "api", "openapi.json");
const committed = join(frontendRoot, "src", "api", "types", "openapi.d.ts");
const generated = join(mkdtempSync(join(tmpdir(), "eelab-api-types-")), "openapi.d.ts");

// 直接用当前 Node 跑本地 CLI 入口，不经 npx/shell：参数逐条传递不拼接，跨平台一致。
// 该包 exports 把 ./bin/cli.js 误映射到不存在的 .mjs，故按 package.json 定位真实文件。
const require = createRequire(import.meta.url);
const cli = join(dirname(require.resolve("openapi-typescript/package.json")), "bin", "cli.js");

const result = spawnSync(process.execPath, [cli, snapshot, "-o", generated], {
  cwd: frontendRoot,
  stdio: "inherit",
});

if (result.status !== 0) {
  console.error("openapi-typescript 生成失败");
  process.exit(result.status ?? 1);
}

const a = readFileSync(committed, "utf8");
const b = readFileSync(generated, "utf8");
if (a !== b) {
  console.error("类型快照落后于 docs/api/openapi.json，请在 frontend/ 下运行 npm run gen:api 并提交结果");
  process.exit(1);
}
console.log("类型快照与契约一致");
