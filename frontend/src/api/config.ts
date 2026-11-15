/** 运行期配置：全部来自 VITE_ 前缀的环境变量，缺省值即可离线跑通骨架。 */

const rawEnv = import.meta.env;

export const API_BASE_URL = (rawEnv.VITE_API_BASE_URL ?? "/api/v1").replace(/\/+$/, "");

const DEFAULT_MOCK_MODULES = "teaching,experiments,reviews,grades";

/**
 * 逗号分隔的模块名；列在这里的模块由 MSW 接管，其余透传给 dev proxy 指向的真实后端。
 * 只在开发模式生效，生产构建不启动 worker。
 * 默认值只补 main 上确实没有端点的四个模块，判据见 qoder-trail/TRAIL.md T0003。
 */
export const MOCK_MODULES = normalizeModules(
  rawEnv.DEV ? rawEnv.VITE_MOCK_MODULES : undefined,
  DEFAULT_MOCK_MODULES,
);

function normalizeModules(value: string | undefined, fallback: string): string[] {
  const source = value ?? fallback;
  return source
    .split(",")
    .map((item) => item.trim().toLowerCase())
    .filter(Boolean)
    .sort();
}
