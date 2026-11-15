import { setupWorker } from "msw/browser";
import { MOCK_MODULES } from "@/api/config";
import { MODULE_HANDLERS, handlersFor } from "@/mocks/handlers";

/**
 * 只接管 MOCK_MODULES 列出的模块，其余请求透传给 Vite dev proxy 打到真实后端，
 * 因此"哪些接口还是假的"由一个环境变量决定，不由页面代码决定。
 */
export async function startMockWorker(): Promise<void> {
  const { handlers, unknown } = handlersFor(MOCK_MODULES);
  if (unknown.length) {
    console.warn(
      `[mock] 未注册模块 ${unknown.join(", ")}，可用：${Object.keys(MODULE_HANDLERS).join(", ")}`,
    );
  }
  if (!handlers.length) return;
  const worker = setupWorker(...handlers);
  await worker.start({ onUnhandledRequest: "bypass", quiet: true });
}
