import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "@/App";
import { MOCK_MODULES } from "@/api/config";
import { startMockWorker } from "@/mocks/browser";
import "@/styles/global.css";

async function bootstrap() {
  if (import.meta.env.DEV && MOCK_MODULES.length > 0) {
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
