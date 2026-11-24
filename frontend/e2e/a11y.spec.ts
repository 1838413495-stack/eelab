import AxeBuilder from "@axe-core/playwright";
import { test, expect, type Page } from "@playwright/test";
import { loginAs, waitSettled, type Role } from "./helpers";

type Target = { path: string; as: Role | null; title: string };

/**
 * 正式页面集（design-system §9 可访问性基线的验收面）。
 * 细节页用官方种子的固定标识：实验 #1/#2、任务 #4、报告 #1/#37、量规 #1。
 * 种子换了要同步这里与 visual.spec.ts，否则失败会表现成找不到元素而不是无障碍违规。
 */
const TARGETS: Target[] = [
  { path: "/", as: null, title: "产品首页" },
  { path: "/login", as: null, title: "登录" },
  { path: "/student", as: "student", title: "学生首页" },
  { path: "/student/experiments/1/requirements", as: "student", title: "实验要求" },
  { path: "/student/reports/1", as: "student", title: "报告页" },
  { path: "/student/reports/1/edit", as: "student", title: "撰写页（已发布报告只读态）" },
  { path: "/student/grades", as: "student", title: "成绩列表" },
  { path: "/student/grades/1", as: "student", title: "成绩详情" },
  { path: "/teacher", as: "teacher", title: "批阅工作台" },
  { path: "/teacher/tasks", as: "teacher", title: "任务与模板" },
  { path: "/teacher/tasks/4", as: "teacher", title: "任务详情" },
  { path: "/teacher/submissions", as: "teacher", title: "提交管理" },
  { path: "/teacher/reviews/30", as: "teacher", title: "批阅详情" },
  { path: "/teacher/rubrics", as: "teacher", title: "评分量规" },
  { path: "/teacher/rubrics/1", as: "teacher", title: "量规详情" },
  { path: "/teacher/analytics", as: "teacher", title: "成绩分析入口（选实验）" },
  { path: "/teacher/analytics/1", as: "teacher", title: "成绩分析" },
  { path: "/teacher/progress", as: "teacher", title: "异步任务进度" },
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
