/* eslint-disable react-refresh/only-export-components -- 路由表导出的是 router 实例而非组件，lazy 声明不是可热更组件 */
import { lazy, Suspense, type ReactNode } from "react";
import { createBrowserRouter } from "react-router-dom";
import { Skeleton } from "antd";
import AuthBoundary from "@/router/AuthBoundary";
import RequireRole from "@/router/RequireRole";
import StudentReportEditorRoute from "@/router/StudentReportEditorRoute";
import StudentReportRoute from "@/router/StudentReportRoute";
import LoginPage from "@/pages/LoginPage";
import NotFound from "@/pages/NotFound";

// 登录是入口，保持同步加载；其余页面按路由切块（#23 首屏）：学生不该下载教师批阅表格、
// 管理员不该为报告编辑器买单。Suspense 包在路由元素上；三端外壳的懒加载在 RequireRole 里，
// 这样 /login 连外壳块都不下载。
const AdminHome = lazy(() => import("@/pages/AdminHome"));
// 首页（#33 首页进应用）也单独成块：营销版的复刻画面不该让登录页与三端工作台买单。
const LandingPage = lazy(() => import("@/pages/LandingPage"));
const ReviewJobProgress = lazy(() => import("@/pages/ReviewJobProgress"));
const StudentExperimentRequirements = lazy(() => import("@/pages/StudentExperimentRequirements"));
const StudentGradePage = lazy(() => import("@/pages/StudentGradePage"));
const StudentGradesListPage = lazy(() => import("@/pages/StudentGradesListPage"));
const StudentHome = lazy(() => import("@/pages/StudentHome"));
const TeacherAnalyticsPage = lazy(() => import("@/pages/TeacherAnalyticsPage"));
const TeacherHome = lazy(() => import("@/pages/TeacherHome"));
const TeacherReviewDetailPage = lazy(() => import("@/pages/TeacherReviewDetailPage"));
const TeacherRubricDetailPage = lazy(() => import("@/pages/TeacherRubricDetailPage"));
const TeacherRubricsPage = lazy(() => import("@/pages/TeacherRubricsPage"));
const TeacherSubmissionsPage = lazy(() => import("@/pages/TeacherSubmissionsPage"));
const TeacherTaskDetailPage = lazy(() => import("@/pages/TeacherTaskDetailPage"));
const TeacherTasksPage = lazy(() => import("@/pages/TeacherTasksPage"));

const withFallback = (node: ReactNode) => (
  <Suspense fallback={<Skeleton active paragraph={{ rows: 6 }} />}>{node}</Suspense>
);

/**
 * 三端各挂一个角色布局，登录后只能进自己那一端；
 * 子路由随 #21/#26–#29/#31/#32 一起长进来，骨架不预建空页面。
 */
export const router = createBrowserRouter([
  {
    element: <AuthBoundary />,
    children: [
      { path: "/", element: withFallback(<LandingPage />) },
      { path: "/login", element: <LoginPage /> },
      {
        path: "/student",
        element: <RequireRole role="STUDENT" />,
        children: [
          { index: true, element: withFallback(<StudentHome />) },
          {
            path: "experiments/:experimentId/requirements",
            element: withFallback(<StudentExperimentRequirements />),
          },
          { path: "reports/:reportId", element: <StudentReportRoute /> },
          { path: "reports/:reportId/edit", element: <StudentReportEditorRoute /> },
          { path: "grades", element: withFallback(<StudentGradesListPage />) },
          { path: "grades/:experimentId", element: withFallback(<StudentGradePage />) },
        ],
      },
      {
        path: "/teacher",
        element: <RequireRole role="TEACHER" />,
        children: [
          { index: true, element: withFallback(<TeacherHome />) },
          { path: "reviews/:reportId", element: withFallback(<TeacherReviewDetailPage />) },
          { path: "submissions", element: withFallback(<TeacherSubmissionsPage />) },
          { path: "tasks", element: withFallback(<TeacherTasksPage />) },
          { path: "tasks/:experimentId", element: withFallback(<TeacherTaskDetailPage />) },
          { path: "rubrics", element: withFallback(<TeacherRubricsPage />) },
          { path: "rubrics/:rubricId", element: withFallback(<TeacherRubricDetailPage />) },
          // 不带编号的入口来自侧栏：先选实验，再进具体实验的分析页。
          { path: "analytics", element: withFallback(<TeacherAnalyticsPage />) },
          { path: "analytics/:experimentId", element: withFallback(<TeacherAnalyticsPage />) },
          { path: "progress", element: withFallback(<ReviewJobProgress />) },
        ],
      },
      {
        path: "/admin",
        element: <RequireRole role="ADMIN" />,
        children: [
          { index: true, element: withFallback(<AdminHome />) },
          { path: "progress", element: withFallback(<ReviewJobProgress />) },
        ],
      },
      { path: "*", element: <NotFound /> },
    ],
  },
]);
