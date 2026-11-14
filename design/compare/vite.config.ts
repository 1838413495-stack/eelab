import { fileURLToPath, URL } from "node:url";

import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const compareRoot = fileURLToPath(new URL(".", import.meta.url));
const designRoot = fileURLToPath(new URL("..", import.meta.url));

export default defineConfig({
  root: compareRoot,
  plugins: [react()],
  server: {
    host: "127.0.0.1",
    port: 4174,
    strictPort: true,
    fs: { allow: [designRoot] },
  },
  build: {
    outDir: fileURLToPath(new URL("./dist", import.meta.url)),
    emptyOutDir: true,
  },
});
