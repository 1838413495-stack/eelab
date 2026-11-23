/** 运行期配置：全部来自 VITE_ 前缀的环境变量，缺省值即可离线跑通骨架。 */

const rawEnv = import.meta.env;

export const API_BASE_URL = (rawEnv.VITE_API_BASE_URL ?? "/api/v1").replace(/\/+$/, "");

const DEFAULT_MOCK_MODULES = "";

/**
 * 逗号分隔的模块名；列在这里的模块由 MSW 接管，其余透传给 dev proxy 指向的真实后端。
 * 只在开发模式生效，生产构建不启动 worker。
 * 默认不接管任何模块：十个模块的后端端点均已上线（原 T0003 的四个缺口已补齐），
 * dev 起前端即连真栈；需要脱离后端跑演示时用 VITE_MOCK_MODULES=auth,meta,... 显式开启。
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
