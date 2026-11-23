import AxeBuilder from "@axe-core/playwright";
import { test, expect, type Page } from "@playwright/test";
import { loginAs, waitSettled, type Role } from "./helpers";

type Target = { path: string; as: Role | null; title: string };

/** 正式页面集（design-system §9 可访问性基线的验收面）。 */
const TARGETS: Target[] = [
  { path: "/login", as: null, title: "登录" },
  { path: "/student", as: "student", title: "学生首页" },
  { path: "/teacher", as: "teacher", title: "批阅工作台" },
  { path: "/teacher/tasks", as: "teacher", title: "任务与模板" },
  { path: "/teacher/reviews/30", as: "teacher", title: "批阅详情" },
  { path: "/admin", as: "admin", title: "管理员工作区" },
];

async function violationsOf(page: Page) {
  return new AxeBuilder({ page }).analyze().then((r) =>
    r.violations.map((v) => ({
      id: v.id,
      impact: v.impact,
      count: v.nodes.length,
      sample: v.nodes[0]?.html.slice(0, 120),
    })),
  );
}

test.describe("无障碍审计（design-system §9）", () => {
  for (const t of TARGETS) {
    test(t.title, async ({ page }) => {
      if (t.as) await loginAs(page, t.as);
      await page.goto(t.path);
      await waitSettled(page);
      const violations = await violationsOf(page);
      console.log(`${t.title}: ${JSON.stringify(violations, null, 1)}`);
      expect(violations, `${t.title} 存在 axe 违规`).toEqual([]);
    });
  }
});
