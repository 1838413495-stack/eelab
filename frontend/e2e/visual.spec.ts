import { expect, test } from "@playwright/test";
import { loginAs, waitSettled } from "./helpers";

/**
 * 关键页面视觉回归基线（#47）。页面集与 a11y 一致，外加任务详情（草案/模板动线的头）。
 *
 * 基线绑定 eelab-p0 栈的官方种子（`deploy/scripts/seed_demo.py`），依赖这些固定标识：
 * 实验 #1「RC 电路的时域响应」、任务 #4、报告 #30、管理员账号表首页 10 行。
 * 服务端现算的易变文本（最近登录时刻）用 mask 遮掉，否则每次跑都是像素级新值。
 *
 * 重出基线（`--update-snapshots`）前先确认库没被写脏：提交/确认/退回/建账号这类写入型验收
 * 会改掉份数与名单，带着写脏的库重出等于把偶然状态钉成基线。要么重灌种子，要么接受新基线并说明原因。
 */
test.describe("视觉基线", () => {
  test("产品首页", async ({ page }) => {
    // 首页有 5.2s 界面轮播与入场动效，像素会随时间漂：reduce 下轮播不启动，画面钉在第一张。
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.goto("/");
    await waitSettled(page);
    await expect(page).toHaveScreenshot("landing-home.png");
  });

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
    // 种子漂移时给一条读得懂的失败，而不是让人去猜像素差。
    await expect(page.getByRole("heading", { name: "RC 低通滤波器频率响应" })).toBeVisible();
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
