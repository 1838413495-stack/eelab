import { expect, type Page } from "@playwright/test";

/** 演示口令与 seed 输出同口径（docs/部署说明），不进页面文案。 */
export const DEMO_PASSWORD = process.env.E2E_PASSWORD ?? "Demo-2026!";

export const ACCOUNTS = {
  student: "20260001",
  teacher: "demo-teacher1@eelab.test",
  admin: "demo-admin@eelab.test",
} as const;

export type Role = keyof typeof ACCOUNTS;

export async function loginAs(page: Page, role: Role) {
  await page.goto("/login");
  await page.getByPlaceholder("请输入学号/工号/手机号").fill(ACCOUNTS[role]);
  await page.getByPlaceholder("请输入密码").fill(DEMO_PASSWORD);
  await page.getByRole("button", { name: /登\s*录/ }).click();
  await page.waitForURL(new RegExp(`/(student|teacher|admin)(\\?|#|$)`));
  await expect(page).toHaveURL(new RegExp(`/${role}`));
}

/** 等首屏数据块落位再断言/截图：请求层 loading 期渲染骨架，扫早了会量到占位。 */
export async function waitSettled(page: Page) {
  await page.waitForLoadState("networkidle");
  await expect(page.locator(".ant-skeleton")).toHaveCount(0, { timeout: 10_000 });
}
