import { expect, test } from "@playwright/test";
import { loginAs, waitSettled } from "./helpers";

/**
 * 关键页面视觉回归基线（#47）。页面集与 a11y 一致，外加任务详情（草案/模板动线的头）。
 * 基线来自 seed 的固定数据；服务端下发的易变文本（最近登录时刻）用 mask 遮掉，
 * 否则每次跑都是像素级新值。
 */
test.describe("视觉基线", () => {
  test("登录", async ({ page }) => {
    await page.goto("/login");
    await waitSettled(page);
    await expect(page).toHaveScreenshot("login.png", { fullPage: true });
  });

  test("学生首页", async ({ page }) => {
    await loginAs(page, "student");
    await waitSettled(page);
    await expect(page).toHaveScreenshot("student-home.png");
  });

  test("批阅工作台（选中实验）", async ({ page }) => {
    await loginAs(page, "teacher");
    await waitSettled(page);
    await page.getByRole("combobox", { name: "选择实验" }).click();
    await page.locator(".ant-select-item-option", { hasText: "#1" }).click();
    await waitSettled(page);
    await expect(page).toHaveScreenshot("teacher-home.png");
  });

  test("任务与模板", async ({ page }) => {
    await loginAs(page, "teacher");
    await page.goto("/teacher/tasks");
    await waitSettled(page);
    await expect(page).toHaveScreenshot("teacher-tasks.png");
  });

  test("任务详情", async ({ page }) => {
    await loginAs(page, "teacher");
    await page.goto("/teacher/tasks/4");
    await waitSettled(page);
    await expect(page).toHaveScreenshot("teacher-task-detail.png");
  });

  test("批阅详情", async ({ page }) => {
    await loginAs(page, "teacher");
    await page.goto("/teacher/reviews/30");
    await waitSettled(page);
    await expect(page).toHaveScreenshot("teacher-review-detail.png");
  });

  test("管理员工作区", async ({ page }) => {
    await loginAs(page, "admin");
    await waitSettled(page);
    // 最近登录时刻由服务端现算，逐次不同：遮掉第 5 列。
    const lastLogin = page.locator("td:nth-child(5)");
    await expect(page).toHaveScreenshot("admin-home.png", {
      mask: [lastLogin],
      maskColor: "#f0f0f0",
    });
  });
});
