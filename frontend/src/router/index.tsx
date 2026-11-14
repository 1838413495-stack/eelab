import { createBrowserRouter } from "react-router-dom";
import AuthBoundary from "@/router/AuthBoundary";
import RequireRole from "@/router/RequireRole";
import AdminHome from "@/pages/AdminHome";
import LoginPage from "@/pages/LoginPage";
import NotFound from "@/pages/NotFound";
import ReviewJobProgress from "@/pages/ReviewJobProgress";
import RootRedirect from "@/pages/RootRedirect";
import StudentHome from "@/pages/StudentHome";
import TeacherHome from "@/pages/TeacherHome";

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
        children: [{ index: true, element: <StudentHome /> }],
      },
      {
        path: "/teacher",
        element: <RequireRole role="TEACHER" />,
        children: [{ index: true, element: <TeacherHome /> }],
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
