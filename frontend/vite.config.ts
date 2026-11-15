import { fileURLToPath } from "node:url";
import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

const apiTarget = process.env.VITE_DEV_API_TARGET ?? "http://127.0.0.1:8000";

export default defineConfig({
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
  build: {
    outDir: "dist",
    sourcemap: true,
    /**
     * antd 的组件互相 import（table → pagination/spin，form → grid…），再往里拆会造出跨 chunk 的
     * 循环初始化，换来的是同一条首屏路径上更多请求，所以停在"库"这一级：vendor-antd 单块
     * 556 kB / gzip 175 kB，版本不变就一直是同一个文件名，改业务代码不会让它失效。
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
          if (/\/node_modules\/@ant-design\/icons\//.test(path)) return "vendor-antd-icons";
          if (/\/node_modules\/(antd|@ant-design)\//.test(path)) return "vendor-antd";
          if (/\/node_modules\/(@rc-component|rc-[^/]+)\//.test(path)) return "vendor-antd-rc";
          if (/\/node_modules\/(@tiptap|prosemirror-[^/]+)\//.test(path)) return "vendor-tiptap";
          // CodeMirror 只在打开代码块时才 import，单独成块，列表页不为它买单。
          if (/\/node_modules\/(@codemirror|@lezer)\//.test(path)) return "vendor-codemirror";
          if (/\/node_modules\/katex\//.test(path)) return "vendor-katex";
          return undefined;
        },
      },
    },
  },
  test: {
    environment: "node",
    // 请求层在浏览器里用相对路径，Node 下 fetch 需要绝对地址，测试单独给 base。
    env: { VITE_API_BASE_URL: "http://localhost/api/v1", VITE_MOCK_MODULES: "" },
  },
});
