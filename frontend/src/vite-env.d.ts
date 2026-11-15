/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly VITE_API_BASE_URL?: string;
  /** 逗号分隔的模块名，开发模式下由 MSW 接管；置为空字符串表示全部打真实后端。 */
  readonly VITE_MOCK_MODULES?: string;
  /** dev proxy 指向的后端地址，仅 vite.config.ts 读取。 */
  readonly VITE_DEV_API_TARGET?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
