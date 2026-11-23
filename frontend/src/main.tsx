import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "@/App";
import { MOCK_MODULES } from "@/api/config";
// 顺序是设计基线（design-system 第 10.3 节）：reset → token 变量 → 全局基线 → 业务样式。
import "antd/dist/reset.css";
import "@/design/tokens.css";
import "@/design/global.css";
import "@/styles/global.css";

async function bootstrap() {
  if (import.meta.env.DEV && MOCK_MODULES.length > 0) {
    // 动态导入：msw 与全部 handler 只活在开了 mock 的开发态，不进产物首屏（#23）。
    const { startMockWorker } = await import("@/mocks/browser");
    await startMockWorker();
  }
  const container = document.getElementById("root");
  if (!container) throw new Error("#root 不存在");
  createRoot(container).render(
    <StrictMode>
      <App />
    </StrictMode>,
  );
}

void bootstrap();
