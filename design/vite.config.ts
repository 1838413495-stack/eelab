import { fileURLToPath, URL } from "node:url";

import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const designRoot = fileURLToPath(new URL(".", import.meta.url));
const previewRoot = fileURLToPath(new URL("./preview", import.meta.url));

export default defineConfig({
  root: previewRoot,
  plugins: [react()],
  server: {
    host: "127.0.0.1",
    port: 4173,
    strictPort: true,
    fs: { allow: [designRoot] },
  },
  preview: {
    host: "127.0.0.1",
    port: 4173,
    strictPort: true,
  },
  build: {
    outDir: fileURLToPath(new URL("./preview/dist", import.meta.url)),
    emptyOutDir: true,
  },
});
