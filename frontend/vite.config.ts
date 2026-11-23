import { fileURLToPath } from "node:url";
import { defineConfig } from "vitest/config";
import { loadEnv } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig(({ mode }) => {
  // Vite 不把 .env* 注入 process.env，必须用 loadEnv 显式读取，否则 .env.local 里的代理目标永远不生效。
  const env = loadEnv(mode, process.cwd(), "");
  const apiTarget = env.VITE_DEV_API_TARGET ?? "http://127.0.0.1:8000";
  return {
    plugins: [react()],
    resolve: {
      alias: {
        "@": fileURLToPath(new URL("./src", import.meta.url)),
      },
    },
    server: {
      port: 5173,
      proxy: {
        "/api": { target: apiTarget, changeOrigin: true },
        "/healthz": { target: apiTarget, changeOrigin: true },
        "/readyz": { target: apiTarget, changeOrigin: true },
      },
    },
    // 产物验证走同一个后端目标：preview 端口起 dist，闭环验收不必依赖 dev server（#23/#46）。
    preview: {
      port: 4173,
      proxy: {
        "/api": { target: apiTarget, changeOrigin: true },
        "/healthz": { target: apiTarget, changeOrigin: true },
        "/readyz": { target: apiTarget, changeOrigin: true },
      },
    },
    build: {
    outDir: "dist",
    sourcemap: true,
    /**
     * 阈值保持 600 不动（#23 验收口径：不许靠抬阈值消警告）。登录页路由懒加载 + msw 动态化后，
     * antd 不再手写分块：rollup 按真实引用图切分，登录首屏只拉 react + antd 核心两块（303 kB
     * 传输，此前 643 kB），Table/Tiptap/CodeMirror 随各自页面按需下载。
     */
    chunkSizeWarningLimit: 600,
    rollupOptions: {
      output: {
        /**
         * 把不常变的第三方库拆出来（#23）：主包原先 1.5 MB，改一行业务代码就让学生重下整套 antd。
         * 按库分块只影响产物切分，不改变加载时机——Tiptap/CodeMirror 与 KaTeX 仍由路由和语言包
         * 动态 import 拉取，首屏不会因此多下载一个字节。
         */
        manualChunks(id: string) {
          if (!id.includes("node_modules")) return undefined;
          const path = id.replace(/\\/g, "/");
          if (/\/node_modules\/(react|react-dom|scheduler|react-router|react-router-dom|@tanstack|zustand)\//.test(path)) {
            return "vendor-react";
          }
          if (/\/node_modules\/(@tiptap|prosemirror-[^/]+)\//.test(path)) return "vendor-tiptap";
          // CodeMirror 只在打开代码块时才 import，单独成块，列表页不为它买单。
          if (/\/node_modules\/(@codemirror|@lezer)\//.test(path)) return "vendor-codemirror";
          if (/\/node_modules\/katex\//.test(path)) return "vendor-katex";
          // antd/rc/icons 不再手写分块（#23 首屏）：路由懒加载后 rollup 只把登录页真正用到的
          // 组件留在首屏块，Table/DatePicker 等重量组件随各自页面按需下载，
          // 也消除了手工切分造成的跨 chunk 循环初始化警告。
          return undefined;
        },
      },
    },
  },
    test: {
      environment: "node",
      // 请求层在浏览器里用相对路径，Node 下 fetch 需要绝对地址，测试单独给 base。
      env: { VITE_API_BASE_URL: "http://localhost/api/v1", VITE_MOCK_MODULES: "" },
      // e2e/ 是 Playwright 用例（test.describe），vitest 默认 include 会误收，交给 npm run test:e2e 跑。
      exclude: ["**/node_modules/**", "**/dist/**", "**/e2e/**"],
    },
  };
});
