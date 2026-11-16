import { createBrowserRouter } from "react-router-dom";
import AuthBoundary from "@/router/AuthBoundary";
import RequireRole from "@/router/RequireRole";
import StudentReportEditorRoute from "@/router/StudentReportEditorRoute";
import StudentReportRoute from "@/router/StudentReportRoute";
import AdminHome from "@/pages/AdminHome";
import LoginPage from "@/pages/LoginPage";
import NotFound from "@/pages/NotFound";
import ReviewJobProgress from "@/pages/ReviewJobProgress";
import RootRedirect from "@/pages/RootRedirect";
import StudentExperimentRequirements from "@/pages/StudentExperimentRequirements";
import StudentHome from "@/pages/StudentHome";
import TeacherHome from "@/pages/TeacherHome";
import TeacherReviewDetailPage from "@/pages/TeacherReviewDetailPage";
import TeacherRubricDetailPage from "@/pages/TeacherRubricDetailPage";
import TeacherRubricsPage from "@/pages/TeacherRubricsPage";
import TeacherSubmissionsPage from "@/pages/TeacherSubmissionsPage";
import TeacherTasksPage from "@/pages/TeacherTasksPage";
import TeacherTaskDetailPage from "@/pages/TeacherTaskDetailPage";
import StudentGradePage from "@/pages/StudentGradePage";
import TeacherAnalyticsPage from "@/pages/TeacherAnalyticsPage";

/**
 * 三端各挂一个角色布局，登录后只能进自己那一端；
 * 子路由随 #21/#26–#29/#31/#32 一起长进来，骨架不预建空页面。
 */
export const router = createBrowserRouter([
  {
    element: <AuthBoundary />,
    children: [
      { path: "/", element: <RootRedirect /> },
      { path: "/login", element: <LoginPage /> },
      {
        path: "/student",
        element: <RequireRole role="STUDENT" />,
        children: [
          { index: true, element: <StudentHome /> },
          {
            path: "experiments/:experimentId/requirements",
            element: <StudentExperimentRequirements />,
          },
          { path: "reports/:reportId", element: <StudentReportRoute /> },
          { path: "reports/:reportId/edit", element: <StudentReportEditorRoute /> },
          { path: "grades/:experimentId", element: <StudentGradePage /> },
        ],
      },
      {
        path: "/teacher",
        element: <RequireRole role="TEACHER" />,
        children: [
          { index: true, element: <TeacherHome /> },
          { path: "reviews/:reportId", element: <TeacherReviewDetailPage /> },
          { path: "submissions", element: <TeacherSubmissionsPage /> },
          { path: "tasks", element: <TeacherTasksPage /> },
          { path: "tasks/:experimentId", element: <TeacherTaskDetailPage /> },
          { path: "rubrics", element: <TeacherRubricsPage /> },
          { path: "rubrics/:rubricId", element: <TeacherRubricDetailPage /> },
          { path: "analytics/:experimentId", element: <TeacherAnalyticsPage /> },
          { path: "progress", element: <ReviewJobProgress /> },
        ],
      },
      {
        path: "/admin",
        element: <RequireRole role="ADMIN" />,
        children: [
          { index: true, element: <AdminHome /> },
          { path: "progress", element: <ReviewJobProgress /> },
        ],
      },
      { path: "*", element: <NotFound /> },
    ],
  },
]);
