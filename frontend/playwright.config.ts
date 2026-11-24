import { defineConfig } from "@playwright/test";

/**
 * 正式页面验收（#46 无障碍 / #47 视觉基线）跑在**构建产物 + preview 代理**上，
 * 而不是 dev server：产物才是师生拿到的东西。webServer 每次先 `npm run build` 再起 preview，
 * 且不复用已在跑的 preview——4173 被占时直接报错，而不是静默拿旧产物拍基线；
 * preview 通过 vite.config 的 preview.proxy 连真实后端（eelab-p0 栈，API :8001）。
 *
 * 基线截图在本机 Windows 生成；换平台需重出基线（字体栅格化不同），
 * 这是 dev 工具的重建动作，不是流水线阻塞项。
 */
export default defineConfig({
  testDir: "./e2e",
  fullyParallel: false,
  workers: 1,
  reporter: [["list"]],
  timeout: 30_000,
  use: {
    baseURL: "http://localhost:4173",
    viewport: { width: 1440, height: 900 },
    colorScheme: "light",
    timezoneId: "Asia/Shanghai",
    locale: "zh-CN",
    trace: "retain-on-failure",
  },
  expect: {
    toHaveScreenshot: { maxDiffPixelRatio: 0.01, animations: "disabled" },
  },
  webServer: {
    command: "npm run build && npm run preview -- --port 4173 --strictPort",
    url: "http://localhost:4173",
    reuseExistingServer: false,
    timeout: 120_000,
  },
});
